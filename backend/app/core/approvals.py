"""HITL approval queue service backed by SQLite approval_requests and WebSocket events."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    ApprovalRequestItem,
    ApprovalStatus,
    ApprovalType,
    AuditSeverity,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import SecretRedactor

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]


class ApprovalStateError(ValueError):
    """Raised when attempting to resolve an approval that is not PENDING."""


class ApprovalService:
    """Persists and resolves HITL approvals with WS notifications and audit entries."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        audit: AuditLogger,
        redactor: SecretRedactor,
        ws_emit: WsEmitCallback | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._redactor = redactor
        self._ws_emit = ws_emit

    @staticmethod
    def _row_to_item(row: Any) -> ApprovalRequestItem:
        return ApprovalRequestItem(
            id=str(row["id"]),
            approval_type=ApprovalType(str(row["approval_type"])),
            status=ApprovalStatus(str(row["status"])),
            mcp_server_id=row["mcp_server_id"],
            title=str(row["title"]),
            description=str(row["description"]),
            payload=json.loads(str(row["payload_json"] or "{}")),
            decision_note=row["decision_note"],
            created_at=str(row["created_at"]),
            resolved_at=row["resolved_at"],
        )

    async def list_approvals(
        self,
        *,
        status: ApprovalStatus | None = None,
    ) -> list[ApprovalRequestItem]:
        conn = await self._db.open_connection()
        try:
            if status is not None:
                cur = await conn.execute(
                    "SELECT * FROM approval_requests WHERE status = ? ORDER BY created_at DESC;",
                    (status.value,),
                )
            else:
                cur = await conn.execute(
                    "SELECT * FROM approval_requests ORDER BY created_at DESC;"
                )
            rows = list(await cur.fetchall())
            await cur.close()
            return [self._row_to_item(r) for r in rows]
        finally:
            await conn.close()

    async def get_approval(self, approval_id: str) -> ApprovalRequestItem | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM approval_requests WHERE id = ?;",
                (approval_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            return self._row_to_item(row) if row is not None else None
        finally:
            await conn.close()

    async def create_approval(
        self,
        *,
        approval_type: ApprovalType,
        title: str,
        description: str,
        payload: dict[str, Any],
        mcp_server_id: str | None = None,
    ) -> ApprovalRequestItem:
        approval_id = uuid4().hex
        now = utc_now_iso()
        safe_payload = self._redactor.redact_obj(payload)
        payload_json = json.dumps(safe_payload, ensure_ascii=False)

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO approval_requests (
                    id, approval_type, status, mcp_server_id, title,
                    description, payload_json, created_at
                ) VALUES (?, ?, 'PENDING', ?, ?, ?, ?, ?);
                """,
                (
                    approval_id,
                    approval_type.value,
                    mcp_server_id,
                    title,
                    description,
                    payload_json,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        item = ApprovalRequestItem(
            id=approval_id,
            approval_type=approval_type,
            status=ApprovalStatus.PENDING,
            mcp_server_id=mcp_server_id,
            title=title,
            description=description,
            payload=safe_payload,
            created_at=now,
        )

        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.APPROVAL_REQUESTED,
                {
                    "approval_id": approval_id,
                    "approval_type": approval_type.value,
                    "title": title,
                    "description": description,
                    "payload": safe_payload,
                    "expires_at": None,
                },
            )

        return item

    async def resolve_approval(
        self,
        *,
        approval_id: str,
        decision: Literal["APPROVED", "REJECTED"],
        decision_note: str | None = None,
    ) -> ApprovalRequestItem | None:
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM approval_requests WHERE id = ?;",
                (approval_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return None

            current_status = ApprovalStatus(str(row["status"]))
            if current_status != ApprovalStatus.PENDING:
                raise ApprovalStateError(
                    f"Approval {approval_id!r} is already resolved with status {current_status.value}."
                )

            await conn.execute(
                """
                UPDATE approval_requests
                SET status = ?, decision_note = ?, resolved_at = ?
                WHERE id = ?;
                """,
                (decision, decision_note, now, approval_id),
            )
            await conn.commit()

            cur2 = await conn.execute(
                "SELECT * FROM approval_requests WHERE id = ?;",
                (approval_id,),
            )
            updated = await cur2.fetchone()
            await cur2.close()
        finally:
            await conn.close()

        assert updated is not None
        item = self._row_to_item(updated)

        await self._audit.log_event(
            event_type="GUARDRAIL_APPROVED" if decision == "APPROVED" else "GUARDRAIL_BLOCKED",
            actor="user",
            severity=AuditSeverity.INFO if decision == "APPROVED" else AuditSeverity.WARN,
            target_type="approval_request",
            target_id=approval_id,
            payload={
                "approval_type": item.approval_type.value,
                "decision": decision,
                "decision_note": decision_note,
                "mcp_server_id": item.mcp_server_id,
            },
        )

        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.APPROVAL_RESOLVED,
                {
                    "approval_id": approval_id,
                    "status": decision,
                    "decision_note": decision_note,
                },
            )

        return item
