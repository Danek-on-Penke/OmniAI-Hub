"""YAML config loader and JSON Schema Draft 2020-12 validator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import AppSettings
from app.core.models import (
    GuardrailsConfig,
    ProvidersRegistryConfig,
    RoutingMatrixConfig,
)


class ConfigValidationError(ValueError):
    """Raised when a YAML configuration violates its canonical JSON Schema."""


def _load_json_schema(schema_path: Path) -> dict[str, Any]:
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema file not found: {schema_path}")
    data = json.loads(schema_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid JSON Schema object in {schema_path}")
    return data


def _load_yaml_document(yaml_path: Path) -> dict[str, Any]:
    if not yaml_path.exists():
        raise FileNotFoundError(f"Config YAML file not found: {yaml_path}")
    loaded = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ConfigValidationError(f"Expected YAML mapping in {yaml_path}, got {type(loaded).__name__}")
    return {str(k): v for k, v in loaded.items()}


def validate_against_json_schema(data: dict[str, Any], schema_path: Path, source_name: str) -> None:
    """Validate raw parsed YAML dictionary against Draft 2020-12 JSON Schema."""
    schema = _load_json_schema(schema_path)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.path))
    if errors:
        first = errors[0]
        location = ".".join(str(p) for p in first.path) or "<root>"
        raise ConfigValidationError(
            f"Schema validation failed for {source_name} against {schema_path.name} "
            f"at {location}: {first.message}"
        )


def load_providers_config(
    settings: AppSettings,
    yaml_path: Path | None = None,
) -> ProvidersRegistryConfig:
    """Load and validate providers.yaml against schemas/providers.schema.json."""
    target = yaml_path or settings.resolve_config_yaml_path(
        "providers.yaml",
        settings.providers_config_path,
    )
    schema = settings.repo_root / "schemas" / "providers.schema.json"
    raw = _load_yaml_document(target)
    validate_against_json_schema(raw, schema, str(target))
    return ProvidersRegistryConfig.model_validate(raw)


def load_routing_matrix_config(
    settings: AppSettings,
    yaml_path: Path | None = None,
) -> RoutingMatrixConfig:
    """Load and validate routing-matrix.yaml against schemas/routing-matrix.schema.json."""
    target = yaml_path or settings.resolve_config_yaml_path(
        "routing-matrix.yaml",
        settings.routing_matrix_config_path,
    )
    schema = settings.repo_root / "schemas" / "routing-matrix.schema.json"
    raw = _load_yaml_document(target)
    validate_against_json_schema(raw, schema, str(target))
    return RoutingMatrixConfig.model_validate(raw)


def load_guardrails_config(
    settings: AppSettings,
    yaml_path: Path | None = None,
) -> GuardrailsConfig:
    """Load and validate guardrails.yaml against schemas/guardrails.schema.json."""
    target = yaml_path or settings.resolve_config_yaml_path(
        "guardrails.yaml",
        settings.guardrails_config_path,
    )
    schema = settings.repo_root / "schemas" / "guardrails.schema.json"
    raw = _load_yaml_document(target)
    validate_against_json_schema(raw, schema, str(target))
    return GuardrailsConfig.model_validate(raw)
