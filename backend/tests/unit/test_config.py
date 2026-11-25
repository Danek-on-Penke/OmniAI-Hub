"""Unit tests for hierarchical configuration loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import load_settings


def test_config_priority_cli_env_yaml_defaults(tmp_path: Path) -> None:
    data_dir = tmp_path / "hub_data"
    data_dir.mkdir(parents=True)
    cfg_file = data_dir / "config.yaml"
    cfg_file.write_text(
        "\n".join(
            [
                'host: "127.0.0.1"',
                "port: 19001",
                'mode: "dev"',
                f'artifacts_dir: "{(tmp_path / "yaml_artifacts").as_posix()}"',
                "enable_mock: false",
            ]
        ),
        encoding="utf-8",
    )

    # 1. YAML overrides defaults
    s_yaml = load_settings(argv=["--data-dir", str(data_dir)], environ={})
    assert s_yaml.port == 19001
    assert s_yaml.mode == "dev"
    assert s_yaml.effective_artifacts_dir == (tmp_path / "yaml_artifacts").resolve()
    assert s_yaml.is_mock_enabled is False

    # 2. ENV overrides YAML
    s_env = load_settings(
        argv=[],
        environ={
            "OMNIAI_DATA_DIR": str(data_dir),
            "OMNIAI_PORT": "19002",
            "OMNIAI_MODE": "prod",
            "OMNIAI_ENABLE_MOCK": "true",
        },
    )
    assert s_env.port == 19002
    assert s_env.mode == "prod"
    assert s_env.is_mock_enabled is True

    # 3. CLI overrides ENV and YAML
    cli_wt = tmp_path / "cli_wt"
    s_cli = load_settings(
        argv=["--port", "19003", "--mode", "dev", "--worktree-dir", str(cli_wt), "--disable-mock"],
        environ={
            "OMNIAI_DATA_DIR": str(data_dir),
            "OMNIAI_PORT": "19002",
            "OMNIAI_MODE": "prod",
            "OMNIAI_ENABLE_MOCK": "true",
        },
    )
    assert s_cli.port == 19003
    assert s_cli.mode == "dev"
    assert s_cli.effective_worktree_dir == cli_wt.resolve()
    assert s_cli.is_mock_enabled is False


def test_config_rejects_unsafe_bind_host(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"0\.0\.0\.0"):
        load_settings(argv=["--data-dir", str(tmp_path), "--host", "0.0.0.0"], environ={})


def test_allowed_origins_dev_vs_prod(tmp_path: Path) -> None:
    prod_settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "prod"], environ={})
    assert "tauri://localhost" in prod_settings.allowed_origins
    assert "https://tauri.localhost" in prod_settings.allowed_origins
    assert "http://localhost:5173" not in prod_settings.allowed_origins

    dev_settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    assert "http://localhost:5173" in dev_settings.allowed_origins
    assert "http://127.0.0.1:5173" in dev_settings.allowed_origins


def test_ensure_directories_and_example_config_fallback(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path / "data_root")], environ={})
    settings.ensure_directories()

    assert settings.effective_db_path.parent.is_dir()
    assert settings.effective_artifacts_dir.is_dir()
    assert settings.effective_worktree_dir.is_dir()
    assert settings.effective_logs_dir.is_dir()
    assert settings.effective_run_dir.is_dir()

    resolved_providers = settings.resolve_config_yaml_path("providers.yaml")
    assert resolved_providers.name == "providers.example.yaml"
    assert resolved_providers.exists()
