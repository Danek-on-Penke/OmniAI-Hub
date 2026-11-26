"""Unit tests for Stage 4B CliRunnerService: Contour C adapters, Guardrails, and SecretRedactor."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.core.config import load_settings
from app.core.database import DatabaseManager
from app.core.guardrails import GuardrailsEngine
from app.core.security import SecretRedactor, SecretVault
from app.core.yaml_loader import load_guardrails_config, load_providers_config
from app.network.proxy_router import ProxyRouter
from app.orchestrator.cli_runner import CliRunnerService


class _MemoryKeyring:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.data.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.data[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.data.pop((service_name, username), None)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_contour_c_cli_adapters_command_rendering(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    providers_cfg = load_providers_config(settings)
    cli_providers = {
        p.id: p for p in providers_cfg.providers if p.contour.value == "cli_agent_bridge"
    }
    for expected in ("codex_cli", "kimi_code_cli", "gemini_cli", "freebuff_cli", "aider_cli"):
        assert expected in cli_providers
        cfg = cli_providers[expected].cli_config
        assert cfg is not None
        cmd = CliRunnerService.build_worker_command(
            provider_id=expected,
            cli_config=cfg,
            worktree_path=tmp_path,
            task_key="task_a",
            prompt="Implement module cleanly",
            allowed_paths=["backend/**"],
            attempt=1,
        )
        assert len(cmd) >= 2
        assert any("Implement module cleanly" in tok or str(tmp_path) in tok for tok in cmd)


@pytest.mark.asyncio
async def test_cli_runner_guardrails_and_secret_redaction(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    guardrails_cfg = load_guardrails_config(settings)
    redactor = SecretRedactor()
    secret_val = "sk-live-supersecret-9876543210abcdef"
    redactor.register_secret(secret_val, hint="test_key")

    vault = SecretVault(redactor=redactor, backend=_MemoryKeyring())
    db = DatabaseManager(
        db_path=tmp_path / "hub.db",
        schema_sql_path=_repo_root() / "schemas" / "database.sql",
    )
    await db.initialize(force_disable_vec=True)

    emitted: list[dict[str, object]] = []

    async def capture_ws(direction: object, evt_type: object, payload: dict[str, object]) -> None:
        _ = (direction, evt_type)
        emitted.append(payload)

    runner = CliRunnerService(
        redactor=redactor,
        vault=vault,
        proxy_router=ProxyRouter(db=db, vault=vault, redactor=redactor),
        guardrails=GuardrailsEngine(guardrails_cfg),
        ws_emit=capture_ws,
    )

    # 1. HARD_DENY verification command blocked immediately without execution
    blocked = await runner.run_verification_command(
        run_id="r1",
        dag_task_id="t1",
        command="cmdkey /list",
        cwd=tmp_path,
    )
    assert blocked.exit_code == 126
    assert "HARD_DENY" in blocked.stderr_text

    # 2. ASK_USER command also blocked in unattended verification gate
    ask = await runner.run_verification_command(
        run_id="r1",
        dag_task_id="t1",
        command="pip install evilpkg",
        cwd=tmp_path,
    )
    assert ask.exit_code == 126
    assert "ASK_USER" in ask.stderr_text

    # 3. Secret emitted in stdout is redacted in buffered logs & WS stream
    res = await runner._run_process_streamed(
        run_id="r1",
        dag_task_id="t1",
        cmd_tokens=[
            sys.executable,
            "-c",
            f"print('leaked={secret_val}')",
        ],
        cwd=tmp_path,
        env={"PYTHONUTF8": "1"},
        timeout_sec=10.0,
    )
    assert res.exit_code == 0
    assert secret_val not in res.stdout_text
    assert "[REDACTED:test_key]" in res.stdout_text
    _total, items = runner.get_task_logs(run_id="r1", dag_task_id="t1")
    assert all(secret_val not in item.chunk_utf8 for item in items)
    assert all(secret_val not in str(ev) for ev in emitted)
