"""3-tier Guardrails evaluator (AUTO_ALLOW / ASK_USER / HARD_DENY) for commands and MCP tools."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from typing import Any

from app.core.models import GuardrailDecision, GuardrailsConfig

_CHAIN_SPLIT_RE = re.compile(r"\s*(?:&&|\|\||[;\n|])\s*")
_MUTATING_TOOL_PREFIXES = (
    "write_",
    "edit_",
    "delete_",
    "remove_",
    "unlink_",
    "create_",
    "update_",
    "upsert_",
    "insert_",
    "drop_",
    "alter_",
    "exec",
    "run_",
    "shell",
    "bash",
    "cmd_",
    "powershell",
    "send_",
    "post_",
    "put_",
    "patch_",
    "push_",
    "commit_",
    "merge_",
)


class GuardrailsEngine:
    """Evaluates shell commands and MCP tool invocations against guardrails.yaml policies."""

    def __init__(self, config: GuardrailsConfig) -> None:
        self._config = config
        self._hard_deny = [re.compile(pat) for pat in config.command_policies.HARD_DENY]
        self._ask_user = [re.compile(pat) for pat in config.command_policies.ASK_USER]
        self._auto_allow = [re.compile(pat) for pat in config.command_policies.AUTO_ALLOW]
        self._protected_tokens = self._build_protected_tokens(config.protected_paths)

    @staticmethod
    def _build_protected_tokens(protected_paths: Sequence[str]) -> list[str]:
        tokens: list[str] = []
        for raw in protected_paths:
            expanded = os.path.expandvars(raw).strip()
            if "%" not in expanded and expanded:
                tokens.append(expanded.lower().replace("/", "\\"))
            # Also keep raw leaf indicators like .ssh, .aws, Chrome\User Data
            cleaned = raw.replace("%USERPROFILE%\\", "").replace("%LOCALAPPDATA%\\", "").replace("%APPDATA%\\", "")
            if cleaned:
                tokens.append(cleaned.lower().replace("/", "\\"))
        return list(dict.fromkeys(tokens))

    @staticmethod
    def _split_command_segments(command: str) -> list[str]:
        """Split chained shell commands safely while respecting simple quoted substrings."""
        segments: list[str] = []
        buf: list[str] = []
        in_single = False
        in_double = False
        i = 0
        n = len(command)
        while i < n:
            ch = command[i]
            if ch == "'" and not in_double:
                in_single = not in_single
                buf.append(ch)
            elif ch == '"' and not in_single:
                in_double = not in_double
                buf.append(ch)
            elif not in_single and not in_double:
                if command.startswith(("&&", "||"), i):
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf.clear()
                    i += 2
                    continue
                if ch in {";", "|", "\n"}:
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf.clear()
                    i += 1
                    continue
                buf.append(ch)
            else:
                buf.append(ch)
            i += 1
        tail = "".join(buf).strip()
        if tail:
            segments.append(tail)
        return segments

    def evaluate_command(self, command: str) -> tuple[GuardrailDecision, str]:
        """Classify a shell command into AUTO_ALLOW, ASK_USER, or HARD_DENY."""
        stripped = command.strip()
        if not stripped:
            return GuardrailDecision.HARD_DENY, "Empty command is forbidden."

        # Check full command string first for obfuscated payloads (-EncodedCommand, backticks, subshells)
        for pat in self._hard_deny:
            if pat.search(stripped):
                return GuardrailDecision.HARD_DENY, f"Blocked by HARD_DENY rule: {pat.pattern}"

        if "`" in stripped or "$(" in stripped:
            return GuardrailDecision.ASK_USER, "Command contains shell substitution and requires approval."

        segments = self._split_command_segments(stripped)
        if not segments:
            return GuardrailDecision.HARD_DENY, "No executable command segments."

        needs_user = False
        ask_reason = "Unrecognized command requires user confirmation."
        for seg in segments:
            for pat in self._hard_deny:
                if pat.search(seg):
                    return GuardrailDecision.HARD_DENY, f"Segment blocked by HARD_DENY rule: {pat.pattern}"
            if any(pat.search(seg) for pat in self._ask_user):
                needs_user = True
                ask_reason = f"Command segment matched ASK_USER policy: {seg[:80]}"
                continue
            if not any(pat.search(seg) for pat in self._auto_allow):
                needs_user = True

        if needs_user:
            return GuardrailDecision.ASK_USER, ask_reason
        return GuardrailDecision.AUTO_ALLOW, "All command segments matched AUTO_ALLOW."

    @staticmethod
    def is_tool_name_mutating(tool_name: str) -> bool:
        low = tool_name.strip().lower()
        return any(low.startswith(prefix) for prefix in _MUTATING_TOOL_PREFIXES)

    def _scan_arguments_for_hazards(self, arguments: dict[str, Any]) -> tuple[GuardrailDecision, str] | None:
        serialized = json.dumps(arguments, ensure_ascii=False)
        for pat in self._hard_deny:
            if pat.search(serialized):
                return (
                    GuardrailDecision.HARD_DENY,
                    f"Tool arguments matched HARD_DENY pattern: {pat.pattern}",
                )

        norm_arg = serialized.lower().replace("/", "\\")
        for prot in self._protected_tokens:
            if len(prot) >= 4 and prot in norm_arg:
                return (
                    GuardrailDecision.HARD_DENY,
                    f"Tool arguments reference protected path {prot!r}",
                )

        # If a command/cmd/script argument is explicitly provided, run command guardrails too
        for key in ("command", "cmd", "script", "shell_command"):
            val = arguments.get(key)
            if isinstance(val, str) and val.strip():
                decision, reason = self.evaluate_command(val)
                if decision == GuardrailDecision.HARD_DENY:
                    return decision, reason
        return None

    def evaluate_mcp_tool_call(
        self,
        *,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any],
        mutating_tools: Sequence[str],
        tool_is_mutating: bool = False,
    ) -> tuple[GuardrailDecision, str]:
        """Classify an MCP tool call into AUTO_ALLOW, ASK_USER, or HARD_DENY."""
        del server_name
        hazard = self._scan_arguments_for_hazards(arguments)
        if hazard is not None:
            return hazard

        configured_mutating = {m.strip().lower() for m in mutating_tools if m.strip()}
        if (
            tool_name.strip().lower() in configured_mutating
            or tool_is_mutating
            or self.is_tool_name_mutating(tool_name)
        ):
            return (
                GuardrailDecision.ASK_USER,
                f"Mutating MCP tool {tool_name!r} requires HITL approval.",
            )

        return (
            GuardrailDecision.AUTO_ALLOW,
            f"Read-only MCP tool {tool_name!r} allowed by Guardrails.",
        )
