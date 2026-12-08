"""Interactive WebSocket PowerShell terminal per project (ConPTY / asyncio subprocess fallback)."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import json
import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.deps import get_ws_container
from app.core.models import AuditSeverity
from app.core.security import PathSecurityError, SafePathResolver
from app.orchestrator.cli_runner import _Win32JobGuard, conpty_available

logger = logging.getLogger("omniai.terminal")

router = APIRouter(tags=["Projects"])


def _resolve_interactive_shell() -> tuple[str, list[str]]:
    """Pick a runnable PowerShell binary on Windows (skipping WindowsApps stub aliases if broken)."""
    candidates: list[str] = []
    for name in ("pwsh", "pwsh.exe", "powershell.exe", "powershell"):
        resolved = shutil.which(name)
        if resolved and resolved not in candidates:
            candidates.append(resolved)

    for cand in candidates:
        if "windowsapps" in cand.lower():
            # Verify Microsoft Store AppExecutionAlias actually launches on this host.
            try:
                probe = subprocess.run(
                    [cand, "-NoLogo", "-NoProfile", "-Command", "exit 0"],
                    capture_output=True,
                    timeout=3,
                )
                if probe.returncode == 0:
                    return cand, ["-NoLogo"]
            except OSError:
                continue
            except subprocess.TimeoutExpired:
                continue
        else:
            return cand, ["-NoLogo"]

    comspec = os.environ.get("COMSPEC", "cmd.exe")
    return shutil.which(comspec) or comspec, []


def _build_terminal_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    env.setdefault("LC_ALL", "C.UTF-8")
    # Preserve base depth=1 so explicit IDE commands aren't self-blocked, while still bounded.
    env["OMNIAI_RECURSION_DEPTH"] = "1"
    return env


def _complete_path_token(cwd: Path, line_buf: str) -> tuple[str, list[str]]:
    """Simple Tab completion against files/directories inside project root."""
    if not line_buf:
        return "", []
    parts = line_buf.rsplit(" ", 1)
    token = parts[-1]
    clean = token
    while clean.startswith(("./", ".\\")):
        clean = clean[2:]
    clean = clean.lstrip("/\\")
    if not clean:
        search_dir = cwd
        prefix = ""
    else:
        parent = Path(clean).parent
        prefix = Path(clean).name.lower()
        search_dir = (cwd / parent) if str(parent) not in {".", ""} else cwd
    if not search_dir.is_dir():
        return "", []
    matches: list[str] = []
    with contextlib.suppress(OSError):
        for entry in sorted(search_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if entry.name.startswith(".git"):
                continue
            if not prefix or entry.name.lower().startswith(prefix):
                rel = entry.relative_to(cwd).as_posix()
                if entry.is_dir():
                    rel += "/"
                matches.append(rel)
    if len(matches) == 1:
        suffix = matches[0][len(clean) :] if len(matches[0]) >= len(clean) else ""
        return suffix, matches
    return "", matches[:12]


@router.websocket("/api/v1/projects/{project_id}/terminal/ws")
async def project_terminal_ws(websocket: WebSocket, project_id: str) -> None:
    """Interactive PowerShell terminal bound to active project working directory."""
    container = get_ws_container(websocket)
    project = await container.project_service.get_project(project_id)
    if project is None:
        await websocket.accept()
        await websocket.send_json(
            {"type": "error", "message": f"Проект {project_id!r} не найден."}
        )
        await websocket.close(code=4404)
        return

    try:
        resolver = SafePathResolver(base_dir=Path(project.root_path))
        cwd = resolver.resolve(".", must_exist=True)
    except (PathSecurityError, FileNotFoundError, OSError) as exc:
        await websocket.accept()
        await websocket.send_json(
            {"type": "error", "message": f"Недоступный каталог проекта: {exc}"}
        )
        await websocket.close(code=4403)
        return

    if not cwd.is_dir():
        await websocket.accept()
        await websocket.send_json(
            {"type": "error", "message": f"Путь проекта не является каталогом: {cwd}"}
        )
        await websocket.close(code=4400)
        return

    await websocket.accept()

    cols = 100
    rows = 28
    try:
        cols_q = int(websocket.query_params.get("cols", "100"))
        rows_q = int(websocket.query_params.get("rows", "28"))
        cols = max(20, min(400, cols_q))
        rows = max(5, min(160, rows_q))
    except ValueError:
        pass

    shell_exe, shell_args = await asyncio.to_thread(_resolve_interactive_shell)
    shell_name = Path(shell_exe).name
    env = _build_terminal_env()

    await container.audit.log_event(
        event_type="PROJECT_TERMINAL_OPENED",
        actor="user",
        severity=AuditSeverity.INFO,
        target_type="project",
        target_id=project.id,
        payload={"cwd": str(cwd), "shell": shell_name, "conpty": conpty_available()},
    )

    if conpty_available():
        ok_conpty = await _run_conpty_session(
            websocket=websocket,
            shell_exe=shell_exe,
            shell_args=shell_args,
            cwd=cwd,
            env=env,
            cols=cols,
            rows=rows,
            redactor_fn=container.redactor.redact,
        )
        if ok_conpty:
            return

    await _run_subprocess_interactive_session(
        websocket=websocket,
        shell_exe=shell_exe,
        shell_name=shell_name,
        cwd=cwd,
        env=env,
        cols=cols,
        rows=rows,
        redactor_fn=container.redactor.redact,
    )


async def _run_conpty_session(
    *,
    websocket: WebSocket,
    shell_exe: str,
    shell_args: list[str],
    cwd: Path,
    env: dict[str, str],
    cols: int,
    rows: int,
    redactor_fn: Any,
) -> bool:
    """Spawn interactive PowerShell inside Windows ConPTY via pywinpty. Returns False if ConPTY fails to spawn."""
    try:
        winpty_mod = importlib.import_module("winpty")
        pty_cls = winpty_mod.PtyProcess
        cmdline = subprocess.list2cmdline([shell_exe, *shell_args])
        pty_proc = pty_cls.spawn(cmdline, cwd=str(cwd), env=env, dimensions=(rows, cols))
    except Exception as exc:
        logger.warning("ConPTY spawn failed, falling back to asyncio subprocess: %s", exc)
        return False

    job = _Win32JobGuard()
    if getattr(pty_proc, "pid", None):
        job.attach_pid(int(pty_proc.pid))

    loop = asyncio.get_running_loop()
    stop_flag = threading.Event()
    send_lock = asyncio.Lock()

    async def send_msg(payload: dict[str, Any]) -> None:
        async with send_lock:
            with contextlib.suppress(Exception):
                await websocket.send_json(payload)

    await send_msg(
        {
            "type": "ready",
            "backend": "conpty",
            "shell": Path(shell_exe).name,
            "cwd": str(cwd),
            "cols": cols,
            "rows": rows,
        }
    )

    def _reader() -> int:
        while not stop_flag.is_set():
            try:
                chunk = pty_proc.read(4096)
            except EOFError:
                break
            except Exception:
                break
            if chunk:
                safe = redactor_fn(str(chunk))
                fut = asyncio.run_coroutine_threadsafe(
                    send_msg({"type": "output", "data": safe}),
                    loop,
                )
                with contextlib.suppress(Exception):
                    fut.result(timeout=2.0)
            elif not pty_proc.isalive():
                break
        rc = getattr(pty_proc, "exitstatus", None)
        return int(rc) if rc is not None else 0

    reader_task = asyncio.create_task(asyncio.to_thread(_reader))
    exit_code: int | None = None

    try:
        while True:
            recv_task = asyncio.create_task(websocket.receive_text())
            done, _pending = await asyncio.wait(
                {recv_task, reader_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if reader_task in done:
                if not recv_task.done():
                    recv_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await recv_task
                exit_code = reader_task.result()
                break

            raw = recv_task.result()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                msg = {"type": "input", "data": raw}
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            if mtype == "input":
                data = msg.get("data")
                if isinstance(data, str) and data:
                    with contextlib.suppress(Exception):
                        pty_proc.write(data)
            elif mtype == "resize":
                n_cols = msg.get("cols")
                n_rows = msg.get("rows")
                if isinstance(n_cols, int) and isinstance(n_rows, int):
                    c = max(20, min(400, n_cols))
                    r = max(5, min(160, n_rows))
                    with contextlib.suppress(Exception):
                        pty_proc.setwinsize(r, c)
    except WebSocketDisconnect:
        pass
    finally:
        stop_flag.set()
        job.terminate_and_close()
        with contextlib.suppress(Exception):
            pty_proc.terminate()
        if not reader_task.done():
            reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader_task
        if exit_code is not None:
            await send_msg({"type": "exit", "code": exit_code})
            with contextlib.suppress(Exception):
                await websocket.close(code=1000)
    return True


async def _run_subprocess_interactive_session(
    *,
    websocket: WebSocket,
    shell_exe: str,
    shell_name: str,
    cwd: Path,
    env: dict[str, str],
    cols: int,
    rows: int,
    redactor_fn: Any,
) -> None:
    """Interactive PowerShell fallback using asyncio subprocess + line editor shim for xterm.js."""
    is_powershell = "powershell" in shell_name.lower() or "pwsh" in shell_name.lower()

    async def _spawn() -> tuple[asyncio.subprocess.Process, _Win32JobGuard]:
        args = (
            [shell_exe, "-NoLogo", "-NoExit", "-InputFormat", "Text", "-OutputFormat", "Text", "-Command", "-"]
            if is_powershell
            else [shell_exe]
        )
        proc = await asyncio.create_subprocess_exec(
            *args,
            cwd=str(cwd),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        job = _Win32JobGuard()
        if proc.pid:
            job.attach_pid(proc.pid)
        if proc.stdin and is_powershell:
            init_cmd = (
                "$OutputEncoding = [System.Text.Encoding]::UTF8; "
                "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
            )
            proc.stdin.write(init_cmd.encode("utf-8"))
            await proc.stdin.drain()
        return proc, job

    send_lock = asyncio.Lock()

    async def send_output(text: str) -> None:
        safe = redactor_fn(text)
        if not safe:
            return
        async with send_lock:
            with contextlib.suppress(Exception):
                await websocket.send_json({"type": "output", "data": safe})

    def prompt_str() -> str:
        return f"\r\n\x1b[38;2;217;149;110mPS {cwd}>\x1b[0m "

    try:
        proc, job = await _spawn()
    except Exception as exc:
        await websocket.send_json({"type": "error", "message": f"Ошибка запуска оболочки: {exc}"})
        await websocket.close(code=1011)
        return

    async with send_lock:
        await websocket.send_json(
            {
                "type": "ready",
                "backend": "subprocess",
                "shell": shell_name,
                "cwd": str(cwd),
                "cols": cols,
                "rows": rows,
            }
        )

    await send_output(
        f"\x1b[38;2;226;160;118mOmniAI Hub Terminal\x1b[0m ({shell_name}, UTF-8)"
        f"{prompt_str()}"
    )

    line_buf: list[str] = []
    history: list[str] = []
    hist_idx = 0
    prompt_timer: asyncio.Task[None] | None = None

    def _schedule_prompt_refresh() -> None:
        nonlocal prompt_timer
        if prompt_timer and not prompt_timer.done():
            prompt_timer.cancel()

        async def _emit_later() -> None:
            await asyncio.sleep(0.18)
            if proc.returncode is None and not line_buf:
                await send_output(prompt_str())

        prompt_timer = asyncio.create_task(_emit_later())

    async def _pump_stream(stream: asyncio.StreamReader | None, is_err: bool) -> None:
        if stream is None:
            return
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                break
            text = chunk.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\n", "\r\n")
            if is_err:
                await send_output(f"\x1b[38;2;240;138;114m{text}\x1b[0m")
            else:
                await send_output(text)
            _schedule_prompt_refresh()

    stdout_task = asyncio.create_task(_pump_stream(proc.stdout, False))
    stderr_task = asyncio.create_task(_pump_stream(proc.stderr, True))

    async def _replace_line(new_text: str) -> None:
        erase = "\b \b" * len(line_buf)
        line_buf.clear()
        line_buf.extend(new_text)
        await send_output(f"{erase}{new_text}")

    async def _handle_keystroke_chunk(data: str) -> None:
        nonlocal proc, job, hist_idx, stdout_task, stderr_task
        idx = 0
        while idx < len(data):
            # CSI escape sequence (arrows)
            if data.startswith("\x1b[", idx):
                seq = data[idx : idx + 3]
                if seq == "\x1b[A":  # Up arrow
                    if history and hist_idx > 0:
                        hist_idx -= 1
                        await _replace_line(history[hist_idx])
                    idx += 3
                    continue
                if seq == "\x1b[B":  # Down arrow
                    if history:
                        if hist_idx < len(history) - 1:
                            hist_idx += 1
                            await _replace_line(history[hist_idx])
                        else:
                            hist_idx = len(history)
                            await _replace_line("")
                    idx += 3
                    continue
                idx += 3 if len(seq) == 3 else len(data) - idx
                continue

            ch = data[idx]
            idx += 1

            if ch == "\x03":  # Ctrl+C
                line_buf.clear()
                await send_output("^C")
                # Terminate & respawn interactive shell cleanly if interrupted
                job.terminate_and_close()
                if proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError, OSError):
                        proc.kill()
                for t in (stdout_task, stderr_task):
                    t.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await t
                proc, job = await _spawn()
                stdout_task = asyncio.create_task(_pump_stream(proc.stdout, False))
                stderr_task = asyncio.create_task(_pump_stream(proc.stderr, True))
                await send_output(prompt_str())
                continue

            if ch == "\x0c":  # Ctrl+L
                line_buf.clear()
                await send_output("\x1b[2J\x1b[H" + prompt_str().lstrip("\r\n"))
                continue

            if ch in {"\r", "\n"}:
                if ch == "\r" and idx < len(data) and data[idx] == "\n":
                    idx += 1
                cmd = "".join(line_buf)
                line_buf.clear()
                await send_output("\r\n")
                if cmd.strip():
                    if not history or history[-1] != cmd:
                        history.append(cmd)
                    hist_idx = len(history)
                    if proc.stdin and not proc.stdin.is_closing():
                        proc.stdin.write(f"{cmd}\n".encode("utf-8", errors="replace"))
                        await proc.stdin.drain()
                    _schedule_prompt_refresh()
                else:
                    await send_output(prompt_str())
                continue

            if ch in {"\x7f", "\b"}:  # Backspace
                if line_buf:
                    line_buf.pop()
                    await send_output("\b \b")
                continue

            if ch == "\t":  # Tab completion
                suffix, matches = _complete_path_token(cwd, "".join(line_buf))
                if suffix:
                    line_buf.extend(suffix)
                    await send_output(suffix)
                elif len(matches) > 1:
                    await send_output("\r\n" + "  ".join(matches) + prompt_str() + "".join(line_buf))
                continue

            if ord(ch) >= 32:
                line_buf.append(ch)
                await send_output(ch)

    wait_proc_task = asyncio.create_task(proc.wait())

    try:
        while True:
            recv_task = asyncio.create_task(websocket.receive_text())
            done, _ = await asyncio.wait(
                {recv_task, wait_proc_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if wait_proc_task in done:
                if not recv_task.done():
                    recv_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await recv_task
                with contextlib.suppress(asyncio.TimeoutError, Exception):
                    await asyncio.wait_for(
                        asyncio.gather(stdout_task, stderr_task, return_exceptions=True),
                        timeout=0.4,
                    )
                break

            raw = recv_task.result()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                msg = {"type": "input", "data": raw}
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            if mtype == "input" and isinstance(msg.get("data"), str):
                await _handle_keystroke_chunk(msg["data"])
            elif mtype == "resize":
                # Track dimensions without requiring ConPTY ioctl.
                pass
    except WebSocketDisconnect:
        pass
    finally:
        if prompt_timer and not prompt_timer.done():
            prompt_timer.cancel()
        for t in (stdout_task, stderr_task, wait_proc_task):
            if not t.done():
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t
        job.terminate_and_close()
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
        if proc.returncode is not None:
            async with send_lock:
                with contextlib.suppress(Exception):
                    await websocket.send_json({"type": "exit", "code": proc.returncode})
                    await websocket.close(code=1000)
