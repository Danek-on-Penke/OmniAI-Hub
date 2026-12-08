"""Project registry, AGENTS.md reading, and SafePathResolver-guarded file access."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    Project,
    ProjectAgentsMdResponse,
    ProjectCreateRequest,
    ProjectFileContentResponse,
    ProjectFileEntry,
    ProjectFileMutationResponse,
    utc_now_iso,
)
from app.core.security import PathSecurityError, SafePathResolver, SelfEditGuard
from app.skills.skill_loader import SkillLoaderService

IGNORED_PROJECT_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "dist",
        "build",
        "target",
    }
)


class ProjectConflictError(ValueError):
    """Raised when registering a project root_path that already exists."""


class ProjectService:
    """Manages local code repository registrations, active workspace, AGENTS.md, and file reads."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        repo_root: Path,
        skill_loader: SkillLoaderService | None = None,
        audit: AuditLogger | None = None,
        running_repo_root: Path | None = None,
    ) -> None:
        self._db = db
        self._repo_root = repo_root
        self._skill_loader = skill_loader
        self._audit = audit
        self._self_guard = SelfEditGuard(running_repo_root=running_repo_root or repo_root)

    @staticmethod
    def _row_to_project(row: object) -> Project:
        r = row  # aiosqlite.Row
        return Project(
            id=str(r["id"]),  # type: ignore[index]
            name=str(r["name"]),  # type: ignore[index]
            root_path=str(r["root_path"]),  # type: ignore[index]
            default_branch=str(r["default_branch"]),  # type: ignore[index]
            is_active=bool(r["is_active"]),  # type: ignore[index]
        )

    @staticmethod
    def _compute_agents_hash(root_dir: Path) -> str | None:
        agents_path = root_dir / "AGENTS.md"
        if not agents_path.is_file():
            return None
        try:
            raw = agents_path.read_bytes()
            return hashlib.sha256(raw).hexdigest()
        except OSError:
            return None

    async def ensure_default_project(self) -> None:
        """Seed repo_root as default active project on first boot when no projects exist."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT COUNT(*) FROM projects;")
            cnt_row = await cur.fetchone()
            cnt = int(cnt_row[0]) if cnt_row is not None else 0
            await cur.close()
            if cnt == 0 and (self._repo_root / "AGENTS.md").is_file():
                now = utc_now_iso()
                agents_hash = self._compute_agents_hash(self._repo_root)
                await conn.execute(
                    """
                    INSERT INTO projects (
                        id, name, root_path, default_branch, agents_md_hash,
                        is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, 'main', ?, 1, ?, ?);
                    """,
                    (
                        "default-workspace",
                        self._repo_root.name or "omniai-hub",
                        str(self._repo_root.resolve()),
                        agents_hash,
                        now,
                        now,
                    ),
                )
                await conn.commit()
        finally:
            await conn.close()

        active = await self.get_active_project()
        if active and self._skill_loader is not None:
            self._skill_loader.set_active_project_root(Path(active.root_path))

    async def list_projects(self) -> list[Project]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM projects ORDER BY is_active DESC, created_at ASC;"
            )
            rows = list(await cur.fetchall())
            await cur.close()
            return [self._row_to_project(r) for r in rows]
        finally:
            await conn.close()

    async def get_project(self, project_id: str) -> Project | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT * FROM projects WHERE id = ?;", (project_id,))
            row = await cur.fetchone()
            await cur.close()
            return self._row_to_project(row) if row is not None else None
        finally:
            await conn.close()

    async def get_active_project(self) -> Project | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM projects WHERE is_active = 1 ORDER BY updated_at DESC LIMIT 1;"
            )
            row = await cur.fetchone()
            await cur.close()
            return self._row_to_project(row) if row is not None else None
        finally:
            await conn.close()

    async def create_project(self, body: ProjectCreateRequest) -> Project:
        candidate = Path(body.root_path)
        if not candidate.exists() or not candidate.is_dir():
            raise FileNotFoundError(f"Project directory does not exist: {body.root_path}")

        resolver = SafePathResolver(base_dir=candidate)
        resolved_root = resolver.resolve(".", must_exist=True)
        if not resolved_root.is_dir():
            raise ValueError(f"Project path is not a directory: {resolved_root}")

        root_str = str(resolved_root)
        agents_hash = self._compute_agents_hash(resolved_root)
        project_id = uuid4().hex
        now = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            dup_cur = await conn.execute(
                "SELECT id FROM projects WHERE LOWER(root_path) = LOWER(?);",
                (root_str,),
            )
            dup = await dup_cur.fetchone()
            await dup_cur.close()
            if dup is not None:
                raise ProjectConflictError(f"Project at {root_str!r} is already registered.")

            act_cur = await conn.execute("SELECT COUNT(*) FROM projects WHERE is_active = 1;")
            act_row = await act_cur.fetchone()
            has_active = (int(act_row[0]) if act_row is not None else 0) > 0
            await act_cur.close()
            is_active = 0 if has_active else 1

            await conn.execute(
                """
                INSERT INTO projects (
                    id, name, root_path, default_branch, agents_md_hash,
                    is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    project_id,
                    body.name.strip(),
                    root_str,
                    body.default_branch.strip() or "main",
                    agents_hash,
                    is_active,
                    now,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        project = Project(
            id=project_id,
            name=body.name.strip(),
            root_path=root_str,
            default_branch=body.default_branch.strip() or "main",
            is_active=bool(is_active),
        )
        if project.is_active and self._skill_loader is not None:
            self._skill_loader.set_active_project_root(resolved_root)
        return project

    async def activate_project(self, project_id: str) -> Project | None:
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT * FROM projects WHERE id = ?;", (project_id,))
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return None

            await conn.execute("BEGIN IMMEDIATE;")
            await conn.execute("UPDATE projects SET is_active = 0, updated_at = ?;", (now,))
            await conn.execute(
                "UPDATE projects SET is_active = 1, updated_at = ? WHERE id = ?;",
                (now, project_id),
            )
            await conn.commit()

            cur2 = await conn.execute("SELECT * FROM projects WHERE id = ?;", (project_id,))
            updated = await cur2.fetchone()
            await cur2.close()
        except Exception:
            await conn.rollback()
            raise
        finally:
            await conn.close()

        assert updated is not None
        proj = self._row_to_project(updated)
        if self._skill_loader is not None:
            self._skill_loader.set_active_project_root(Path(proj.root_path))
        return proj

    async def read_agents_md(self, project_id: str) -> ProjectAgentsMdResponse:
        project = await self.get_project(project_id)
        if project is None:
            raise FileNotFoundError(f"Project {project_id!r} not found.")

        resolver = SafePathResolver(base_dir=Path(project.root_path))
        agents_path = resolver.resolve("AGENTS.md", must_exist=False)
        if not agents_path.is_file():
            return ProjectAgentsMdResponse(
                project_id=project.id,
                exists=False,
                content="",
                sha256=None,
                updated_at=None,
            )

        content = agents_path.read_text(encoding="utf-8", errors="replace")
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        mtime = datetime.fromtimestamp(agents_path.stat().st_mtime, tz=UTC).isoformat(
            timespec="milliseconds"
        ).replace("+00:00", "Z")
        return ProjectAgentsMdResponse(
            project_id=project.id,
            exists=True,
            content=content,
            sha256=sha,
            updated_at=mtime,
        )

    async def list_files(
        self,
        project_id: str,
        *,
        query: str | None = None,
        limit: int = 50,
        include_dirs: bool = False,
    ) -> list[ProjectFileEntry]:
        project = await self.get_project(project_id)
        if project is None:
            raise FileNotFoundError(f"Project {project_id!r} not found.")

        root_dir = Path(project.root_path)
        resolver = SafePathResolver(base_dir=root_dir)
        q_low = query.strip().lower() if query else ""

        results: list[ProjectFileEntry] = []
        scanned = 0
        for dirpath, dirnames, filenames in os.walk(root_dir):
            dirnames[:] = sorted(
                d for d in dirnames if d not in IGNORED_PROJECT_DIRS and not d.startswith(".hub")
            )
            if include_dirs:
                for dname in dirnames:
                    scanned += 1
                    if scanned > 6000:
                        break
                    full_dir = Path(dirpath) / dname
                    try:
                        rel_dir = full_dir.relative_to(root_dir).as_posix()
                    except ValueError:
                        continue
                    if q_low and q_low not in rel_dir.lower():
                        continue
                    try:
                        resolver.resolve(rel_dir, must_exist=True)
                    except (PathSecurityError, FileNotFoundError, OSError):
                        continue
                    results.append(
                        ProjectFileEntry(rel_path=rel_dir, size_bytes=0, entry_type="dir")
                    )
                    if len(results) >= limit:
                        return results
            for fname in sorted(filenames):
                scanned += 1
                if scanned > 6000:
                    break
                full_path = Path(dirpath) / fname
                try:
                    rel = full_path.relative_to(root_dir).as_posix()
                except ValueError:
                    continue
                if q_low and q_low not in rel.lower():
                    continue
                try:
                    safe_path = resolver.resolve(rel, must_exist=True)
                    size_bytes = safe_path.stat().st_size
                except (PathSecurityError, FileNotFoundError, OSError):
                    continue
                results.append(ProjectFileEntry(rel_path=rel, size_bytes=size_bytes, entry_type="file"))
                if len(results) >= limit:
                    return results
            if scanned > 6000:
                break

        return results

    @staticmethod
    def _validate_ide_rel_path(
        root_dir: Path,
        rel_path: str,
        *,
        must_exist: bool,
    ) -> tuple[Path, str]:
        raw_segments = [seg for seg in re.split(r"[\\/]+", rel_path.strip()) if seg]
        if ".." in raw_segments:
            raise PathSecurityError(f"Parent traversal '..' is forbidden in IDE paths: {rel_path!r}")

        resolver = SafePathResolver(base_dir=root_dir)
        safe_path = resolver.resolve(rel_path, must_exist=must_exist)
        resolved_root = resolver.base_dir
        try:
            norm_rel = safe_path.relative_to(resolved_root).as_posix()
        except ValueError as exc:
            raise PathSecurityError(f"Path outside project root: {rel_path!r}") from exc

        if not norm_rel or norm_rel == ".":
            raise PathSecurityError("Operating directly on project root directory is forbidden.")

        parts = [seg for seg in norm_rel.split("/") if seg]
        if any(seg.lower() == ".git" for seg in parts):
            raise PathSecurityError("Access to .git internal files is forbidden.")
        if any(seg.lower() == ".env" or seg.lower().startswith(".env.") for seg in parts):
            raise PathSecurityError("Editing or deleting .env secret files via IDE API is forbidden.")

        return safe_path, norm_rel

    async def _assess_and_audit_ide_mutation(
        self,
        *,
        project: Project,
        root_dir: Path,
        norm_rel: str,
        action: Literal["write", "mkdir", "delete"],
        event_type: str,
        extra_payload: dict[str, object] | None = None,
    ) -> tuple[bool, Literal["NORMAL", "HIGH_RISK"], list[str], str | None]:
        assessment = self._self_guard.assess_paths([norm_rel], target_repo_root=root_dir)
        warning: str | None = None
        if assessment.immutable_core_hits:
            warning = (
                f"Самозащита (HIGH_RISK): изменён защищённый файл контура ядра `{norm_rel}`. "
                "Изменение записано в audit_logs."
            )
        elif assessment.is_self_repo:
            warning = (
                f"Режим self-repo (OmniAI Hub): файл `{norm_rel}` изменён напрямую, "
                "событие зафиксировано в audit_logs."
            )

        if self._audit is not None and (assessment.is_self_repo or assessment.immutable_core_hits):
            severity = AuditSeverity.WARN if assessment.immutable_core_hits else AuditSeverity.INFO
            payload: dict[str, object] = {
                "project_id": project.id,
                "rel_path": norm_rel,
                "action": action,
                "is_self_repo": assessment.is_self_repo,
                "risk_level": assessment.risk_level,
                "immutable_core_hits": assessment.immutable_core_hits,
            }
            if extra_payload:
                payload.update(extra_payload)
            await self._audit.log_event(
                event_type=event_type,
                actor="user",
                severity=severity,
                target_type="project_file",
                target_id=f"{project.id}:{norm_rel}",
                payload=payload,
            )

        return (
            assessment.is_self_repo,
            assessment.risk_level,
            list(assessment.immutable_core_hits),
            warning,
        )

    async def write_file(
        self,
        project_id: str,
        *,
        rel_path: str,
        content: str,
    ) -> ProjectFileMutationResponse:
        project = await self.get_project(project_id)
        if project is None:
            raise FileNotFoundError(f"Project {project_id!r} not found.")

        root_dir = Path(project.root_path)
        target, norm_rel = self._validate_ide_rel_path(root_dir, rel_path, must_exist=False)
        if target.exists() and target.is_dir():
            raise ValueError(f"Cannot overwrite directory as a file: {norm_rel}")

        created = not target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-validate after ensuring parent directories exist (blocks race/junction tricks)
        target, norm_rel = self._validate_ide_rel_path(root_dir, norm_rel, must_exist=False)

        raw_bytes = content.encode("utf-8")
        tmp_path = target.parent / f".{target.name}.{uuid4().hex[:8]}.tmp"
        try:
            tmp_path.write_bytes(raw_bytes)
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path.exists():
                with contextlib.suppress(OSError):
                    tmp_path.unlink()
            raise

        is_self, risk_lvl, core_hits, warning = await self._assess_and_audit_ide_mutation(
            project=project,
            root_dir=root_dir,
            norm_rel=norm_rel,
            action="write",
            event_type="PROJECT_FILE_WRITTEN",
            extra_payload={"created": created, "size_bytes": len(raw_bytes)},
        )
        return ProjectFileMutationResponse(
            project_id=project.id,
            rel_path=norm_rel,
            created=created,
            deleted=False,
            size_bytes=len(raw_bytes),
            is_self_repo=is_self,
            risk_level=risk_lvl,
            immutable_core_hits=core_hits,
            warning=warning,
        )

    async def mkdir(
        self,
        project_id: str,
        *,
        rel_path: str,
    ) -> ProjectFileMutationResponse:
        project = await self.get_project(project_id)
        if project is None:
            raise FileNotFoundError(f"Project {project_id!r} not found.")

        root_dir = Path(project.root_path)
        target, norm_rel = self._validate_ide_rel_path(root_dir, rel_path, must_exist=False)
        if target.exists() and not target.is_dir():
            raise ProjectConflictError(f"A file already exists at directory path: {norm_rel}")

        created = not target.exists()
        target.mkdir(parents=True, exist_ok=True)

        is_self, risk_lvl, core_hits, warning = await self._assess_and_audit_ide_mutation(
            project=project,
            root_dir=root_dir,
            norm_rel=norm_rel,
            action="mkdir",
            event_type="PROJECT_DIR_CREATED",
            extra_payload={"created": created},
        )
        return ProjectFileMutationResponse(
            project_id=project.id,
            rel_path=norm_rel,
            created=created,
            deleted=False,
            size_bytes=0,
            is_self_repo=is_self,
            risk_level=risk_lvl,
            immutable_core_hits=core_hits,
            warning=warning,
        )

    async def delete_file(
        self,
        project_id: str,
        *,
        rel_path: str,
    ) -> ProjectFileMutationResponse:
        project = await self.get_project(project_id)
        if project is None:
            raise FileNotFoundError(f"Project {project_id!r} not found.")

        root_dir = Path(project.root_path)
        target, norm_rel = self._validate_ide_rel_path(root_dir, rel_path, must_exist=False)
        if not target.exists():
            raise FileNotFoundError(f"File not found: {norm_rel}")
        if target.is_dir():
            raise ValueError(f"Deleting directories via file delete endpoint is not allowed: {norm_rel}")
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {norm_rel}")

        size_bytes = target.stat().st_size
        target.unlink()

        is_self, risk_lvl, core_hits, warning = await self._assess_and_audit_ide_mutation(
            project=project,
            root_dir=root_dir,
            norm_rel=norm_rel,
            action="delete",
            event_type="PROJECT_FILE_DELETED",
            extra_payload={"size_bytes": size_bytes},
        )
        return ProjectFileMutationResponse(
            project_id=project.id,
            rel_path=norm_rel,
            created=False,
            deleted=True,
            size_bytes=size_bytes,
            is_self_repo=is_self,
            risk_level=risk_lvl,
            immutable_core_hits=core_hits,
            warning=warning,
        )

    async def read_file(
        self,
        project_id: str,
        *,
        rel_path: str,
        max_bytes: int = 262_144,
    ) -> ProjectFileContentResponse:
        project = await self.get_project(project_id)
        if project is None:
            raise FileNotFoundError(f"Project {project_id!r} not found.")

        root_dir = Path(project.root_path)
        resolver = SafePathResolver(base_dir=root_dir)
        safe_path = resolver.resolve(rel_path, must_exist=True)
        if not safe_path.is_file():
            raise FileNotFoundError(f"Path is not a regular file: {rel_path}")

        norm_rel = safe_path.relative_to(resolver.base_dir).as_posix()
        raw_bytes = safe_path.read_bytes()
        total_size = len(raw_bytes)
        truncated = total_size > max_bytes
        sample = raw_bytes[:max_bytes]
        if b"\x00" in sample:
            raise ValueError(f"Binary file cannot be read as UTF-8 text: {norm_rel}")

        content = sample.decode("utf-8", errors="replace")
        return ProjectFileContentResponse(
            project_id=project.id,
            rel_path=norm_rel,
            content=content,
            size_bytes=total_size,
            truncated=truncated,
        )
