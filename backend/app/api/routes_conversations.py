"""Conversations and message history CRUD routes."""

from __future__ import annotations

import json
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import ContainerDep
from app.core.models import (
    BlockId,
    ChatMessage,
    Contour,
    ConversationDetail,
    ConversationSummary,
    CostPreference,
    CostTier,
    ExecutionMode,
    MessageUsage,
    ObsidianRefItem,
    ProxyPolicy,
    RoutingReceipt,
    RoutingTransportKind,
    TriageSource,
    utc_now_iso,
)

router = APIRouter(prefix="/api/v1/conversations", tags=["Chat & Router"])


class CreateConversationBody(BaseModel):
    title: str | None = None
    project_id: str | None = None
    cost_preference: CostPreference = CostPreference.BALANCED


class UpdateConversationBody(BaseModel):
    title: str | None = None
    cost_preference: CostPreference | None = None


@router.get("", response_model=list[ConversationSummary])
async def list_conversations(container: ContainerDep) -> list[ConversationSummary]:
    conn = await container.db.open_connection()
    try:
        cur = await conn.execute(
            """
            SELECT c.*, COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.id
            GROUP BY c.id
            ORDER BY c.updated_at DESC;
            """
        )
        rows = list(await cur.fetchall())
        await cur.close()
    finally:
        await conn.close()

    return [
        ConversationSummary(
            id=str(r["id"]),
            project_id=r["project_id"],
            title=str(r["title"]),
            cost_preference=CostPreference(str(r["cost_preference"])),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
            message_count=int(r["message_count"] or 0),
        )
        for r in rows
    ]


