"""Unit tests for 3-tier GuardrailsEngine (command chains, Windows hazards, and MCP calls)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import load_settings
from app.core.guardrails import GuardrailsEngine
from app.core.models import GuardrailDecision
from app.core.yaml_loader import load_guardrails_config


@pytest.fixture
def guardrails_engine(tmp_path: Path) -> GuardrailsEngine:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    cfg = load_guardrails_config(settings)
    return GuardrailsEngine(cfg)


@pytest.mark.parametrize(
    "cmd",
    [
        "git status",
        "git diff --name-only",
        "pytest backend/tests -q",
        "ruff check backend/",
        "npm run typecheck",
        "git status && pytest backend/tests -q",
    ],
)
def test_guardrails_auto_allow_safe_commands(guardrails_engine: GuardrailsEngine, cmd: str) -> None:
    decision, _reason = guardrails_engine.evaluate_command(cmd)
    assert decision == GuardrailDecision.AUTO_ALLOW


@pytest.mark.parametrize(
    "cmd",
    [
        "pip install fastapi",
        "npm install zustand",
        "git push origin main",
        ".agents/skills/custom/scripts/run.py",
        "python custom_script.py",
        "echo $(whoami)",
    ],
)
def test_guardrails_ask_user_mutating_or_unknown_commands(
    guardrails_engine: GuardrailsEngine,
    cmd: str,
) -> None:
    decision, _reason = guardrails_engine.evaluate_command(cmd)
    assert decision == GuardrailDecision.ASK_USER


@pytest.mark.parametrize(
    "cmd",
    [
        "cmdkey /list",
        "pytest && cmdkey /list",
        r"reg query HKCU\Software",
        "powershell -EncodedCommand SQBFAFgA",
        "Set-ExecutionPolicy Bypass",
        r"type C:\Users\demo\.ssh\id_rsa",
        "Remove-Item -Recurse C:\\",
    ],
)
def test_guardrails_hard_deny_dangerous_and_chained_commands(
    guardrails_engine: GuardrailsEngine,
    cmd: str,
) -> None:
    decision, _reason = guardrails_engine.evaluate_command(cmd)
    assert decision == GuardrailDecision.HARD_DENY


def test_guardrails_mcp_tool_classification(guardrails_engine: GuardrailsEngine) -> None:
    d_read, _ = guardrails_engine.evaluate_mcp_tool_call(
        server_name="omniai-hub-local",
        tool_name="obsidian_search",
        arguments={"query": "architecture"},
        mutating_tools=[],
        tool_is_mutating=False,
    )
    assert d_read == GuardrailDecision.AUTO_ALLOW

    d_mut, _ = guardrails_engine.evaluate_mcp_tool_call(
        server_name="fs",
        tool_name="write_note",
        arguments={"rel_path": "Inbox/draft.md", "content": "hello"},
        mutating_tools=["write_note"],
        tool_is_mutating=True,
    )
    assert d_mut == GuardrailDecision.ASK_USER

    d_deny, _ = guardrails_engine.evaluate_mcp_tool_call(
        server_name="shell",
        tool_name="run_tool",
        arguments={"command": "pytest && cmdkey /list"},
        mutating_tools=[],
        tool_is_mutating=True,
    )
    assert d_deny == GuardrailDecision.HARD_DENY

    d_prot, _ = guardrails_engine.evaluate_mcp_tool_call(
        server_name="fs",
        tool_name="read_file",
        arguments={"path": r"C:\Users\demo\AppData\Local\Google\Chrome\User Data\Default\Login Data"},
        mutating_tools=[],
        tool_is_mutating=False,
    )
    assert d_prot == GuardrailDecision.HARD_DENY
