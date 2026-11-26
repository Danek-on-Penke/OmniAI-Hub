"""POSIX path normalization, Windows-safe glob matching, and Zero-Collision boundary checks."""

from __future__ import annotations

import re
from collections.abc import Sequence
from functools import lru_cache

from app.core.security import WIN32_RESERVED_NAMES as _WIN32_RESERVED_NAMES

DEFAULT_FORBIDDEN_SHARED_PATHS: tuple[str, ...] = (
    "AGENTS.md",
    "schemas/**",
    "pyproject.toml",
    "package.json",
    "package-lock.json",
    "Cargo.toml",
    "Cargo.lock",
    "configs/**",
)


class PathBoundarySyntaxError(ValueError):
    """Raised when an allowed/forbidden repo path pattern is unsafe or malformed."""


def normalize_repo_pattern(raw_pattern: str, *, allow_glob: bool = True) -> str:
    """Normalize a repository-relative POSIX path or glob pattern and reject traversal."""
    cleaned = raw_pattern.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = re.sub(r"/+", "/", cleaned)
    if not cleaned:
        raise PathBoundarySyntaxError("Empty repository path pattern is forbidden.")
    if "\x00" in cleaned:
        raise PathBoundarySyntaxError("Null byte in repository path is forbidden.")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise PathBoundarySyntaxError(f"Absolute path is forbidden in orchestrator patterns: {raw_pattern!r}")
    if ":" in cleaned:
        raise PathBoundarySyntaxError(f"NTFS alternate data stream syntax ':' is forbidden: {raw_pattern!r}")

    trailing_slash = cleaned.endswith("/")
    segments = [seg for seg in cleaned.split("/") if seg]
    if not segments:
        raise PathBoundarySyntaxError(f"Root-only pattern is forbidden: {raw_pattern!r}")

    for seg in segments:
        if seg in {".", ".."}:
            raise PathBoundarySyntaxError(f"Relative dot traversal {seg!r} is forbidden in {raw_pattern!r}")
        if not allow_glob and any(ch in seg for ch in "*?["):
            raise PathBoundarySyntaxError(f"Glob metacharacters not allowed here: {raw_pattern!r}")
        stem = seg.split(".", 1)[0].upper()
        if stem in _WIN32_RESERVED_NAMES:
            raise PathBoundarySyntaxError(f"Win32 reserved filename {seg!r} is forbidden in {raw_pattern!r}")

    normalized = "/".join(segments)
    if trailing_slash:
        normalized = f"{normalized}/**"
    return normalized


def normalize_repo_rel_path(raw_path: str) -> str:
    """Normalize an actual repository-relative file path cleanly for Windows/Linux."""
    return normalize_repo_pattern(raw_path, allow_glob=False)


def _segment_glob_to_regex(segment_glob: str) -> str:
    """Compile one path segment glob (* and ?) into a case-insensitive regex string."""
    parts: list[str] = ["^"]
    i = 0
    n = len(segment_glob)
    while i < n:
        ch = segment_glob[i]
        if ch == "*":
            parts.append(r"[^/]*")
        elif ch == "?":
            parts.append(r"[^/]")
        else:
            parts.append(re.escape(ch))
        i += 1
    parts.append("$")
    return "".join(parts)


@lru_cache(maxsize=1024)
def _compile_glob_pattern(normalized_pattern: str) -> re.Pattern[str]:
    """Translate normalized POSIX glob (with ** support) to case-insensitive full regex."""
    segs = normalized_pattern.split("/")
    # If pattern is a plain literal path without wildcards, match both exact file and subtree directory.
    has_wildcards = any(ch in normalized_pattern for ch in "*?")
    if not has_wildcards:
        escaped = re.escape(normalized_pattern)
        return re.compile(rf"^{escaped}(?:/.*)?$", re.IGNORECASE)

    regex_parts: list[str] = ["^"]
    for idx, seg in enumerate(segs):
        is_last = idx == len(segs) - 1
        if seg == "**":
            if len(segs) == 1:
                regex_parts.append(".*")
            elif is_last:
                regex_parts.append(r"(?:/.*)?")
            else:
                regex_parts.append(r"(?:.*/)?" if idx == 0 else r"(?:/.*)?/")
        else:
            seg_re = _segment_glob_to_regex(seg)[1:-1]
            if idx == 0 or segs[idx - 1] == "**":
                regex_parts.append(seg_re)
            else:
                regex_parts.append(f"/{seg_re}")
    regex_parts.append("$")
    return re.compile("".join(regex_parts), re.IGNORECASE)


