"""Unit tests for SafePathResolver (Win32), SecretRedactor, SecretVault, and redacted JSONL logs."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from app.core.logging import configure_logging, shutdown_logging
from app.core.security import PathSecurityError, SecretRedactor, SecretVault


class InMemoryKeyring:
    """Isolated keyring double for unit tests (avoids polluting OS Credential Manager)."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self._store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self._store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        if (service_name, username) not in self._store:
            raise KeyError("not found")
        del self._store[(service_name, username)]


@pytest.fixture
def safe_resolver(tmp_path: Path):
    from app.core.security import SafePathResolver

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "notes").mkdir()
    (workspace / "notes" / "readme.md").write_text("ok", encoding="utf-8")
    return SafePathResolver(base_dir=workspace)


def test_safe_path_allows_valid_relative_and_mixed_case(safe_resolver) -> None:
    resolved = safe_resolver.resolve("notes/readme.md", must_exist=True)
    assert resolved.name == "readme.md"
    assert resolved.exists()

    # Case-insensitive comparison on Windows paths
    mixed = str(safe_resolver.base_dir).upper() + "\\NOTES\\new_file.txt"
    resolved_mixed = safe_resolver.resolve(mixed)
    assert resolved_mixed.name == "new_file.txt"


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "bad\x00path.txt",
        "../outside.txt",
        "notes/../../outside.txt",
        r"\\server\share\secret.txt",
        "//server/share/secret.txt",
        r"\\?\C:\Windows\System32",
        r"\\.\PHYSICALDRIVE0",
        "note.md:hidden_stream",
        "notes/file.txt:Zone.Identifier",
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "LPT9",
        "notes/con.txt",
        "notes/nul.md",
        "notes/com3.",
        r"C:\Windows\System32\drivers\etc\hosts",
    ],
)
def test_safe_path_blocks_win32_attacks(safe_resolver, bad_path: str) -> None:
    with pytest.raises(PathSecurityError):
        safe_resolver.resolve(bad_path)


def test_safe_path_blocks_protected_path_even_under_broad_base(tmp_path: Path) -> None:
    from app.core.security import SafePathResolver

    resolver = SafePathResolver(base_dir=tmp_path, protected_paths=[str(tmp_path / "secret_dir")])
    (tmp_path / "secret_dir").mkdir()
    with pytest.raises(PathSecurityError, match="protected"):
        resolver.resolve("secret_dir/key.pem")


def test_safe_path_blocks_symlink_escape(tmp_path: Path) -> None:
    from app.core.security import SafePathResolver

    base = tmp_path / "repo"
    outside = tmp_path / "outside"
    base.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("top-secret", encoding="utf-8")

    link_path = base / "escape_link"
    try:
        link_path.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation requires Developer Mode / elevated privilege on this Windows host.")

    resolver = SafePathResolver(base_dir=base)
    with pytest.raises(PathSecurityError, match="escape"):
        resolver.resolve("escape_link/secret.txt")


