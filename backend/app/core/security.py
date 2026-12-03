"""Core security primitives: SecretVault (keyring), SecretRedactor, and Win32 SafePathResolver."""

from __future__ import annotations

import logging
import os
import re
import stat
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import keyring

logger = logging.getLogger("omniai.security")

DEFAULT_KEYRING_SERVICE = "OmniAIHub"

WIN32_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

DEFAULT_PROTECTED_PATHS: tuple[str, ...] = (
    r"%USERPROFILE%\.ssh",
    r"%USERPROFILE%\.aws",
    r"%USERPROFILE%\.gnupg",
    r"%USERPROFILE%\.kube",
    r"%LOCALAPPDATA%\Google\Chrome\User Data",
    r"%LOCALAPPDATA%\Yandex\YandexBrowser\User Data",
    r"%APPDATA%\Microsoft\Credentials",
    r"%LOCALAPPDATA%\Microsoft\Credentials",
    r"C:\Windows",
    r"C:\Program Files",
    r"C:\Program Files (x86)",
    r"C:\ProgramData\Microsoft",
)


class PathSecurityError(ValueError):
    """Raised when a path fails Win32 Path Traversal or protected path checks."""


class KeyringBackendProtocol(Protocol):
    """Minimal keyring protocol for dependency injection in tests."""

    def get_password(self, service_name: str, username: str) -> str | None: ...

    def set_password(self, service_name: str, username: str, password: str) -> None: ...

    def delete_password(self, service_name: str, username: str) -> None: ...