@router.post("", response_model=ConversationSummary, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    container: ContainerDep,
    body: CreateConversationBody | None = None,
) -> ConversationSummary:
    payload = body or CreateConversationBody()
    conv_id = uuid4().hex
    now = utc_now_iso()
    title = (payload.title or "Новый диалог").strip() or "Новый диалог"

    conn = await container.db.open_connection()
    try:
        await conn.execute(
            """
            INSERT INTO conversations (id, project_id, title, cost_preference, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (conv_id, payload.project_id, title, payload.cost_preference.value, now, now),
        )
        await conn.commit()
    finally:
        await conn.close()

    return ConversationSummary(
        id=conv_id,
        project_id=payload.project_id,
        title=title,
        cost_preference=payload.cost_preference,
        created_at=now,
        updated_at=now,
        message_count=0,
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: str,
    container: ContainerDep,
) -> ConversationDetail:
    conn = await container.db.open_connection()
    try:
        c_cur = await conn.execute("SELECT * FROM conversations WHERE id = ?;", (conversation_id,))
        conv_row = await c_cur.fetchone()
        await c_cur.close()
        if conv_row is None:
            raise HTTPException(status_code=404, detail=f"Conversation {conversation_id!r} not found")

        m_cur = await conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC, rowid ASC;",
            (conversation_id,),
        )
        msg_rows = list(await m_cur.fetchall())
        await m_cur.close()

        r_cur = await conn.execute(
            "SELECT * FROM routing_receipts WHERE conversation_id = ?;",
            (conversation_id,),
        )
        receipts_by_msg = {str(r["message_id"]): dict(r) for r in await r_cur.fetchall()}
        await r_cur.close()

        u_cur = await conn.execute(
            """
            SELECT u.*, rr.message_id AS receipt_message_id
            FROM usage_ledger u
            INNER JOIN routing_receipts rr ON rr.id = u.receipt_id
            WHERE rr.conversation_id = ?;
            """,
            (conversation_id,),
        )
        usage_by_msg = {str(u["receipt_message_id"]): dict(u) for u in await u_cur.fetchall()}
        await u_cur.close()
    finally:
        await conn.close()

    messages: list[ChatMessage] = []
    last_user_obs_refs: list[ObsidianRefItem] = []
    last_user_files: list[str] = []

    for mr in msg_rows:
        msg_id = str(mr["id"])
        role = mr["role"]
        msg_attachments = [str(x) for x in json.loads(str(mr["attachments_json"] or "[]"))]
        raw_obs = json.loads(str(mr["obsidian_refs_json"] or "[]"))
        msg_obs_refs = [
            ObsidianRefItem.model_validate(item)
            if isinstance(item, dict)
            else ObsidianRefItem(rel_path=str(item), note_title=str(item), citation=f"[[{item}]]")
            for item in raw_obs
        ]
        msg_skills = [str(x) for x in json.loads(str(mr["skills_used_json"] or "[]"))]

        if role == "user":
            last_user_obs_refs = msg_obs_refs
            last_user_files = msg_attachments

        rec_raw = receipts_by_msg.get(msg_id)
        receipt: RoutingReceipt | None = None
        if rec_raw is not None:
            obs_count = int(rec_raw["obsidian_chunks_count"] or 0)
            reason_str = str(rec_raw["decision_reason"])
            fb_used = reason_str.startswith("[Fallback:")
            fb_reason: str | None = None
            if fb_used and "]" in reason_str:
                fb_reason = reason_str[len("[Fallback:") : reason_str.index("]")].strip()
            raw_transport = str(rec_raw.get("transport_used") or "api")
            norm_transport: RoutingTransportKind
            if raw_transport == "web_extension":
                norm_transport = "web_extension"
            elif raw_transport == "web_playwright":
                norm_transport = "web_playwright"
            else:
                norm_transport = "api"
            receipt = RoutingReceipt(
                id=str(rec_raw["id"]),
                block_id=BlockId(str(rec_raw["block_id"])),
                category_id=int(rec_raw["category_id"]),
                category_slug=str(rec_raw["category_slug"]),
                complexity=int(rec_raw["complexity"]),
                execution_mode=ExecutionMode(str(rec_raw["execution_mode"])),
                triage_source=TriageSource(str(rec_raw["triage_source"] or "heuristic_fallback")),
                triage_latency_ms=int(rec_raw["triage_latency_ms"] or 0),
                fallback_used=fb_used,
                fallback_reason=fb_reason,
                provider_id=str(rec_raw["provider_id"]),
                model_id=str(rec_raw["model_id"]),
                contour=Contour(str(rec_raw["contour"])),
                cost_tier=CostTier(str(rec_raw["cost_tier"])),
                proxy_policy_applied=ProxyPolicy(str(rec_raw["proxy_policy_applied"])),
                egress_country=rec_raw["egress_country"],
                activated_skills=json.loads(str(rec_raw["activated_skills_json"] or "[]")),
                obsidian_chunks_count=obs_count,
                obsidian_refs=last_user_obs_refs if obs_count > 0 else [],
                attached_files=last_user_files,
                estimated_cost_usd=float(rec_raw["estimated_cost_usd"] or 0.0),
                estimated_cost_rub=float(rec_raw["estimated_cost_rub"] or 0.0),
                decision_reason=str(rec_raw["decision_reason"]),
                escalation_targets=json.loads(str(rec_raw["escalation_targets_json"] or "[]")),
                translation_applied=bool(rec_raw.get("translation_applied", 0)),
                translation_engine=rec_raw.get("translation_engine"),
                translation_provider=rec_raw.get("translation_provider"),
                translation_direction=rec_raw.get("translation_direction"),
                translation_tokens_saved=int(rec_raw.get("translation_tokens_saved") or 0),
                translation_round_trip=bool(rec_raw.get("translation_round_trip", 0)),
                translation_skipped_reason=rec_raw.get("translation_skipped_reason"),
                dlp_redacted_count=int(rec_raw.get("dlp_redacted_count") or 0),
                transport_used=norm_transport,
                arbiter_reason=rec_raw.get("arbiter_reason"),
            )

        u_raw = usage_by_msg.get(msg_id)
        usage: MessageUsage | None = None
        if u_raw is not None:
            usage = MessageUsage(
                provider_id=str(u_raw["provider_id"]),
                model_id=str(u_raw["model_id"]),
                prompt_tokens=int(u_raw["prompt_tokens"]),
                completion_tokens=int(u_raw["completion_tokens"]),
                reasoning_tokens=int(u_raw["reasoning_tokens"]),
                cost_usd=float(u_raw["cost_usd"]),
                cost_rub=float(u_raw["cost_rub"]),
                latency_ms=int(u_raw["latency_ms"]),
            )

        messages.append(
            ChatMessage(
                id=msg_id,
                conversation_id=conversation_id,
                role=role,
                content=str(mr["content"]),
                attachments=msg_attachments,
                obsidian_refs=msg_obs_refs,
                skills_used=msg_skills,
                created_at=str(mr["created_at"]),
                receipt=receipt,
                usage=usage,
            )
        )

    return ConversationDetail(
        id=str(conv_row["id"]),
        project_id=conv_row["project_id"],
        title=str(conv_row["title"]),
        cost_preference=CostPreference(str(conv_row["cost_preference"])),
        created_at=str(conv_row["created_at"]),
        updated_at=str(conv_row["updated_at"]),
        messages=messages,
    )


@router.patch("/{conversation_id}", response_model=ConversationSummary)
async def update_conversation(
    conversation_id: str,
    body: UpdateConversationBody,
    container: ContainerDep,
) -> ConversationSummary:
    now = utc_now_iso()
    conn = await container.db.open_connection()
    try:
        cur = await conn.execute("SELECT * FROM conversations WHERE id = ?;", (conversation_id,))
        row = await cur.fetchone()
        await cur.close()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Conversation {conversation_id!r} not found")

        new_title = body.title.strip() if body.title is not None else str(row["title"])
        new_pref = body.cost_preference.value if body.cost_preference is not None else str(row["cost_preference"])

        await conn.execute(
            "UPDATE conversations SET title = ?, cost_preference = ?, updated_at = ? WHERE id = ?;",
            (new_title, new_pref, now, conversation_id),
        )
        await conn.commit()

        cnt_cur = await conn.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation_id = ?;",
            (conversation_id,),
        )
        cnt_row = await cnt_cur.fetchone()
        await cnt_cur.close()
    finally:
        await conn.close()

    return ConversationSummary(
        id=conversation_id,
        project_id=row["project_id"],
        title=new_title,
        cost_preference=CostPreference(new_pref),
        created_at=str(row["created_at"]),
        updated_at=now,
        message_count=int(cnt_row[0]) if cnt_row else 0,
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: str,
    container: ContainerDep,
) -> None:
    conn = await container.db.open_connection()
    try:
        # Preserve conversation & project snapshots in usage_ledger BEFORE deleting
        # (routing_receipts cascades on conversation delete, setting receipt_id = NULL).
        await conn.execute(
            """
            UPDATE usage_ledger
            SET
                conversation_id = COALESCE(conversation_id, ?),
                conversation_title_snapshot = COALESCE(
                    NULLIF((SELECT title FROM conversations WHERE id = ?), ''),
                    conversation_title_snapshot
                ),
                project_id = COALESCE(
                    project_id,
                    (SELECT project_id FROM conversations WHERE id = ?)
                ),
                project_name_snapshot = CASE
                    WHEN project_name_snapshot = '' THEN COALESCE(
                        (
                            SELECT p.name
                            FROM conversations c
                            JOIN projects p ON p.id = c.project_id
                            WHERE c.id = ?
                        ),
                        ''
                    )
                    ELSE project_name_snapshot
                END
            WHERE conversation_id = ?
               OR receipt_id IN (SELECT id FROM routing_receipts WHERE conversation_id = ?);
            """,
            (
                conversation_id,
                conversation_id,
                conversation_id,
                conversation_id,
                conversation_id,
                conversation_id,
            ),
        )
        cur = await conn.execute("DELETE FROM conversations WHERE id = ?;", (conversation_id,))
        await conn.commit()
        deleted = cur.rowcount
        await cur.close()
    finally:
        await conn.close()
    if deleted == 0:
        raise HTTPException(status_code=404, detail=f"Conversation {conversation_id!r} not found")
