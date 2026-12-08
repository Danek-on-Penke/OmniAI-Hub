"""Hierarchical configuration loader for OmniAI Hub (CLI -> ENV -> config.yaml -> defaults)."""

from __future__ import annotations

import argparse
import os
import secrets
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


def default_repo_root() -> Path:
    """Resolve repository root from backend/app/core/config.py."""
    return Path(__file__).resolve().parents[3]


def default_local_app_data() -> Path:
    """Resolve %LOCALAPPDATA%\\OmniAIHub on Windows 11 with a safe home fallback."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "OmniAIHub"
    return Path.home() / "AppData" / "Local" / "OmniAIHub"


class AppSettings(BaseModel):
    """Resolved runtime configuration for OmniAI Hub backend."""

    host: str = "127.0.0.1"
    allow_tunnel: bool = False
    port: int = Field(default=18470, ge=0, le=65535)
    mode: Literal["dev", "prod"] = "prod"
    data_dir: Path = Field(default_factory=default_local_app_data)
    artifacts_dir: Path | None = None
    worktree_dir: Path | None = None
    obsidian_vault: Path | None = None
    obsidian_embedding_mode: Literal["local_deterministic", "ollama", "fts_only"] = "local_deterministic"
    translator_enabled: bool = False
    translator_engine: Literal["external", "offline_cpu"] = "external"
    translator_external_provider: Literal["google", "yandex"] = "google"
    translator_round_trip: bool = False
    auto_megaprompt_short_complex: bool = False
    dlp_enabled: bool = True
    dlp_allow_paid_zero_retention: bool = False
    config_file: Path | None = None
    repo_root: Path = Field(default_factory=default_repo_root)
    enable_mock: bool | None = None
    pinned_extension_id: str = "omniai-hub-local-extension"
    providers_config_path: Path | None = None
    routing_matrix_config_path: Path | None = None
    guardrails_config_path: Path | None = None
    boot_session_token: str = Field(default_factory=lambda: secrets.token_hex(32))

    @field_validator("host")
    @classmethod
    def normalize_host(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_bind_host(self) -> AppSettings:
        normalized = self.host
        if normalized in {"127.0.0.1", "localhost", "::1"}:
            return self
        if not self.allow_tunnel:
            if normalized in {"0.0.0.0", "::", "[::]"}:
                raise ValueError(
                    "Binding to 0.0.0.0 or :: is forbidden without --allow-tunnel / allow_tunnel=True."
                )
            raise ValueError(
                f"Unsupported bind host {normalized!r}; use 127.0.0.1 or localhost unless tunnel mode is enabled."
            )
        if normalized in {"0.0.0.0", "::", "[::]"}:
            return self
        import ipaddress

        try:
            addr = ipaddress.ip_address(normalized.strip("[]"))
        except ValueError as exc:
            raise ValueError(
                f"Unsupported tunnel bind host {normalized!r}; expected 0.0.0.0, ::, loopback, Tailscale or private LAN IP."
            ) from exc
        if addr.is_loopback or addr.is_private or addr in ipaddress.ip_network("100.64.0.0/10"):
            return self
        raise ValueError(f"Refusing to bind tunnel to non-private public IP {normalized!r}.")

    @field_validator("data_dir", "repo_root", mode="before")
    @classmethod
    def coerce_required_path(cls, value: str | Path) -> Path:
        return Path(os.path.expandvars(str(value))).expanduser().resolve(strict=False)

    @field_validator(
        "artifacts_dir",
        "worktree_dir",
        "obsidian_vault",
        "config_file",
        "providers_config_path",
        "routing_matrix_config_path",
        "guardrails_config_path",
        mode="before",
    )
    @classmethod
    def coerce_optional_path(cls, value: str | Path | None) -> Path | None:
        if value is None or str(value).strip() == "":
            return None
        return Path(os.path.expandvars(str(value))).expanduser().resolve(strict=False)

    @property
    def effective_artifacts_dir(self) -> Path:
        return self.artifacts_dir or (self.data_dir / "artifacts")

    @property
    def effective_worktree_dir(self) -> Path:
        return self.worktree_dir or (self.data_dir / "wt")

    @property
    def effective_db_path(self) -> Path:
        return self.data_dir / "data" / "omniai_hub.db"

    @property
    def effective_logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def effective_run_dir(self) -> Path:
        return self.data_dir / "run"

    @property
    def effective_cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def effective_config_file(self) -> Path:
        return self.config_file or (self.data_dir / "config.yaml")

    def persist_obsidian_config(
        self,
        *,
        vault_path: Path | None,
        embedding_mode: Literal["local_deterministic", "ollama", "fts_only"],
    ) -> Path:
        """Persist Obsidian Vault path and embedding mode to local config.yaml."""
        cfg_path = self.effective_config_file
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        existing = _read_yaml_mapping(cfg_path)
        if vault_path is not None:
            existing["obsidian_vault"] = str(vault_path)
        else:
            existing.pop("obsidian_vault", None)
        existing["obsidian_embedding_mode"] = embedding_mode
        cfg_path.write_text(
            yaml.safe_dump(existing, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        self.obsidian_vault = vault_path
        self.obsidian_embedding_mode = embedding_mode
        self.config_file = cfg_path
        return cfg_path

    def persist_translator_config(
        self,
        *,
        enabled: bool,
        engine: Literal["external", "offline_cpu"],
        external_provider: Literal["google", "yandex"],
        round_trip: bool,
    ) -> Path:
        """Persist non-secret RU<->EN translator settings to local config.yaml."""
        cfg_path = self.effective_config_file
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        existing = _read_yaml_mapping(cfg_path)
        existing["translator_enabled"] = enabled
        existing["translator_engine"] = engine
        existing["translator_external_provider"] = external_provider
        existing["translator_round_trip"] = round_trip
        cfg_path.write_text(
            yaml.safe_dump(existing, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        self.translator_enabled = enabled
        self.translator_engine = engine
        self.translator_external_provider = external_provider
        self.translator_round_trip = round_trip
        self.config_file = cfg_path
        return cfg_path

    def persist_preferences_config(
        self,
        *,
        auto_megaprompt_short_complex: bool,
        dlp_enabled: bool,
        dlp_allow_paid_zero_retention: bool,
    ) -> Path:
        """Persist non-secret UX & DLP safety preferences to local config.yaml."""
        cfg_path = self.effective_config_file
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        existing = _read_yaml_mapping(cfg_path)
        existing["auto_megaprompt_short_complex"] = auto_megaprompt_short_complex
        existing["dlp_enabled"] = dlp_enabled
        existing["dlp_allow_paid_zero_retention"] = dlp_allow_paid_zero_retention
        cfg_path.write_text(
            yaml.safe_dump(existing, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        self.auto_megaprompt_short_complex = auto_megaprompt_short_complex
        self.dlp_enabled = dlp_enabled
        self.dlp_allow_paid_zero_retention = dlp_allow_paid_zero_retention
        self.config_file = cfg_path
        return cfg_path

    @property
    def is_mock_enabled(self) -> bool:
        if self.enable_mock is not None:
            return self.enable_mock
        return self.mode == "dev"

    @property
    def allowed_origins(self) -> set[str]:
        origins = {
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
            f"chrome-extension://{self.pinned_extension_id}",
        }
        if self.mode == "dev":
            origins.update({"http://localhost:5173", "http://127.0.0.1:5173"})
        return origins

    def resolve_config_yaml_path(self, filename: str, explicit_override: Path | None = None) -> Path:
        """Resolve config YAML using data_dir/configs -> repo/configs/<name>.yaml -> .example.yaml."""
        if explicit_override is not None:
            return explicit_override
        user_cfg = self.data_dir / "configs" / filename
        if user_cfg.exists():
            return user_cfg
        repo_cfg = self.repo_root / "configs" / filename
        if repo_cfg.exists():
            return repo_cfg
        stem = filename.removesuffix(".yaml")
        example_cfg = self.repo_root / "configs" / f"{stem}.example.yaml"
        return example_cfg

    def ensure_directories(self) -> None:
        """Create required local runtime directories under data_dir."""
        for directory in (
            self.data_dir,
            self.effective_db_path.parent,
            self.effective_artifacts_dir,
            self.effective_worktree_dir,
            self.effective_logs_dir,
            self.effective_run_dir,
            self.effective_cache_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def build_cli_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser matching 00_SYSTEM_OVERVIEW.md section 5.1."""
    parser = argparse.ArgumentParser(prog="omniai-hub", add_help=True)
    parser.add_argument("--host", type=str, default=None)
    parser.add_argument("--allow-tunnel", dest="allow_tunnel", action="store_true", default=None)
    parser.add_argument("--no-tunnel", dest="allow_tunnel", action="store_false")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--mode", choices=["dev", "prod"], default=None)
    parser.add_argument("--data-dir", type=str, default=None)
    parser.add_argument("--artifacts-dir", type=str, default=None)
    parser.add_argument("--worktree-dir", type=str, default=None)
    parser.add_argument("--obsidian-vault", type=str, default=None)
    parser.add_argument(
        "--obsidian-embedding-mode",
        choices=["local_deterministic", "ollama", "fts_only"],
        default=None,
    )
    parser.add_argument("--config", type=str, default=None)
    parser.add_argument("--enable-mock", dest="enable_mock", action="store_true", default=None)
    parser.add_argument("--disable-mock", dest="enable_mock", action="store_false")
    return parser


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw_text = path.read_text(encoding="utf-8")
    loaded = yaml.safe_load(raw_text)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ValueError(f"Expected mapping in config file {path}, got {type(loaded).__name__}")
    return {str(k): v for k, v in loaded.items()}


