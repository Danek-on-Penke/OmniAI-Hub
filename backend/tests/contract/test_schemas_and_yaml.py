"""Contract tests for OpenAPI 3.1, JSON Schemas, and YAML configs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

from app.core.config import load_settings
from app.core.models import WsDirection, WsEventEnvelope, WsEventType
from app.core.yaml_loader import (
    ConfigValidationError,
    load_guardrails_config,
    load_providers_config,
    load_routing_matrix_config,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_openapi_spec_is_valid() -> None:
    spec_path = _repo_root() / "schemas" / "openapi.yaml"
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    validate(spec)


def test_example_yaml_configs_validate_against_schemas(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})

    providers_cfg = load_providers_config(settings)
    assert len(providers_cfg.providers) >= 10
    assert any(p.id == "gemini" for p in providers_cfg.providers)

    matrix_cfg = load_routing_matrix_config(settings)
    assert len(matrix_cfg.categories) == 25

    guardrails_cfg = load_guardrails_config(settings)
    assert len(guardrails_cfg.command_policies.HARD_DENY) >= 5
    assert len(guardrails_cfg.protected_paths) >= 5


def test_invalid_providers_yaml_fails_schema_validation(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    bad_yaml = tmp_path / "bad_providers.yaml"
    bad_yaml.write_text(
        "\n".join(
            [
                'schema_version: "1.0"',
                "proxy_profiles: []",
                "providers:",
                '  - id: "bad_provider"',
                '    display_name: "Bad"',
                '    contour: "invalid_contour"',
                "    enabled: true",
                '    proxy_policy: "DIRECT"',
                "    quota:",
                '      quota_mode: "exact_api"',
                "    models:",
                '      - slug: "m1"',
                '        display_name: "M1"',
                '        cost_tier: "cheap_api"',
                '        modalities: ["text"]',
                "        role_tags: []",
                "        supported_categories: [1]",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigValidationError):
        load_providers_config(settings, yaml_path=bad_yaml)


def test_ws_event_envelope_validates_against_ws_schema() -> None:
    schema_path = _repo_root() / "schemas" / "ws-events.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    event = WsEventEnvelope(
        seq=1,
        direction=WsDirection.SERVER_TO_CLIENT,
        event_type=WsEventType.CHAT_DELTA,
        payload={
            "conversation_id": "conv-1",
            "message_id": "msg-1",
            "delta_text": "Привет",
            "is_reasoning": False,
        },
    )
    validator.validate(event.model_dump(mode="json"))