class SecretRedactor:
    """Scrubs live secrets and known secret patterns from logs, errors, and WS streams."""

    _QUERY_TOKEN_PATTERN = re.compile(r"([?&](?:token|access_token|api_key)=)([^&\s\"']+)", re.IGNORECASE)
    _PROXY_URI_CREDS_PATTERN = re.compile(r"((?:socks5h?|https?)://)[^:\s/@]+:[^@\s]+@")

    def __init__(self, extra_patterns: Sequence[tuple[str, str]] | None = None) -> None:
        self._lock = threading.RLock()
        self._live_secrets: dict[str, str] = {}  # secret_value -> hint
        self._patterns: list[tuple[str, re.Pattern[str]]] = [
            ("openai_key", re.compile(r"sk-[A-Za-z0-9_\-]{20,}")),
            ("google_api_key", re.compile(r"AIza[0-9A-Za-z\-_]{35}")),
            ("github_pat", re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}")),
            ("bearer_header", re.compile(r"(?i)Bearer\s+[A-Za-z0-9\-._~+/]+=*")),
        ]
        if extra_patterns:
            self.set_patterns(extra_patterns)

    def set_patterns(self, patterns: Sequence[tuple[str, str]]) -> None:
        """Replace configured regex patterns (e.g. loaded from guardrails.yaml)."""
        compiled: list[tuple[str, re.Pattern[str]]] = []
        for name, raw_regex in patterns:
            if name == "proxy_uri_credentials":
                # Handled explicitly by _PROXY_URI_CREDS_PATTERN to preserve scheme.
                continue
            compiled.append((name, re.compile(raw_regex)))
        with self._lock:
            self._patterns = compiled

    def register_secret(self, secret_value: str, hint: str = "secret") -> None:
        """Register a live secret (length >= 8) for exact literal scrubbing."""
        if not secret_value or len(secret_value) < 8:
            return
        with self._lock:
            self._live_secrets[secret_value] = hint

    def unregister_secret(self, secret_value: str) -> None:
        with self._lock:
            self._live_secrets.pop(secret_value, None)

    def redact(self, text: str) -> str:
        """Return text with all live secrets and token/proxy patterns replaced."""
        if not text:
            return text
        with self._lock:
            live_items = sorted(self._live_secrets.items(), key=lambda item: len(item[0]), reverse=True)
            patterns = list(self._patterns)

        result = text
        for secret_value, hint in live_items:
            if secret_value in result:
                result = result.replace(secret_value, f"[REDACTED:{hint}]")

        result = self._PROXY_URI_CREDS_PATTERN.sub(r"\1[REDACTED:proxy_uri_credentials]@", result)
        result = self._QUERY_TOKEN_PATTERN.sub(r"\1[REDACTED:query_token]", result)

        for name, pattern in patterns:
            result = pattern.sub(f"[REDACTED:{name}]", result)

        return result

    def redact_obj(self, value: Any) -> Any:
        """Recursively redact strings inside dicts, lists, and tuples."""
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, dict):
            return {self.redact(str(k)) if isinstance(k, str) else k: self.redact_obj(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.redact_obj(v) for v in value]
        if isinstance(value, tuple):
            return tuple(self.redact_obj(v) for v in value)
        return value


class SecretVault:
    """Secure secret storage backed by Windows Credential Manager (keyring)."""

    def __init__(
        self,
        redactor: SecretRedactor | None = None,
        backend: KeyringBackendProtocol | None = None,
        default_service: str = DEFAULT_KEYRING_SERVICE,
    ) -> None:
        self._redactor = redactor
        self._backend: KeyringBackendProtocol = backend or keyring
        self._default_service = default_service
        self._presence_cache: dict[tuple[str, str], bool] = {}
        self._ephemeral_store: dict[tuple[str, str], str] = {}
        self._access_denied: bool = False

    @staticmethod
    def _is_access_denied(exc: BaseException) -> bool:
        if isinstance(exc, PermissionError):
            return True
        if getattr(exc, "winerror", None) == 5:
            return True
        return bool(exc.args and exc.args[0] == 5)

    def parse_ref(self, ref_or_account: str) -> tuple[str, str]:
        """Parse 'keyring://<service>/<account>' or return (default_service, account)."""
        raw = ref_or_account.strip()
        if not raw:
            raise ValueError("Secret reference cannot be empty.")
        if raw.startswith("keyring://"):
            remainder = raw.removeprefix("keyring://")
            if "/" not in remainder:
                raise ValueError(f"Invalid keyring URI {raw!r}; expected keyring://<service>/<account>.")
            service, account = remainder.split("/", 1)
            if not service or not account:
                raise ValueError(f"Invalid keyring URI {raw!r}; empty service or account.")
            return service, account
        return self._default_service, raw

    @staticmethod
    def build_ref(account: str, service: str = DEFAULT_KEYRING_SERVICE) -> str:
        return f"keyring://{service}/{account}"

    def set_secret(self, ref_or_account: str, secret_value: str) -> str:
        if not secret_value:
            raise ValueError("Secret value cannot be empty.")
        service, account = self.parse_ref(ref_or_account)
        if self._access_denied:
            self._ephemeral_store[(service, account)] = secret_value
        else:
            try:
                self._backend.set_password(service, account, secret_value)
                self._access_denied = False
                self._ephemeral_store.pop((service, account), None)
            except Exception as exc:
                if self._is_access_denied(exc):
                    self._access_denied = True
                    self._ephemeral_store[(service, account)] = secret_value
                    logger.warning(
                        "Credential Manager access denied (WinError 5); using volatile in-memory secret store for this session.",
                        extra={"event": "keyring_access_denied"},
                    )
                else:
                    raise
        self._presence_cache[(service, account)] = True
        if self._redactor is not None:
            self._redactor.register_secret(secret_value, hint=account)
        return self.build_ref(account, service)

    def get_secret(self, ref_or_account: str) -> str | None:
        service, account = self.parse_ref(ref_or_account)
        if (service, account) in self._ephemeral_store:
            ephemeral_val = self._ephemeral_store[(service, account)]
            self._presence_cache[(service, account)] = True
            if self._redactor is not None:
                self._redactor.register_secret(ephemeral_val, hint=account)
            return ephemeral_val
        if self._access_denied:
            return None
        try:
            secret_value = self._backend.get_password(service, account)
        except Exception as exc:
            if self._is_access_denied(exc):
                self._access_denied = True
                logger.warning(
                    "Credential Manager access denied (WinError 5); falling back to volatile session secret store.",
                    extra={"event": "keyring_access_denied"},
                )
                return self._ephemeral_store.get((service, account))
            raise
        self._presence_cache[(service, account)] = bool(secret_value)
        if secret_value and self._redactor is not None:
            self._redactor.register_secret(secret_value, hint=account)
        return secret_value

    def has_secret(self, ref_or_account: str) -> bool:
        service, account = self.parse_ref(ref_or_account)
        if (service, account) in self._ephemeral_store:
            return True
        if self._access_denied:
            return False
        if (service, account) in self._presence_cache:
            return self._presence_cache[(service, account)]
        value = self.get_secret(ref_or_account)
        return value is not None and value != ""

    def delete_secret(self, ref_or_account: str) -> bool:
        service, account = self.parse_ref(ref_or_account)
        ephemeral_existing = self._ephemeral_store.pop((service, account), None)
        existing = ephemeral_existing or self.get_secret(ref_or_account)
        if existing is None:
            self._presence_cache[(service, account)] = False
            return False
        deleted_backend = False
        if not self._access_denied:
            try:
                self._backend.delete_password(service, account)
                deleted_backend = True
            except keyring.errors.PasswordDeleteError:
                deleted_backend = False
            except Exception as exc:
                if self._is_access_denied(exc):
                    self._access_denied = True
                else:
                    raise
        self._presence_cache[(service, account)] = False
        if self._redactor is not None:
            self._redactor.unregister_secret(existing)
        return bool(ephemeral_existing is not None or deleted_backend)


def _is_reparse_point_or_symlink(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return False
    file_attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    return bool(file_attrs & reparse_flag)


def _norm_case_path(path: Path) -> Path:
    return Path(os.path.normcase(str(path)))


class SafePathResolver:
    """Validates file paths against Win32 Path Traversal, ADS, UNC, reserved names, and junctions."""

    def __init__(
        self,
        base_dir: Path,
        protected_paths: Iterable[str] = DEFAULT_PROTECTED_PATHS,
    ) -> None:
        resolved_base = Path(os.path.expandvars(str(base_dir))).resolve(strict=True)
        self._base_dir = resolved_base
        self._base_norm = _norm_case_path(resolved_base)
        self._protected_norms: list[Path] = []
        for raw_protected in protected_paths:
            expanded = os.path.expandvars(raw_protected)
            if "%" in expanded:
                continue
            resolved_prot = Path(expanded).resolve(strict=False)
            self._protected_norms.append(_norm_case_path(resolved_prot))

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    @staticmethod
    def _validate_raw_syntax(raw_path: str) -> None:
        if not raw_path or not raw_path.strip():
            raise PathSecurityError("Empty path is forbidden.")
        if "\x00" in raw_path:
            raise PathSecurityError("NUL byte in path is forbidden.")

        # Block UNC paths and Win32 device prefixes (\\?\, \\.\, \\server\share).
        if raw_path.startswith(("\\\\", "//")):
            raise PathSecurityError(f"UNC or Win32 device path is forbidden: {raw_path!r}")

        # Block NTFS Alternate Data Streams: ':' is only valid as drive separator at index 1.
        colon_indices = [idx for idx, ch in enumerate(raw_path) if ch == ":"]
        if colon_indices:
            valid_drive = (
                len(colon_indices) == 1
                and colon_indices[0] == 1
                and raw_path[0].isascii()
                and raw_path[0].isalpha()
            )
            if not valid_drive:
                raise PathSecurityError(f"NTFS Alternate Data Stream or invalid ':' is forbidden: {raw_path!r}")

        # Inspect every path component for Win32 reserved device names and trailing dots/spaces.
        body = raw_path[2:] if (len(raw_path) >= 2 and raw_path[1] == ":" and raw_path[0].isalpha()) else raw_path
        segments = re.split(r"[\\/]+", body)
        for seg in segments:
            if not seg or seg in {".", ".."}:
                continue
            cleaned = seg.rstrip(" .")
            stem = cleaned.split(".", 1)[0].upper()
            if stem in WIN32_RESERVED_NAMES:
                raise PathSecurityError(f"Win32 reserved device name is forbidden: {seg!r}")

    def resolve(self, user_path: str | Path, *, must_exist: bool = False) -> Path:
        raw_str = str(user_path)
        self._validate_raw_syntax(raw_str)

        candidate = Path(raw_str)
        if not candidate.is_absolute():
            candidate = self._base_dir / candidate

        # Check intermediate existing segments strictly inside base_dir for symlinks/junctions
        # escaping outside base_dir.
        probe = self._base_dir
        try:
            rel_parts = candidate.relative_to(self._base_dir).parts
        except ValueError:
            rel_parts = ()

        for part in rel_parts:
            if part in {".", ".."}:
                continue
            probe = probe / part
            if (probe.exists() or probe.is_symlink()) and _is_reparse_point_or_symlink(probe):
                target = probe.resolve(strict=False)
                if not _norm_case_path(target).is_relative_to(self._base_norm):
                    raise PathSecurityError(f"Symlink/junction escape outside base_dir: {probe}")

        resolved_target = candidate.resolve(strict=False)
        target_norm = _norm_case_path(resolved_target)

        if not target_norm.is_relative_to(self._base_norm):
            raise PathSecurityError(f"Path traversal outside base_dir ({self._base_dir}): {raw_str!r}")

        for prot_norm in self._protected_norms:
            if target_norm == prot_norm or target_norm.is_relative_to(prot_norm):
                raise PathSecurityError(f"Access to protected system path is forbidden: {resolved_target}")

        if must_exist and not resolved_target.exists():
            raise FileNotFoundError(f"Resolved path does not exist: {resolved_target}")

        return resolved_target


IMMUTABLE_CORE_PREFIXES: tuple[str, ...] = (
    "backend/app/core/security.py",
    "backend/app/core/guardrails.py",
    "backend/app/guardrails/",
    "backend/app/api/middleware.py",
    "backend/app/core/database.py",
    "scripts/dev.ps1",
)

_IMMUTABLE_CORE_TOKEN_RE = re.compile(
    r"(^|/)(?:\.env(?:\.[^/]+)?|[^/]*(?:audit|auth)[^/]*)(?:/|$)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class SelfEditAssessment:
    """Risk evaluation for self-editing OmniAI Hub repository or immutable core paths."""

    is_self_repo: bool
    risk_level: Literal["NORMAL", "HIGH_RISK"]
    immutable_core_hits: list[str] = field(default_factory=list)
    requires_hitl_approval: bool = False
    reason: str = "Normal non-core paths."


class SelfEditGuard:
    """Detects self-repo edits and protects Immutable Guardrail Lock paths with HIGH_RISK gating."""

    def __init__(self, running_repo_root: Path | None = None) -> None:
        self._running_repo_root = (
            Path(running_repo_root).resolve(strict=False)
            if running_repo_root is not None
            else Path(__file__).resolve().parents[3]
        )
        self._running_repo_norm = _norm_case_path(self._running_repo_root)

    @property
    def running_repo_root(self) -> Path:
        return self._running_repo_root

    def is_self_repo(self, target_repo_root: Path) -> bool:
        """Return True when target_repo_root points to the running OmniAI Hub repository."""
        resolved = Path(target_repo_root).resolve(strict=False)
        target_norm = _norm_case_path(resolved)
        if target_norm == self._running_repo_norm:
            return True
        return bool(target_norm.is_relative_to(self._running_repo_norm))

    @staticmethod
    def normalize_rel(raw_path: str) -> str:
        cleaned = raw_path.strip().replace("\\", "/")
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        return re.sub(r"/+", "/", cleaned).strip("/")

    @classmethod
    def is_path_immutable_core(cls, rel_path: str) -> bool:
        """Return True if repo-relative path or glob touches Immutable Guardrail Lock paths."""
        norm = cls.normalize_rel(rel_path)
        if not norm:
            return False
        low = norm.lower()
        for prefix in IMMUTABLE_CORE_PREFIXES:
            p_low = prefix.lower().rstrip("/")
            if low == p_low or low.startswith(f"{p_low}/"):
                return True
            # Match targeted sub-globs like `scripts/**` or `backend/app/core/**`
            # without false-positiving broad workspace globs like `backend/**`.
            if "*" in low or "?" in low:
                glob_base = low.split("*", 1)[0].split("?", 1)[0].rstrip("/")
                if glob_base and (
                    (glob_base.count("/") >= 1 or glob_base == "scripts")
                    and (p_low == glob_base or p_low.startswith(f"{glob_base}/"))
                ):
                    return True
        return bool(_IMMUTABLE_CORE_TOKEN_RE.search(low))

    def assess_paths(
        self,
        paths: Sequence[str],
        *,
        target_repo_root: Path | None = None,
    ) -> SelfEditAssessment:
        """Evaluate paths for self-repo containment and Immutable Guardrail Lock hits."""
        self_repo = self.is_self_repo(target_repo_root) if target_repo_root is not None else False
        hits: list[str] = []
        seen: set[str] = set()
        for raw in paths:
            norm = self.normalize_rel(raw)
            if not norm or norm in seen:
                continue
            if self.is_path_immutable_core(norm):
                seen.add(norm)
                hits.append(norm)

        risk_level: Literal["NORMAL", "HIGH_RISK"] = "HIGH_RISK" if hits else "NORMAL"
        requires_hitl = bool(self_repo or hits)
        if hits:
            reason = (
                f"HIGH_RISK: touched immutable core paths ({', '.join(hits[:5])}); "
                "explicit HITL approval is mandatory."
            )
        elif self_repo:
            reason = (
                "Self-Edit Guard active: target matches running OmniAI Hub repo; "
                "only isolated shadow worktree + green checks + HITL approval permitted."
            )
        else:
            reason = "Normal isolated project execution."

        return SelfEditAssessment(
            is_self_repo=self_repo,
            risk_level=risk_level,
            immutable_core_hits=hits,
            requires_hitl_approval=requires_hitl,
            reason=reason,
        )