def path_matches_pattern(rel_path: str, pattern: str) -> bool:
    """Return True if repo-relative file `rel_path` matches `pattern` (case-insensitive for Win32)."""
    norm_rel = normalize_repo_rel_path(rel_path)
    norm_pat = normalize_repo_pattern(pattern, allow_glob=True)
    return bool(_compile_glob_pattern(norm_pat).match(norm_rel))


def is_path_within_boundaries(
    rel_path: str,
    *,
    allowed_paths: Sequence[str],
    forbidden_paths: Sequence[str],
    shared_forbidden_paths: Sequence[str] = DEFAULT_FORBIDDEN_SHARED_PATHS,
) -> tuple[bool, str | None]:
    """Evaluate a changed file against forbidden, shared, and allowed path rules."""
    norm_rel = normalize_repo_rel_path(rel_path)

    for pat in shared_forbidden_paths:
        if path_matches_pattern(norm_rel, pat):
            return False, f"Modified protected shared path matching {pat!r}"

    for pat in forbidden_paths:
        if path_matches_pattern(norm_rel, pat):
            return False, f"Modified explicitly forbidden path matching {pat!r}"

    if not any(path_matches_pattern(norm_rel, pat) for pat in allowed_paths):
        return False, f"Modified path {norm_rel!r} outside task allowed_paths"

    return True, None


def _expand_segments_for_overlap(pattern: str) -> list[str]:
    norm = normalize_repo_pattern(pattern, allow_glob=True)
    segs = norm.split("/")
    has_wildcards = any(ch in norm for ch in "*?")
    # If a literal name has no extension (likely a directory prefix like 'backend/app'), allow subtree '**' overlap.
    if not has_wildcards and "." not in segs[-1]:
        return [*segs, "**"]
    return segs


def _segments_may_overlap(seg_a: str, seg_b: str) -> bool:
    """Conservatively decide whether two single path segments (no '/') can match a common name."""
    a = seg_a.lower()
    b = seg_b.lower()
    if a == b:
        return True
    if "*" not in a and "?" not in a and "*" not in b and "?" not in b:
        return False
    if "*" not in a and "?" not in a:
        return bool(re.match(_segment_glob_to_regex(b), a, re.IGNORECASE))
    if "*" not in b and "?" not in b:
        return bool(re.match(_segment_glob_to_regex(a), b, re.IGNORECASE))

    # Both contain wildcards: check conflicting literal prefix/suffix before first/after last '*'
    if "*" in a and "*" in b:
        a_pre, _, _a_suf = a.partition("*")
        b_pre, _, _b_suf = b.partition("*")
        min_pre = min(len(a_pre), len(b_pre))
        if min_pre > 0 and "?" not in a_pre[:min_pre] and "?" not in b_pre[:min_pre] and a_pre[:min_pre] != b_pre[:min_pre]:
            return False
        a_last = a.rsplit("*", 1)[-1]
        b_last = b.rsplit("*", 1)[-1]
        min_suf = min(len(a_last), len(b_last))
        if min_suf > 0 and "?" not in a_last[-min_suf:] and "?" not in b_last[-min_suf:] and a_last[-min_suf:] != b_last[-min_suf:]:
            return False
    return True


def patterns_overlap(pattern_a: str, pattern_b: str) -> bool:
    """Return True if two repository path/glob patterns may match at least one common path."""
    segs_a = _expand_segments_for_overlap(pattern_a)
    segs_b = _expand_segments_for_overlap(pattern_b)
    n, m = len(segs_a), len(segs_b)

    memo: dict[tuple[int, int], bool] = {}

    def _dp(i: int, j: int) -> bool:
        key = (i, j)
        if key in memo:
            return memo[key]
        if i == n and j == m:
            res = True
        elif i == n:
            res = segs_b[j] == "**" and _dp(i, j + 1)
        elif j == m:
            res = segs_a[i] == "**" and _dp(i + 1, j)
        elif segs_a[i] == "**" and segs_b[j] == "**":
            res = _dp(i + 1, j) or _dp(i, j + 1) or _dp(i + 1, j + 1)
        elif segs_a[i] == "**" or segs_b[j] == "**":
            res = _dp(i + 1, j) or _dp(i, j + 1)
        elif _segments_may_overlap(segs_a[i], segs_b[j]):
            res = _dp(i + 1, j + 1)
        else:
            res = False
        memo[key] = res
        return res

    return _dp(0, 0)


def expected_task_report_path(task_key: str) -> str:
    """Return canonical report file path allowed specifically for that worker task."""
    return f".hub/reports/task-{task_key}.md"