def load_settings(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    repo_root: Path | None = None,
) -> AppSettings:
    """Load settings strictly following CLI -> ENV -> config.yaml -> defaults."""
    env = os.environ if environ is None else environ
    parser = build_cli_parser()
    parsed, _unknown = parser.parse_known_args(list(argv) if argv is not None else [])

    # Step 1: resolve data_dir and config_file path first so we know where config.yaml lives.
    raw_data_dir = parsed.data_dir or env.get("OMNIAI_DATA_DIR")
    resolved_data_dir = (
        Path(os.path.expandvars(raw_data_dir)).expanduser().resolve(strict=False)
        if raw_data_dir
        else default_local_app_data()
    )

    raw_cfg_file = parsed.config or env.get("OMNIAI_CONFIG_FILE")
    cfg_path = (
        Path(os.path.expandvars(raw_cfg_file)).expanduser().resolve(strict=False)
        if raw_cfg_file
        else resolved_data_dir / "config.yaml"
    )
    yaml_cfg = _read_yaml_mapping(cfg_path)

    # Allow config.yaml to specify data_dir only if CLI and ENV did not override it.
    if raw_data_dir is None and "data_dir" in yaml_cfg and yaml_cfg["data_dir"]:
        resolved_data_dir = (
            Path(os.path.expandvars(str(yaml_cfg["data_dir"]))).expanduser().resolve(strict=False)
        )

    def pick(cli_val: Any, env_key: str, yaml_key: str, default_val: Any = None) -> Any:
        if cli_val is not None:
            return cli_val
        env_val = env.get(env_key)
        if env_val is not None and env_val.strip() != "":
            return env_val
        if yaml_key in yaml_cfg and yaml_cfg[yaml_key] is not None:
            return yaml_cfg[yaml_key]
        return default_val

    raw_port = pick(parsed.port, "OMNIAI_PORT", "port", 18470)
    raw_enable_mock = parsed.enable_mock
    if raw_enable_mock is None:
        env_mock = env.get("OMNIAI_ENABLE_MOCK")
        if env_mock is not None and env_mock.strip() != "":
            raw_enable_mock = _parse_bool(env_mock)
        elif "enable_mock" in yaml_cfg and yaml_cfg["enable_mock"] is not None:
            raw_enable_mock = bool(yaml_cfg["enable_mock"])

    mode_val = str(pick(parsed.mode, "OMNIAI_MODE", "mode", "prod"))
    emb_mode_raw = str(
        pick(
            parsed.obsidian_embedding_mode,
            "OMNIAI_OBSIDIAN_EMBEDDING_MODE",
            "obsidian_embedding_mode",
            "local_deterministic",
        )
    )
    emb_mode: Literal["local_deterministic", "ollama", "fts_only"]
    if emb_mode_raw == "ollama":
        emb_mode = "ollama"
    elif emb_mode_raw == "fts_only":
        emb_mode = "fts_only"
    else:
        emb_mode = "local_deterministic"
    dev_token = env.get("OMNIAI_DEV_TOKEN")
    token = dev_token.strip() if (mode_val == "dev" and dev_token and dev_token.strip()) else secrets.token_urlsafe(32)

    raw_tr_enabled = env.get("OMNIAI_TRANSLATOR_ENABLED")
    tr_enabled = (
        _parse_bool(raw_tr_enabled)
        if raw_tr_enabled is not None and raw_tr_enabled.strip() != ""
        else bool(yaml_cfg.get("translator_enabled", False))
    )
    raw_tr_engine = str(pick(None, "OMNIAI_TRANSLATOR_ENGINE", "translator_engine", "external"))
    tr_engine: Literal["external", "offline_cpu"] = (
        "offline_cpu" if raw_tr_engine == "offline_cpu" else "external"
    )
    raw_tr_ext = str(
        pick(
            None,
            "OMNIAI_TRANSLATOR_EXTERNAL_PROVIDER",
            "translator_external_provider",
            "google",
        )
    )
    tr_ext: Literal["google", "yandex"] = "yandex" if raw_tr_ext == "yandex" else "google"
    raw_tr_rt = env.get("OMNIAI_TRANSLATOR_ROUND_TRIP")
    tr_rt = (
        _parse_bool(raw_tr_rt)
        if raw_tr_rt is not None and raw_tr_rt.strip() != ""
        else bool(yaml_cfg.get("translator_round_trip", False))
    )

    def pick_bool(cli_val: bool | None, env_key: str, yaml_key: str, default_val: bool) -> bool:
        if cli_val is not None:
            return cli_val
        env_v = env.get(env_key)
        if env_v is not None and env_v.strip() != "":
            return _parse_bool(env_v)
        if yaml_key in yaml_cfg and yaml_cfg[yaml_key] is not None:
            return bool(yaml_cfg[yaml_key])
        return default_val

    allow_tunnel_val = pick_bool(parsed.allow_tunnel, "OMNIAI_ALLOW_TUNNEL", "allow_tunnel", False)
    auto_mega_val = pick_bool(
        None,
        "OMNIAI_AUTO_MEGAPROMPT_SHORT_COMPLEX",
        "auto_megaprompt_short_complex",
        False,
    )
    dlp_enabled_val = pick_bool(None, "OMNIAI_DLP_ENABLED", "dlp_enabled", True)
    dlp_paid_val = pick_bool(
        None,
        "OMNIAI_DLP_ALLOW_PAID_ZERO_RETENTION",
        "dlp_allow_paid_zero_retention",
        False,
    )

    return AppSettings(
        allow_tunnel=allow_tunnel_val,
        host=str(pick(parsed.host, "OMNIAI_HOST", "host", "127.0.0.1")),
        port=int(raw_port),
        mode="dev" if mode_val == "dev" else "prod",
        data_dir=resolved_data_dir,
        artifacts_dir=pick(parsed.artifacts_dir, "OMNIAI_ARTIFACTS_DIR", "artifacts_dir"),
        worktree_dir=pick(parsed.worktree_dir, "OMNIAI_WORKTREE_DIR", "worktree_dir"),
        obsidian_vault=pick(parsed.obsidian_vault, "OMNIAI_OBSIDIAN_VAULT", "obsidian_vault"),
        obsidian_embedding_mode=emb_mode,
        translator_enabled=tr_enabled,
        translator_engine=tr_engine,
        translator_external_provider=tr_ext,
        translator_round_trip=tr_rt,
        auto_megaprompt_short_complex=auto_mega_val,
        dlp_enabled=dlp_enabled_val,
        dlp_allow_paid_zero_retention=dlp_paid_val,
        config_file=cfg_path if cfg_path.exists() else None,
        repo_root=repo_root or default_repo_root(),
        enable_mock=raw_enable_mock,
        pinned_extension_id=str(
            pick(None, "OMNIAI_PINNED_EXTENSION_ID", "pinned_extension_id", "omniai-hub-local-extension")
        ),
        providers_config_path=pick(None, "OMNIAI_PROVIDERS_CONFIG", "providers_config_path"),
        routing_matrix_config_path=pick(None, "OMNIAI_ROUTING_MATRIX_CONFIG", "routing_matrix_config_path"),
        guardrails_config_path=pick(None, "OMNIAI_GUARDRAILS_CONFIG", "guardrails_config_path"),
        boot_session_token=token,
    )
