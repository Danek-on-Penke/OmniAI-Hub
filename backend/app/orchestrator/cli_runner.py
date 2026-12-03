"""Windows 11 ConPTY/Subprocess CLI Runner with Win32 Job Objects, Guardrails, and WS batching."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import importlib.util
import json
import logging
import os
import shutil
import sys
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.core.guardrails import GuardrailsEngine
from app.core.models import (
    CliConfig,
    GuardrailDecision,
    OrchestratorTaskLogEntry,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import SecretRedactor, SecretVault
from app.network.proxy_router import ProxyRouter

logger = logging.getLogger("omniai.orchestrator.cli_runner")

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]

_MAX_LOG_ENTRIES_PER_TASK = 5000
_BATCH_INTERVAL_SEC = 0.05


@dataclass(slots=True)
class CliExecutionResult:
    exit_code: int
    stdout_text: str
    stderr_text: str
    killed_by_timeout: bool = False
    aborted: bool = False
    quota_exhausted: bool = False


class _Win32JobGuard:
    """Binds spawned Windows child processes to a Job Object with KILL_ON_JOB_CLOSE."""

    def __init__(self) -> None:
        self._handle: Any = None
        if sys.platform != "win32":
            return
        try:
            import win32api  # type: ignore[import-untyped]
            import win32con  # type: ignore[import-untyped]
            import win32job  # type: ignore[import-untyped]

            job = win32job.CreateJobObject(None, "")
            info = win32job.QueryInformationJobObject(
                job, win32job.JobObjectExtendedLimitInformation
            )
            info["BasicLimitInformation"]["LimitFlags"] |= (
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(
                job, win32job.JobObjectExtendedLimitInformation, info
            )
            self._win32api = win32api
            self._win32con = win32con
            self._win32job = win32job
            self._handle = job
        except Exception as exc:
            logger.debug("Win32 Job Object setup skipped: %s", exc)
            self._handle = None

    def attach_pid(self, pid: int) -> None:
        if self._handle is None or pid <= 0:
            return
        try:
            proc_handle = self._win32api.OpenProcess(
                self._win32con.PROCESS_ALL_ACCESS, False, pid
            )
            try:
                self._win32job.AssignProcessToJobObject(self._handle, proc_handle)
            finally:
                self._win32api.CloseHandle(proc_handle)
        except Exception as exc:
            logger.debug("AssignProcessToJobObject skipped for pid=%s: %s", pid, exc)

    def terminate_and_close(self) -> None:
        if self._handle is None:
            return
        with contextlib.suppress(Exception):
            self._win32job.TerminateJobObject(self._handle, 1)
        with contextlib.suppress(Exception):
            self._win32api.CloseHandle(self._handle)
        self._handle = None


@dataclass
class _ActiveSession:
    run_id: str
    dag_task_id: str
    backend: Literal["subprocess", "conpty"]
    process: asyncio.subprocess.Process | Any
    job: _Win32JobGuard
    aborted: bool = False
    pty_obj: Any = None
    loop: asyncio.AbstractEventLoop | None = None

    async def write_input(self, data: str) -> bool:
        if self.backend == "conpty" and self.pty_obj is not None:
            with contextlib.suppress(Exception):
                self.pty_obj.write(data)
                return True
            return False
        proc = self.process
        stdin = getattr(proc, "stdin", None)
        if stdin is None or stdin.is_closing():
            return False
        stdin.write(data.encode("utf-8", errors="replace"))
        with contextlib.suppress(Exception):
            await stdin.drain()
        return True

    def resize(self, cols: int, rows: int) -> bool:
        if self.backend == "conpty" and self.pty_obj is not None:
            with contextlib.suppress(Exception):
                self.pty_obj.setwinsize(rows, cols)
                return True
        return False

    def kill_tree(self) -> None:
        self.aborted = True
        self.job.terminate_and_close()
        if self.backend == "conpty" and self.pty_obj is not None:
            with contextlib.suppress(Exception):
                self.pty_obj.terminate()
            return
        proc = self.process
        if proc is not None and getattr(proc, "returncode", None) is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()


@dataclass
class _TaskLogRing:
    entries: deque[OrchestratorTaskLogEntry] = field(
        default_factory=lambda: deque(maxlen=_MAX_LOG_ENTRIES_PER_TASK)
    )
    next_seq: int = 0
    total_seen: int = 0


def conpty_available() -> bool:
    """Return True when optional pywinpty is installed."""
    return sys.platform == "win32" and importlib.util.find_spec("winpty") is not None


class CliRunnerService:
    """Runs Contour C workers & verification commands with Win32 Job Objects, UTF-8, and WS streaming."""

    def __init__(
        self,
        *,
        redactor: SecretRedactor,
        vault: SecretVault,
        proxy_router: ProxyRouter,
        guardrails: GuardrailsEngine,
        ws_emit: WsEmitCallback | None = None,
    ) -> None:
        self._redactor = redactor
        self._vault = vault
        self._proxy_router = proxy_router
        self._guardrails = guardrails
        self._ws_emit = ws_emit
        self._sessions: dict[tuple[str, str], _ActiveSession] = {}
        self._logs: dict[tuple[str, str], _TaskLogRing] = {}
        self._lock = asyncio.Lock()

    def _append_log(
        self,
        run_id: str,
        dag_task_id: str,
        stream: Literal["stdout", "stderr", "system"],
        chunk_utf8: str,
    ) -> None:
        ring = self._logs.setdefault((run_id, dag_task_id), _TaskLogRing())
        entry = OrchestratorTaskLogEntry(
            seq=ring.next_seq,
            stream=stream,
            timestamp=utc_now_iso(),
            chunk_utf8=chunk_utf8,
        )
        ring.next_seq += 1
        ring.total_seen += 1
        ring.entries.append(entry)

    def get_task_logs(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        offset: int = 0,
        limit: int = 500,
    ) -> tuple[int, list[OrchestratorTaskLogEntry]]:
        ring = self._logs.get((run_id, dag_task_id))
        if ring is None:
            return 0, []
        items = [e for e in ring.entries if e.seq >= offset][:limit]
        return ring.next_seq, items

    async def send_pty_input(self, *, run_id: str, dag_task_id: str, data: str) -> bool:
        session = self._sessions.get((run_id, dag_task_id))
        if session is None:
            return False
        return await session.write_input(data)

    async def resize_pty(
        self, *, run_id: str, dag_task_id: str, cols: int, rows: int
    ) -> bool:
        session = self._sessions.get((run_id, dag_task_id))
        if session is None:
            return False
        return session.resize(cols, rows)

    async def abort_task(self, *, run_id: str, dag_task_id: str) -> bool:
        session = self._sessions.get((run_id, dag_task_id))
        if session is None:
            return False
        session.kill_tree()
        return True

    async def abort_run(self, run_id: str) -> int:
        killed = 0
        for (r_id, _t_id), session in list(self._sessions.items()):
            if r_id == run_id:
                session.kill_tree()
                killed += 1
        return killed

    async def abort_all(self) -> None:
        for session in list(self._sessions.values()):
            session.kill_tree()
        self._sessions.clear()

    @staticmethod
    def _resolve_command_tokens(binary: str, args: Sequence[str]) -> list[str]:
        """Resolve Windows executables/.cmd/.bat via shutil.which safely without shell injection."""
        resolved_bin = shutil.which(binary) or binary
        if sys.platform == "win32" and resolved_bin.lower().endswith((".cmd", ".bat")):
            return ["cmd.exe", "/d", "/s", "/c", "chcp", "65001", ">nul", "&&", resolved_bin, *args]
        return [resolved_bin, *args]

    @staticmethod
    def build_worker_command(
        *,
        provider_id: str,
        cli_config: CliConfig | None,
        worktree_path: Path,
        task_key: str,
        prompt: str,
        allowed_paths: Sequence[str],
        attempt: int,
    ) -> list[str]:
        """Assemble adapter command line for Contour C providers or built-in mock_cli_worker."""
        if provider_id == "mock_cli" or cli_config is None:
            return [
                sys.executable,
                "-m",
                "app.orchestrator.mock_cli_worker",
                "--worktree",
                str(worktree_path),
                "--task-key",
                task_key,
                "--allowed-paths",
                json.dumps(list(allowed_paths), ensure_ascii=False),
                "--attempt",
                str(attempt),
                "--prompt",
                prompt,
            ]

        substitutions = {
            "worktree_path": str(worktree_path),
            "task_key": task_key,
            "prompt": prompt,
            "allowed_paths": ",".join(allowed_paths),
            "attempt": str(attempt),
        }
        rendered_args = [arg.format(**substitutions) for arg in cli_config.args_template]
        return CliRunnerService._resolve_command_tokens(cli_config.binary, rendered_args)

    async def _build_isolated_env(
        self,
        *,
        provider_id: str,
        secret_ref: str | None,
        cli_config: CliConfig | None,
        prompt: str,
    ) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["TERM"] = "xterm-256color"
        env["FORCE_COLOR"] = "1"
        env.setdefault("LC_ALL", "C.UTF-8")
        env["OMNIAI_WORKER_PROMPT"] = prompt
        try:
            parent_depth = int(str(os.environ.get("OMNIAI_RECURSION_DEPTH", "0")).strip())
        except ValueError:
            parent_depth = 0
        env["OMNIAI_RECURSION_DEPTH"] = str(max(1, parent_depth + 1))

        proxy_env = await self._proxy_router.resolve_proxy_env_for_provider(provider_id)
        for k, v in proxy_env.items():
            if v == "":
                env.pop(k, None)
            else:
                env[k] = v

        if cli_config and cli_config.env_api_key_name and secret_ref:
            secret_val = self._vault.get_secret(secret_ref)
            if secret_val:
                self._redactor.register_secret(secret_val, hint=f"cli:{provider_id}")
                env[cli_config.env_api_key_name] = secret_val

        return env

    async def _emit_pty(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        stream: Literal["stdout", "stderr", "system"],
        text: str,
    ) -> None:
        safe_text = self._redactor.redact(text)
        if not safe_text:
            return
        self._append_log(run_id, dag_task_id, stream, safe_text)
        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.PTY_OUTPUT,
                {
                    "run_id": run_id,
                    "dag_task_id": dag_task_id,
                    "chunk_utf8": safe_text,
                    "stream": stream,
                    "redacted": True,
                },
            )

    async def _run_process_streamed(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        cmd_tokens: list[str],
        cwd: Path,
        env: dict[str, str],
        timeout_sec: float,
        quota_patterns: Sequence[str] = (),
        use_conpty_if_available: bool = False,
    ) -> CliExecutionResult:
        if use_conpty_if_available and conpty_available():
            return await self._run_conpty(
                run_id=run_id,
                dag_task_id=dag_task_id,
                cmd_tokens=cmd_tokens,
                cwd=cwd,
                env=env,
                timeout_sec=timeout_sec,
                quota_patterns=quota_patterns,
            )

        job = _Win32JobGuard()
        proc = await asyncio.create_subprocess_exec(
            *cmd_tokens,
            cwd=str(cwd),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        if proc.pid:
            job.attach_pid(proc.pid)

        session = _ActiveSession(
            run_id=run_id,
            dag_task_id=dag_task_id,
            backend="subprocess",
            process=proc,
            job=job,
            loop=asyncio.get_running_loop(),
        )
        async with self._lock:
            self._sessions[(run_id, dag_task_id)] = session

        stdout_acc: list[str] = []
        stderr_acc: list[str] = []
        batch_lock = asyncio.Lock()
        pending: dict[Literal["stdout", "stderr"], list[str]] = {"stdout": [], "stderr": []}
        stop_flusher = asyncio.Event()

        async def _flush_once() -> None:
            async with batch_lock:
                items = [
                    (stream, "".join(buf))
                    for stream, buf in pending.items()
                    if buf
                ]
                for buf in pending.values():
                    buf.clear()
            for stream, txt in items:
                await self._emit_pty(
                    run_id=run_id,
                    dag_task_id=dag_task_id,
                    stream=stream,
                    text=txt,
                )

        async def _batch_flusher() -> None:
            while not stop_flusher.is_set():
                await asyncio.sleep(_BATCH_INTERVAL_SEC)
                await _flush_once()

        async def _pump(
            reader: asyncio.StreamReader | None,
            stream_name: Literal["stdout", "stderr"],
            acc: list[str],
        ) -> None:
            if reader is None:
                return
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                decoded = self._redactor.redact(chunk.decode("utf-8", errors="replace"))
                acc.append(decoded)
                async with batch_lock:
                    pending[stream_name].append(decoded)

        flusher_task = asyncio.create_task(_batch_flusher())
        pumps_task = asyncio.gather(
            _pump(proc.stdout, "stdout", stdout_acc),
            _pump(proc.stderr, "stderr", stderr_acc),
        )
        killed_timeout = False
        try:
            await asyncio.wait_for(asyncio.gather(proc.wait(), pumps_task), timeout=timeout_sec)
        except TimeoutError:
            killed_timeout = True
            session.kill_tree()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(pumps_task, timeout=2.0)
        finally:
            stop_flusher.set()
            await flusher_task
            await _flush_once()
            job.terminate_and_close()
            async with self._lock:
                self._sessions.pop((run_id, dag_task_id), None)

        rc = proc.returncode if proc.returncode is not None else -1
        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.PTY_EXIT,
                {
                    "run_id": run_id,
                    "dag_task_id": dag_task_id,
                    "exit_code": rc,
                    "killed_by_timeout": killed_timeout,
                },
            )

        out_full = "".join(stdout_acc)
        err_full = "".join(stderr_acc)
        combined = f"{out_full}\n{err_full}".lower()
        quota_hit = any(pat.lower() in combined for pat in quota_patterns if pat)
        return CliExecutionResult(
            exit_code=rc,
            stdout_text=out_full,
            stderr_text=err_full,
            killed_by_timeout=killed_timeout,
            aborted=session.aborted,
            quota_exhausted=quota_hit,
        )

    async def _run_conpty(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        cmd_tokens: list[str],
        cwd: Path,
        env: dict[str, str],
        timeout_sec: float,
        quota_patterns: Sequence[str],
    ) -> CliExecutionResult:
        """Optional native ConPTY adapter when pywinpty is installed on Windows."""
        import subprocess

        winpty_mod = importlib.import_module("winpty")
        pty_cls = winpty_mod.PtyProcess

        loop = asyncio.get_running_loop()
        job = _Win32JobGuard()
        cmdline = subprocess.list2cmdline(cmd_tokens)
        pty_proc = pty_cls.spawn(cmdline, cwd=str(cwd), env=env, dimensions=(40, 120))
        if getattr(pty_proc, "pid", None):
            job.attach_pid(int(pty_proc.pid))

        session = _ActiveSession(
            run_id=run_id,
            dag_task_id=dag_task_id,
            backend="conpty",
            process=pty_proc,
            job=job,
            pty_obj=pty_proc,
            loop=loop,
        )
        async with self._lock:
            self._sessions[(run_id, dag_task_id)] = session

        acc: list[str] = []
        stop_flag = threading.Event()

        def _read_blocking() -> int:
            deadline = time.monotonic() + timeout_sec
            while pty_proc.isalive() and not stop_flag.is_set():
                if time.monotonic() > deadline:
                    session.kill_tree()
                    return -1
                try:
                    chunk = pty_proc.read(4096)
                    if chunk:
                        safe = self._redactor.redact(str(chunk))
                        acc.append(safe)
                        asyncio.run_coroutine_threadsafe(
                            self._emit_pty(
                                run_id=run_id,
                                dag_task_id=dag_task_id,
                                stream="stdout",
                                text=safe,
                            ),
                            loop,
                        )
                except EOFError:
                    break
                except Exception:
                    time.sleep(0.05)
            return int(pty_proc.exitstatus or 0)

        killed_timeout = False
        try:
            rc = await asyncio.wait_for(asyncio.to_thread(_read_blocking), timeout=timeout_sec + 2.0)
            if rc == -1 and not session.aborted:
                killed_timeout = True
        except TimeoutError:
            killed_timeout = True
            stop_flag.set()
            session.kill_tree()
            rc = -1
        finally:
            stop_flag.set()
            job.terminate_and_close()
            async with self._lock:
                self._sessions.pop((run_id, dag_task_id), None)

        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.PTY_EXIT,
                {
                    "run_id": run_id,
                    "dag_task_id": dag_task_id,
                    "exit_code": rc,
                    "killed_by_timeout": killed_timeout,
                },
            )
        out_full = "".join(acc)
        quota_hit = any(pat.lower() in out_full.lower() for pat in quota_patterns if pat)
        return CliExecutionResult(
            exit_code=rc,
            stdout_text=out_full,
            stderr_text="",
            killed_by_timeout=killed_timeout,
            aborted=session.aborted,
            quota_exhausted=quota_hit,
        )

    async def run_worker_task(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        task_key: str,
        provider_id: str,
        cli_config: CliConfig | None,
        secret_ref: str | None,
        quota_patterns: Sequence[str],
        worktree_path: Path,
        prompt: str,
        allowed_paths: Sequence[str],
        attempt: int,
        timeout_sec: float = 900.0,
    ) -> CliExecutionResult:
        """Spawn CLI coding worker in isolated worktree & environment with streaming logs."""
        cmd_tokens = self.build_worker_command(
            provider_id=provider_id,
            cli_config=cli_config,
            worktree_path=worktree_path,
            task_key=task_key,
            prompt=prompt,
            allowed_paths=allowed_paths,
            attempt=attempt,
        )
        env = await self._build_isolated_env(
            provider_id=provider_id,
            secret_ref=secret_ref,
            cli_config=cli_config,
            prompt=prompt,
        )
        await self._emit_pty(
            run_id=run_id,
            dag_task_id=dag_task_id,
            stream="system",
            text=f"> [{provider_id}] attempt {attempt} starting in {worktree_path}\n",
        )
        use_conpty = provider_id != "mock_cli" and conpty_available()
        return await self._run_process_streamed(
            run_id=run_id,
            dag_task_id=dag_task_id,
            cmd_tokens=cmd_tokens,
            cwd=worktree_path,
            env=env,
            timeout_sec=timeout_sec,
            quota_patterns=quota_patterns,
            use_conpty_if_available=use_conpty,
        )

    async def run_verification_command(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        command: str,
        cwd: Path,
        timeout_sec: float = 180.0,
    ) -> CliExecutionResult:
        """Evaluate command via GuardrailsEngine and execute safely inside worktree/repo."""
        decision, reason = self._guardrails.evaluate_command(command)
        if decision != GuardrailDecision.AUTO_ALLOW:
            await self._emit_pty(
                run_id=run_id,
                dag_task_id=dag_task_id,
                stream="stderr",
                text=f"[GUARDRAIL:{decision.value}] Verification command blocked: {command} ({reason})\n",
            )
            return CliExecutionResult(
                exit_code=126,
                stdout_text="",
                stderr_text=f"Guardrail {decision.value}: {reason}",
            )

        tokens = self._parse_safe_command(command)
        if not tokens:
            return CliExecutionResult(exit_code=2, stdout_text="", stderr_text="Empty command")

        resolved_tokens = self._resolve_command_tokens(tokens[0], tokens[1:])
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env.setdefault("LC_ALL", "C.UTF-8")

        await self._emit_pty(
            run_id=run_id,
            dag_task_id=dag_task_id,
            stream="system",
            text=f"$ {command}\n",
        )
        return await self._run_process_streamed(
            run_id=run_id,
            dag_task_id=dag_task_id,
            cmd_tokens=resolved_tokens,
            cwd=cwd,
            env=env,
            timeout_sec=timeout_sec,
        )

    @staticmethod
    def _parse_safe_command(command: str) -> list[str]:
        import shlex

        tokens = shlex.split(command, posix=(sys.platform != "win32"))
        cleaned: list[str] = []
        for tok in tokens:
            if len(tok) >= 2 and ((tok[0] == '"' and tok[-1] == '"') or (tok[0] == "'" and tok[-1] == "'")):
                cleaned.append(tok[1:-1])
            else:
                cleaned.append(tok)
        return cleaned
