"""Built-in offline Contour C mock CLI worker executed inside an isolated git worktree."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from app.core.security import SafePathResolver
from app.orchestrator.path_guards import expected_task_report_path, normalize_repo_pattern


def _target_file_for_pattern(allowed_paths: list[str], task_key: str) -> str:
    safe_key = re.sub(r"[^a-z0-9_]", "_", task_key.lower()) or "worker"
    for raw in allowed_paths:
        norm = normalize_repo_pattern(raw, allow_glob=True)
        if "*" not in norm and "?" not in norm:
            # Literal file vs folder
            last = norm.rsplit("/", 1)[-1]
            if "." in last:
                return norm
            return f"{norm}/hub_worker_{safe_key}.py"
        prefix = norm.split("*", 1)[0].rstrip("/")
        if norm.endswith(".ts") or norm.endswith(".tsx") or "frontend" in prefix.lower():
            base_dir = prefix or "frontend/src"
            return f"{base_dir}/hub_worker_{safe_key}.ts"
        if "test" in prefix.lower():
            base_dir = prefix or "tests"
            return f"{base_dir}/test_hub_worker_{safe_key}.py"
        base_dir = prefix or "work"
        return f"{base_dir}/hub_worker_{safe_key}.py"
    return f"work/hub_worker_{safe_key}.py"


def _detect_scenario(prompt: str, attempt: int) -> tuple[str, float]:
    low = prompt.lower()
    sleep_match = re.search(r"\[mock_cli:sleep:(\d+(?:\.\d+)?)\]", low)
    sleep_sec = float(sleep_match.group(1)) if sleep_match else 0.0

    if "[mock_cli:boundary_violation_always]" in low or "[mock_cli:boundary_violation]" in low:
        return "boundary_violation", sleep_sec
    if "[mock_cli:boundary_violation_once]" in low:
        return ("boundary_violation" if attempt <= 1 else "success"), sleep_sec
    if "[mock_cli:tester_bug_always]" in low:
        return "tester_bug", sleep_sec
    if "[mock_cli:tester_bug_once]" in low:
        return ("tester_bug" if attempt <= 1 else "success"), sleep_sec
    if "[mock_cli:fail_always]" in low:
        return "fail", sleep_sec
    if "[mock_cli:fail_once]" in low:
        return ("fail" if attempt <= 1 else "success"), sleep_sec
    if "[mock_cli:interactive]" in low:
        return "interactive", sleep_sec
    return os.environ.get("OMNIAI_MOCK_CLI_SCENARIO", "success"), sleep_sec


def _write_worker_report(
    resolver: SafePathResolver,
    *,
    task_key: str,
    summary_text: str,
    changed_files: list[str],
    checks_text: str,
) -> Path:
    report_rel = expected_task_report_path(task_key)
    report_path = resolver.resolve(report_rel, must_exist=False)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    files_md = "\n".join(f"- `{p}`" for p in changed_files) or "- *(none)*"
    content = (
        f"# Worker Report: {task_key}\n\n"
        f"## Summary\n{summary_text}\n\n"
        f"## Changed Files\n{files_md}\n\n"
        f"## Checks Executed & Results\n{checks_text}\n\n"
        f"## Contract/Schema Impact\nNone.\n\n"
        f"## Known Limitations / Blockers\nNone (offline mock_cli_worker run).\n"
    )
    report_path.write_text(content, encoding="utf-8")
    return report_path


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="OmniAI Hub Offline Mock CLI Worker")
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--task-key", required=True)
    parser.add_argument("--allowed-paths", default='["src/**"]')
    parser.add_argument("--attempt", type=int, default=1)
    parser.add_argument("--prompt", default="")
    args, _unknown = parser.parse_known_args(argv)

    worktree_root = Path(args.worktree).resolve(strict=True)
    resolver = SafePathResolver(base_dir=worktree_root)
    allowed = [str(p) for p in json.loads(args.allowed_paths)]
    prompt = args.prompt or os.environ.get("OMNIAI_WORKER_PROMPT", "Implement isolated change")
    scenario, sleep_sec = _detect_scenario(prompt, args.attempt)

    print(
        f"[mock_cli_worker] Старт задачи task_key={args.task_key} attempt={args.attempt} "
        f"scenario={scenario} worktree={worktree_root}",
        flush=True,
    )

    if sleep_sec > 0:
        steps = max(1, int(sleep_sec / 0.2))
        for step in range(steps):
            print(f"[mock_cli_worker] Выполнение шага {step + 1}/{steps}...", flush=True)
            time.sleep(min(0.2, sleep_sec))

    interactive_note = ""
    if scenario == "interactive":
        print("[mock_cli_worker] Введите подтверждение или комментарий (stdin):", flush=True)
        line = sys.stdin.readline().strip()
        interactive_note = f"stdin_input={line}"
        print(f"[mock_cli_worker] Получен ввод пользователя: {line}", flush=True)

    if scenario == "fail":
        print(
            f"[mock_cli_worker] Synthetic verification failure on attempt {args.attempt}",
            file=sys.stderr,
            flush=True,
        )
        return 2

    target_rel = _target_file_for_pattern(allowed, args.task_key)
    target_abs = resolver.resolve(target_rel, must_exist=False)
    target_abs.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{args.task_key}:{prompt}".encode()).hexdigest()[:10]

    changed_list = [target_rel]
    if target_rel.endswith((".ts", ".tsx")):
        body = (
            f"// Generated offline by mock_cli_worker for task '{args.task_key}' (attempt {args.attempt})\n"
            f"// Заметка UTF-8: {interactive_note or 'изолированный фронтенд модуль'}\n"
            f"export const HUB_TASK_{args.task_key.upper().replace('-', '_')}_ID = '{digest}';\n"
        )
    elif target_rel.endswith(".py"):
        if scenario == "tester_bug":
            extra = "\n# REVIEWER_FAIL: simulated edge-case defect found by Tester on cycle 1\nDEFECT_FLAG = True\n"
        else:
            extra = f"\nINTERACTIVE_NOTE = {interactive_note!r}\nDEFECT_FLAG = False\n" if interactive_note else "\nDEFECT_FLAG = False\n"
        body = (
            f'"""Offline worker output for task {args.task_key!r} (attempt {args.attempt})."""\n\n'
            f"# Кириллица UTF-8: изолированное изменение в worktree\n"
            f"TASK_KEY = {args.task_key!r}\n"
            f"CHANGE_DIGEST = {digest!r}\n"
            f"ATTEMPT = {args.attempt}\n"
            f"{extra}"
        )
    else:
        bug_line = "\n// REVIEWER_FAIL: simulated edge-case defect\n" if scenario == "tester_bug" else ""
        body = (
            f"# Task {args.task_key} (attempt {args.attempt})\n"
            f"digest={digest}\n"
            f"{interactive_note}{bug_line}\n"
        )
    target_abs.write_text(body, encoding="utf-8")

    if scenario == "boundary_violation":
        # Deliberately touch a protected shared file to exercise Verification Gate PATH_BOUNDARY_VIOLATION
        agents_file = resolver.resolve("AGENTS.md", must_exist=False)
        prior = agents_file.read_text(encoding="utf-8", errors="replace") if agents_file.exists() else ""
        agents_file.write_text(prior + f"\n<!-- illegal worker edit {args.task_key} -->\n", encoding="utf-8")
        changed_list.append("AGENTS.md")
        print("[mock_cli_worker] ВНИМАНИЕ: симулировано нарушение границ (AGENTS.md)", flush=True)

    _write_worker_report(
        resolver,
        task_key=args.task_key,
        summary_text=f"Completed task `{args.task_key}` on attempt {args.attempt} ({digest}).",
        changed_files=changed_list,
        checks_text="Mock offline worker self-check passed cleanly.",
    )
    print(f"[mock_cli_worker] Готово: обновлены {', '.join(changed_list)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