def test_safe_path_blocks_simulated_junction_escape(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import security
    from app.core.security import SafePathResolver

    base = tmp_path / "repo"
    outside = tmp_path / "outside"
    base.mkdir()
    outside.mkdir()
    junction = base / "junction_dir"
    junction.mkdir()

    resolver = SafePathResolver(base_dir=base)
    orig_resolve = Path.resolve

    monkeypatch.setattr(security, "_is_reparse_point_or_symlink", lambda p: p == junction)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == junction:
            return outside
        return orig_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", fake_resolve)
    with pytest.raises(PathSecurityError, match="escape"):
        resolver.resolve("junction_dir/secret.txt")


def test_secret_redactor_and_vault_roundtrip() -> None:
    redactor = SecretRedactor()
    vault = SecretVault(redactor=redactor, backend=InMemoryKeyring())

    api_secret = "custom-super-secret-value-987654"
    ref = vault.set_secret("provider:openai", api_secret)
    assert ref == "keyring://OmniAIHub/provider:openai"
    assert vault.has_secret(ref) is True
    assert vault.get_secret(ref) == api_secret

    sample = (
        f"auth={api_secret} "
        "openai=sk-abcdefghijklmnopqrstuvwxyz123456 "
        "google=AIzaSyDummyKeyValue123456789012345678901 "
        "gh=ghp_123456789012345678901234567890123456 "
        "proxy=socks5h://myuser:mypassword@de-res.example.net:1080 "
        "hdr='Bearer abcdefghijklmnop123456' "
        "ws=ws://127.0.0.1:18470/api/v1/ws?token=bootSecretTokenXYZ"
    )
    scrubbed = redactor.redact(sample)

    assert api_secret not in scrubbed
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in scrubbed
    assert "AIzaSyDummyKeyValue123456789012345678901" not in scrubbed
    assert "ghp_123456789012345678901234567890123456" not in scrubbed
    assert "myuser" not in scrubbed
    assert "mypassword" not in scrubbed
    assert "abcdefghijklmnop123456" not in scrubbed
    assert "bootSecretTokenXYZ" not in scrubbed
    assert "[REDACTED:provider:openai]" in scrubbed
    assert "socks5h://[REDACTED:proxy_uri_credentials]@de-res.example.net:1080" in scrubbed
    assert "?token=[REDACTED:query_token]" in scrubbed

    assert vault.delete_secret(ref) is True
    assert vault.has_secret(ref) is False


def test_jsonl_logging_redacts_secrets_and_releases_file_handles(tmp_path: Path) -> None:
    redactor = SecretRedactor()
    redactor.register_secret("my-top-secret-token-42", hint="provider:test")
    logs_dir = tmp_path / "logs"

    logger = configure_logging(logs_dir=logs_dir, redactor=redactor, level=logging.INFO)
    try:
        logger.info(
            "Calling provider with key my-top-secret-token-42",
            extra={"provider_id": "test", "event": "probe", "details": {"token": "my-top-secret-token-42"}},
        )
    finally:
        shutdown_logging()

    files = list(logs_dir.glob("hub-*.jsonl"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8")
    assert "my-top-secret-token-42" not in content
    record = json.loads(content.strip().splitlines()[0])
    assert "[REDACTED:provider:test]" in record["msg"]
    assert record["details"]["token"] == "[REDACTED:provider:test]"


def test_secret_redacting_filter_scrubs_uvicorn_access_args() -> None:
    from app.core.logging import SecretRedactingFilter

    redactor = SecretRedactor()
    redactor.register_secret("super-boot-token-999999", hint="boot_token")
    filt = SecretRedactingFilter(redactor)

    rec = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:50000", "GET", "/api/v1/ws?token=super-boot-token-999999", "1.1", 101),
        exc_info=None,
    )
    assert filt.filter(rec) is True
    rendered = rec.getMessage()
    assert "super-boot-token-999999" not in rendered
    assert "[REDACTED:" in rendered


def test_secret_vault_winerror5_volatile_fallback() -> None:
    class DeniedKeyring:
        def get_password(self, service_name: str, username: str) -> str | None:
            err = PermissionError(5, "Access is denied")
            raise err

        def set_password(self, service_name: str, username: str, password: str) -> None:
            err = PermissionError(5, "Access is denied")
            raise err

        def delete_password(self, service_name: str, username: str) -> None:
            err = PermissionError(5, "Access is denied")
            raise err

    redactor = SecretRedactor()
    vault = SecretVault(redactor=redactor, backend=DeniedKeyring())

    assert vault.get_secret("handoff:client1") is None
    assert vault.has_secret("handoff:client1") is False

    ref = vault.set_secret("handoff:client1", "ephemeral-handoff-secret-1234567890")
    assert ref == "keyring://OmniAIHub/handoff:client1"
    assert vault.has_secret("handoff:client1") is True
    assert vault.get_secret("handoff:client1") == "ephemeral-handoff-secret-1234567890"
    assert "[REDACTED:" in redactor.redact("ephemeral-handoff-secret-1234567890")

    assert vault.delete_secret("handoff:client1") is True
    assert vault.has_secret("handoff:client1") is False
    assert vault.get_secret("handoff:client1") is None
