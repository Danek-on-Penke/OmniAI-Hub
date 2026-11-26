"""Windows 11 safe Git Worktree Manager, boundary auditor, snapshot rollback, and merge engine."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    ContractFreezeStep,
    OrchestratorDiffFile,
    WorktreeInfo,
    WorktreeStatus,
    utc_now_iso,
)
from app.core.security import SafePathResolver, SecretRedactor
from app.orchestrator.path_guards import (
    DEFAULT_FORBIDDEN_SHARED_PATHS,
    expected_task_report_path,
    is_path_within_boundaries,
    normalize_repo_rel_path,
)

logger = logging.getLogger("omniai.orchestrator.worktree")

_MAX_PATCH_CHARS = 80_000


class WorktreeError(RuntimeError):
    """Base error for Git worktree management and verification failures."""


class DirtyRepositoryError(WorktreeError):
    """Raised during preflight if base repository has uncommitted working tree changes."""


class BoundaryViolationError(WorktreeError):
    """Raised when a worker modified files outside allowed_paths or in forbidden/shared paths."""

    def __init__(self, task_key: str, violations: Sequence[str]) -> None:
        self.task_key = task_key
        self.violations = list(violations)
        super().__init__(
            f"PATH_BOUNDARY_VIOLATION in task {task_key!r}: {'; '.join(self.violations)}"
        )


class MergeConflictError(WorktreeError):
    """Raised if merging task branches fails and triggers rollback to snapshot tag."""


@dataclass(slots=True)
class RepoPreflightResult:
    repo_root: Path
    base_branch: str
    base_commit: str
    rollback_tag: str


@dataclass(slots=True)
class WorktreeDiffInspection:
    boundary_ok: bool
    violations: list[str]
    changed_files: list[OrchestratorDiffFile]
    diff_patch: str
    report_rel_path: str
    report_exists: bool
    report_content: str | None
    head_commit: str | None


class WorktreeManager:
    """Manages isolated Git worktrees, diff & boundary checks, merges, and Win32 cleanup."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        audit: AuditLogger,
        redactor: SecretRedactor,
        worktree_base_dir: Path,
        shared_forbidden_paths: Sequence[str] | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._redactor = redactor
        self._worktree_base_dir = worktree_base_dir.resolve(strict=False)
        self._shared_forbidden = list(shared_forbidden_paths or DEFAULT_FORBIDDEN_SHARED_PATHS)

    async def _run_git(
        self,
        cwd: Path,
        *args: str,
        check: bool = True,
    ) -> tuple[int, str, str]:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["GIT_TERMINAL_PROMPT"] = "0"
        env.setdefault("LC_ALL", "C.UTF-8")

        proc = await asyncio.create_subprocess_exec(
            "git",
            "-C",
            str(cwd),
            "-c",
            "core.quotepath=false",
            "-c",
            "core.longpaths=true",
            *args,
            cwd=str(cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await proc.communicate()
        rc = proc.returncode if proc.returncode is not None else 1
        out = self._redactor.redact(stdout_b.decode("utf-8", errors="replace"))
        err = self._redactor.redact(stderr_b.decode("utf-8", errors="replace"))
        if check and rc != 0:
            raise WorktreeError(f"git {' '.join(args)} failed (exit {rc}): {err.strip() or out.strip()}")
        return rc, out, err

    async def _ensure_git_windows_config(self, repo_root: Path) -> None:
        await self._run_git(repo_root, "config", "core.longpaths", "true")
        await self._run_git(repo_root, "config", "core.autocrlf", "input")

    async def preflight_repo(
        self,
        *,
        project_root: Path,
        run_id: str,
        create_rollback_tag: bool = True,
        allow_dirty: bool = False,
    ) -> RepoPreflightResult:
        """Verify Git repository health, cleanliness, Win32 Git settings, and create rollback tag."""
        resolver = SafePathResolver(base_dir=project_root)
        resolved_root = resolver.resolve(".", must_exist=True)

        rc, out, err = await self._run_git(
            resolved_root, "rev-parse", "--is-inside-work-tree", check=False
        )
        if rc != 0 or out.strip().lower() != "true":
            raise WorktreeError(f"{resolved_root} is not a valid Git working tree: {err.strip()}")

        rc_bare, out_bare, _ = await self._run_git(
            resolved_root, "rev-parse", "--is-bare-repository", check=False
        )
        if rc_bare == 0 and out_bare.strip().lower() == "true":
            raise WorktreeError("Bare repositories are not supported by the Orchestrator.")

        await self._ensure_git_windows_config(resolved_root)

        if not allow_dirty:
            _, status_out, _ = await self._run_git(resolved_root, "status", "--porcelain")
            if status_out.strip():
                raise DirtyRepositoryError(
                    "Базовый репозиторий содержит незакоммиченные изменения. "
                    "Зафиксируйте или уберите их в stash перед запуском оркестратора."
                )

        rc_head, head_out, head_err = await self._run_git(
            resolved_root, "rev-parse", "HEAD", check=False
        )
        if rc_head != 0 or not head_out.strip():
            raise WorktreeError(
                f"Репозиторий должен содержать хотя бы один коммит (HEAD): {head_err.strip()}"
            )
        base_commit = head_out.strip()

        _, branch_out, _ = await self._run_git(
            resolved_root, "rev-parse", "--abbrev-ref", "HEAD", check=False
        )
        base_branch = branch_out.strip() or "main"
        if base_branch == "HEAD":
            base_branch = base_commit

        rollback_tag = f"hub-rollback-{run_id[:8]}"
        if create_rollback_tag:
            await self._run_git(resolved_root, "tag", "-f", rollback_tag, base_commit)

        return RepoPreflightResult(
            repo_root=resolved_root,
            base_branch=base_branch,
            base_commit=base_commit,
            rollback_tag=rollback_tag,
        )

    async def apply_contract_freeze(
        self,
        *,
        project_root: Path,
        run_id: str,
        freeze_steps: Sequence[ContractFreezeStep],
    ) -> str:
        """Apply/commit any shared contract changes on the base branch before branching worktrees."""
        del freeze_steps
        _, status_out, _ = await self._run_git(project_root, "status", "--porcelain")
        if status_out.strip():
            await self._run_git(project_root, "add", "-A")
            await self._run_git(
                project_root,
                "-c",
                "user.name=OmniAI Hub Orchestrator",
                "-c",
                "user.email=orchestrator@omniai.local",
                "commit",
                "-m",
                f"chore(hub): contract freeze for run {run_id[:8]}",
            )
        _, head_out, _ = await self._run_git(project_root, "rev-parse", "HEAD")
        return head_out.strip()

    def build_worktree_path(self, *, run_id: str, dag_task_id: str, task_key: str) -> Path:
        """Build Win32 MAX_PATH-safe short directory path under OMNIAI_WORKTREE_DIR."""
        run_short = re.sub(r"[^a-z0-9_-]", "", run_id.lower())[:8] or "run"
        key_short = re.sub(r"[^a-z0-9_-]", "", task_key.lower())[:12] or "task"
        task_short = f"{key_short}-{dag_task_id[:6]}"
        self._worktree_base_dir.mkdir(parents=True, exist_ok=True)
        resolver = SafePathResolver(base_dir=self._worktree_base_dir)
        return resolver.resolve(f"r-{run_short}/{task_short}", must_exist=False)

    async def create_worktree(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        task_key: str,
        project_root: Path,
        base_commit: str,
    ) -> WorktreeInfo:
        """Create an isolated branch + git worktree and persist record + audit log."""
        wt_path = self.build_worktree_path(run_id=run_id, dag_task_id=dag_task_id, task_key=task_key)
        wt_path.parent.mkdir(parents=True, exist_ok=True)
        branch_name = f"hub/run-{run_id[:8]}/task-{task_key}"

        if wt_path.exists():
            await self._force_remove_directory_git(project_root, wt_path)

        await self._ensure_git_windows_config(project_root)
        await self._run_git(
            project_root,
            "worktree",
            "add",
            "-B",
            branch_name,
            str(wt_path),
            base_commit,
        )
        await self._ensure_git_windows_config(wt_path)

        wt_id = uuid4().hex
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO worktrees (
                    id, run_id, dag_task_id, branch_name, worktree_path,
                    base_commit, head_commit, status, pending_cleanup, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?);
                """,
                (
                    wt_id,
                    run_id,
                    dag_task_id,
                    branch_name,
                    str(wt_path),
                    base_commit,
                    base_commit,
                    WorktreeStatus.ACTIVE.value,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="WORKTREE_CREATED",
            actor="orchestrator",
            severity=AuditSeverity.INFO,
            target_type="worktree",
            target_id=wt_id,
            payload={
                "run_id": run_id,
                "dag_task_id": dag_task_id,
                "task_key": task_key,
                "branch_name": branch_name,
                "worktree_path": str(wt_path),
                "base_commit": base_commit,
            },
        )

        return WorktreeInfo(
            id=wt_id,
            run_id=run_id,
            dag_task_id=dag_task_id,
            branch_name=branch_name,
            worktree_path=str(wt_path),
            base_commit=base_commit,
            head_commit=base_commit,
            status=WorktreeStatus.ACTIVE,
            pending_cleanup=False,
            created_at=now,
        )

    async def _collect_porcelain_changes(
        self,
        worktree_path: Path,
    ) -> dict[str, Literal["A", "M", "D", "R", "U"]]:
        _, raw_out, _ = await self._run_git(
            worktree_path, "status", "--porcelain=v1", "-uall", "-z"
        )
        changes: dict[str, Literal["A", "M", "D", "R", "U"]] = {}
        tokens = raw_out.split("\x00")
        idx = 0
        while idx < len(tokens):
            entry = tokens[idx]
            idx += 1
            if not entry or len(entry) < 4:
                continue
            xy = entry[:2]
            raw_path = entry[3:]
            # In -z porcelain mode, renames ('R') or copies ('C') carry an extra NUL token for source path.
            if (xy[0] in {"R", "C"} or xy[1] in {"R", "C"}) and idx < len(tokens):
                idx += 1
            try:
                norm_path = normalize_repo_rel_path(raw_path)
            except ValueError:
                continue

            code: Literal["A", "M", "D", "R", "U"]
            if xy == "??":
                code = "A"
            elif "U" in xy:
                code = "U"
            elif "D" in xy:
                code = "D"
            elif "R" in xy:
                code = "R"
            elif "A" in xy:
                code = "A"
            else:
                code = "M"
            changes[norm_path] = code
        return changes

    async def _collect_commit_diff_changes(
        self,
        worktree_path: Path,
        base_commit: str,
    ) -> tuple[dict[str, Literal["A", "M", "D", "R", "U"]], dict[str, tuple[int, int]]]:
        changes: dict[str, Literal["A", "M", "D", "R", "U"]] = {}
        stats: dict[str, tuple[int, int]] = {}

        _, ns_out, _ = await self._run_git(
            worktree_path, "diff", "--name-status", "-z", base_commit, check=False
        )
        tokens = ns_out.split("\x00")
        idx = 0
        while idx < len(tokens):
            status_tok = tokens[idx]
            idx += 1
            if not status_tok:
                continue
            letter = status_tok[0].upper()
            if letter in {"R", "C"}:
                if idx + 1 >= len(tokens):
                    break
                _old_path = tokens[idx]
                new_path = tokens[idx + 1]
                idx += 2
                target = new_path
                mapped: Literal["A", "M", "D", "R", "U"] = "R"
            else:
                if idx >= len(tokens):
                    break
                target = tokens[idx]
                idx += 1
                if letter == "A":
                    mapped = "A"
                elif letter == "D":
                    mapped = "D"
                elif letter == "U":
                    mapped = "U"
                else:
                    mapped = "M"
            with contextlib.suppress(ValueError):
                changes[normalize_repo_rel_path(target)] = mapped

        _, num_out, _ = await self._run_git(
            worktree_path, "diff", "--numstat", "-z", base_commit, check=False
        )
        num_tokens = num_out.split("\x00")
        idx = 0
        while idx < len(num_tokens):
            tok = num_tokens[idx]
            idx += 1
            if not tok:
                continue
            parts = tok.split("\t")
            if len(parts) < 3:
                continue
            ins_raw, del_raw, path_part = parts[0], parts[1], parts[2]
            if not path_part and idx + 1 < len(num_tokens):
                # Rename in -z numstat emits empty path before NUL old\0new\0
                _old_p = num_tokens[idx]
                path_part = num_tokens[idx + 1]
                idx += 2
            ins = int(ins_raw) if ins_raw.isdigit() else 0
            dels = int(del_raw) if del_raw.isdigit() else 0
            with contextlib.suppress(ValueError):
                stats[normalize_repo_rel_path(path_part)] = (ins, dels)

        return changes, stats

    async def inspect_worktree(
        self,
        *,
        worktree_path: Path,
        base_commit: str,
        task_key: str,
        allowed_paths: Sequence[str],
        forbidden_paths: Sequence[str],
    ) -> WorktreeDiffInspection:
        """Compute full diff vs base_commit (tracked + untracked) and strictly audit allowed_paths."""
        porcelain = await self._collect_porcelain_changes(worktree_path)
        diff_changes, diff_stats = await self._collect_commit_diff_changes(worktree_path, base_commit)

        merged_types: dict[str, Literal["A", "M", "D", "R", "U"]] = {**diff_changes}
        for path, code in porcelain.items():
            merged_types.setdefault(path, code)

        report_rel = expected_task_report_path(task_key)
        report_file = worktree_path / report_rel
        report_exists = False
        report_content: str | None = None
        if report_file.is_file():
            raw_report = report_file.read_text(encoding="utf-8", errors="replace")
            if raw_report.strip():
                report_exists = True
                report_content = self._redactor.redact(raw_report)

        changed_files: list[OrchestratorDiffFile] = []
        violations: list[str] = []
        untracked_patch_parts: list[str] = []

        for rel_path in sorted(merged_types.keys(), key=str.lower):
            change_code = merged_types[rel_path]
            ins, dels = diff_stats.get(rel_path, (0, 0))

            if rel_path.lower() == report_rel.lower():
                within_ok, violation_reason = True, None
            else:
                within_ok, violation_reason = is_path_within_boundaries(
                    rel_path,
                    allowed_paths=allowed_paths,
                    forbidden_paths=forbidden_paths,
                    shared_forbidden_paths=self._shared_forbidden,
                )

            if not within_ok and violation_reason:
                violations.append(f"{rel_path}: {violation_reason}")

            # Estimate line insertions and patch preview for new untracked files
            if rel_path not in diff_stats and change_code == "A":
                candidate = worktree_path / rel_path
                if candidate.is_file():
                    try:
                        text = candidate.read_text(encoding="utf-8", errors="replace")
                        lines = text.splitlines()
                        ins = len(lines)
                        preview_lines = "\n".join(f"+{ln}" for ln in lines[:60])
                        untracked_patch_parts.append(
                            f"diff --git a/{rel_path} b/{rel_path}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel_path}\n{preview_lines}"
                        )
                    except OSError:
                        pass

            changed_files.append(
                OrchestratorDiffFile(
                    path=rel_path,
                    change_type=change_code,
                    insertions=ins,
                    deletions=dels,
                    within_allowed_paths=within_ok,
                    violation_reason=violation_reason,
                )
            )

        _, raw_patch, _ = await self._run_git(
            worktree_path, "diff", base_commit, check=False
        )
        full_patch = raw_patch
        if untracked_patch_parts:
            extra_patch = "\n".join(untracked_patch_parts)
            full_patch = f"{raw_patch.rstrip()}\n{extra_patch}".strip() if raw_patch.strip() else extra_patch
        if len(full_patch) > _MAX_PATCH_CHARS:
            full_patch = full_patch[:_MAX_PATCH_CHARS] + "\n... [diff truncated]"
        safe_patch = self._redactor.redact(full_patch)

        _, head_out, _ = await self._run_git(worktree_path, "rev-parse", "HEAD", check=False)
        head_commit = head_out.strip() or None

        return WorktreeDiffInspection(
            boundary_ok=len(violations) == 0,
            violations=violations,
            changed_files=changed_files,
            diff_patch=safe_patch,
            report_rel_path=report_rel,
            report_exists=report_exists,
            report_content=report_content,
            head_commit=head_commit,
        )

    async def commit_worktree_if_dirty(
        self,
        *,
        worktree_id: str,
        worktree_path: Path,
        base_commit: str,
        run_id: str,
        task_key: str,
        allowed_paths: Sequence[str],
        forbidden_paths: Sequence[str],
    ) -> WorktreeDiffInspection:
        """Audit boundaries and commit valid worker changes cleanly on its branch."""
        inspection = await self.inspect_worktree(
            worktree_path=worktree_path,
            base_commit=base_commit,
            task_key=task_key,
            allowed_paths=allowed_paths,
            forbidden_paths=forbidden_paths,
        )
        if not inspection.boundary_ok:
            raise BoundaryViolationError(task_key, inspection.violations)

        _, status_out, _ = await self._run_git(worktree_path, "status", "--porcelain")
        if status_out.strip():
            await self._run_git(worktree_path, "add", "-A")
            await self._run_git(
                worktree_path,
                "-c",
                "user.name=OmniAI Hub Worker",
                "-c",
                "user.email=worker@omniai.local",
                "commit",
                "-m",
                f"feat(hub): {task_key} (run {run_id[:8]})",
            )

        _, head_out, _ = await self._run_git(worktree_path, "rev-parse", "HEAD")
        head_commit = head_out.strip()
        inspection.head_commit = head_commit

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                "UPDATE worktrees SET head_commit = ? WHERE id = ?;",
                (head_commit, worktree_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        return inspection

    async def merge_branches_in_order(
        self,
        *,
        project_root: Path,
        run_id: str,
        base_branch: str,
        rollback_tag: str,
        branches_in_topo_order: Sequence[str],
        worktree_ids: Sequence[str],
    ) -> str:
        """Sequentially merge validated task branches onto base_branch with atomic rollback on conflict."""
        await self._ensure_git_windows_config(project_root)
        await self._run_git(project_root, "checkout", base_branch)

        for branch in branches_in_topo_order:
            rc, out, err = await self._run_git(
                project_root,
                "-c",
                "user.name=OmniAI Hub Orchestrator",
                "-c",
                "user.email=orchestrator@omniai.local",
                "merge",
                "--no-ff",
                "-m",
                f"chore(hub): merge {branch}",
                branch,
                check=False,
            )
            if rc != 0:
                await self._run_git(project_root, "merge", "--abort", check=False)
                await self.rollback_to_snapshot(
                    project_root=project_root,
                    run_id=run_id,
                    base_branch=base_branch,
                    rollback_tag=rollback_tag,
                    reason=f"Merge conflict on branch {branch}: {err.strip() or out.strip()}",
                )
                raise MergeConflictError(
                    f"Merge conflict on branch {branch}; rolled back to {rollback_tag}."
                )

        _, final_head, _ = await self._run_git(project_root, "rev-parse", "HEAD")
        merged_commit = final_head.strip()

        if worktree_ids:
            conn = await self._db.open_connection()
            try:
                placeholders = ",".join("?" for _ in worktree_ids)
                await conn.execute(
                    f"UPDATE worktrees SET status = ? WHERE id IN ({placeholders});",
                    (WorktreeStatus.MERGED.value, *worktree_ids),
                )
                await conn.commit()
            finally:
                await conn.close()

        await self._audit.log_event(
            event_type="WORKTREE_MERGED",
            actor="orchestrator",
            severity=AuditSeverity.INFO,
            target_type="orchestrator_run",
            target_id=run_id,
            payload={
                "base_branch": base_branch,
                "rollback_tag": rollback_tag,
                "merged_branches": list(branches_in_topo_order),
                "merged_commit": merged_commit,
            },
        )
        return merged_commit

    async def rollback_to_snapshot(
        self,
        *,
        project_root: Path,
        run_id: str,
        base_branch: str,
        rollback_tag: str,
        reason: str = "User requested rollback",
    ) -> str:
        """Reset base_branch cleanly to rollback_tag and log audit entry."""
        await self._run_git(project_root, "merge", "--abort", check=False)
        await self._run_git(project_root, "checkout", base_branch, check=False)
        await self._run_git(project_root, "reset", "--hard", rollback_tag)
        _, head_out, _ = await self._run_git(project_root, "rev-parse", "HEAD")
        restored = head_out.strip()

        await self._audit.log_event(
            event_type="WORKTREE_ROLLBACK",
            actor="orchestrator",
            severity=AuditSeverity.WARN,
            target_type="orchestrator_run",
            target_id=run_id,
            payload={
                "base_branch": base_branch,
                "rollback_tag": rollback_tag,
                "restored_commit": restored,
                "reason": reason,
            },
        )
        return restored

    async def _force_remove_directory_git(self, repo_root: Path, wt_path: Path) -> bool:
        """Attempt Windows-safe worktree directory removal with retries for transient Defender/handle locks."""
        for attempt in range(3):
            rc, _out, _err = await self._run_git(
                repo_root, "worktree", "remove", "--force", str(wt_path), check=False
            )
            if rc == 0 and not wt_path.exists():
                return True
            if wt_path.exists():
                with contextlib.suppress(OSError):
                    shutil.rmtree(wt_path)
            if not wt_path.exists():
                await self._run_git(repo_root, "worktree", "prune", check=False)
                return True
            if attempt < 2:
                await asyncio.sleep(0.3)

        await self._run_git(repo_root, "worktree", "prune", check=False)
        return not wt_path.exists()

    async def cleanup_run_worktrees(
        self,
        *,
        run_id: str,
        project_root: Path,
        delete_branches: bool = True,
    ) -> list[WorktreeInfo]:
        """Remove all worktree directories & temporary branches for a run; mark locked ones PENDING_CLEANUP."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM worktrees WHERE run_id = ? ORDER BY created_at ASC;",
                (run_id,),
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        for row in rows:
            wt_id = str(row["id"])
            wt_path = Path(str(row["worktree_path"]))
            branch_name = str(row["branch_name"])
            was_merged = str(row["status"]) == WorktreeStatus.MERGED.value
            removed = await self._force_remove_directory_git(project_root, wt_path)

            if removed:
                if delete_branches:
                    await self._run_git(project_root, "branch", "-D", branch_name, check=False)
                new_status = (
                    WorktreeStatus.MERGED.value if was_merged else WorktreeStatus.PRUNED.value
                )
                now = utc_now_iso()
                conn = await self._db.open_connection()
                try:
                    await conn.execute(
                        """
                        UPDATE worktrees
                        SET status = ?, pending_cleanup = 0, removed_at = ?
                        WHERE id = ?;
                        """,
                        (new_status, now, wt_id),
                    )
                    await conn.commit()
                finally:
                    await conn.close()
            else:
                conn = await self._db.open_connection()
                try:
                    await conn.execute(
                        """
                        UPDATE worktrees
                        SET status = ?, pending_cleanup = 1
                        WHERE id = ?;
                        """,
                        (WorktreeStatus.PENDING_CLEANUP.value, wt_id),
                    )
                    await conn.commit()
                finally:
                    await conn.close()
                logger.warning(
                    "Worktree directory remained locked on Windows; marked PENDING_CLEANUP: %s",
                    wt_path,
                    extra={"event": "worktree_pending_cleanup"},
                )

        # Clean up the short parent folder r-<run_short> if empty
        run_short = re.sub(r"[^a-z0-9_-]", "", run_id.lower())[:8] or "run"
        parent_dir = self._worktree_base_dir / f"r-{run_short}"
        if parent_dir.is_dir():
            with contextlib.suppress(OSError):
                if not any(parent_dir.iterdir()):
                    parent_dir.rmdir()

        await self._run_git(project_root, "worktree", "prune", check=False)
        return await self.list_run_worktrees(run_id)

    async def list_run_worktrees(self, run_id: str) -> list[WorktreeInfo]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM worktrees WHERE run_id = ? ORDER BY created_at ASC;",
                (run_id,),
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        return [
            WorktreeInfo(
                id=str(r["id"]),
                run_id=str(r["run_id"]),
                dag_task_id=str(r["dag_task_id"]),
                branch_name=str(r["branch_name"]),
                worktree_path=str(r["worktree_path"]),
                base_commit=str(r["base_commit"]),
                head_commit=str(r["head_commit"]) if r["head_commit"] else None,
                status=WorktreeStatus(str(r["status"])),
                pending_cleanup=bool(r["pending_cleanup"]),
                created_at=str(r["created_at"]),
                removed_at=str(r["removed_at"]) if r["removed_at"] else None,
            )
            for r in rows
        ]

    async def prune_orphaned_worktrees(self) -> int:
        """Clean up PENDING_CLEANUP worktrees left from crashed sessions and prune git metadata."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT w.id, w.worktree_path, w.branch_name, w.status, p.root_path
                FROM worktrees w
                JOIN orchestrator_runs r ON r.id = w.run_id
                JOIN projects p ON p.id = r.project_id
                WHERE w.pending_cleanup = 1
                   OR (
                       w.status = 'ACTIVE'
                       AND r.status IN ('COMPLETED', 'FAILED', 'ROLLED_BACK', 'CANCELLED')
                   );
                """
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        cleaned = 0
        seen_repos: set[Path] = set()
        for row in rows:
            wt_id = str(row["id"])
            wt_path = Path(str(row["worktree_path"]))
            branch_name = str(row["branch_name"])
            repo_root = Path(str(row["root_path"]))
            if not repo_root.exists():
                continue
            seen_repos.add(repo_root)
            removed = await self._force_remove_directory_git(repo_root, wt_path)
            if removed:
                await self._run_git(repo_root, "branch", "-D", branch_name, check=False)
                now = utc_now_iso()
                conn = await self._db.open_connection()
                try:
                    await conn.execute(
                        """
                        UPDATE worktrees
                        SET status = ?, pending_cleanup = 0, removed_at = ?
                        WHERE id = ?;
                        """,
                        (WorktreeStatus.PRUNED.value, now, wt_id),
                    )
                    await conn.commit()
                finally:
                    await conn.close()
                cleaned += 1

        for repo in seen_repos:
            await self._run_git(repo, "worktree", "prune", check=False)
        return cleaned


def serialize_diff_files_json(files: Sequence[OrchestratorDiffFile]) -> str:
    return json.dumps([f.model_dump(mode="json") for f in files], ensure_ascii=False)
