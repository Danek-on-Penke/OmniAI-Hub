"""Declarative pipeline manifest loader, JSON Schema validator, and alias resolver."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from app.core.models import PipelineManifest
from app.core.yaml_loader import (
    ConfigValidationError,
    _load_yaml_document,
    validate_against_json_schema,
)

PIPELINE_ALIASES: dict[str, str] = {
    "presentations_builder": "slides_deck",
    "voice_clone_tts": "tts_voiceover",
}


class PipelineNotFoundError(KeyError):
    """Raised when a requested pipeline_id or alias does not exist."""


class PipelineInputError(ValueError):
    """Raised when pipeline run inputs fail inputs_schema validation."""


def _apply_schema_defaults(inputs: dict[str, Any], inputs_schema: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(inputs)
    props = inputs_schema.get("properties")
    if isinstance(props, dict):
        for key, prop_schema in props.items():
            if key not in merged and isinstance(prop_schema, dict) and "default" in prop_schema:
                merged[key] = copy.deepcopy(prop_schema["default"])
    return merged


class PipelineRegistry:
    """Discovers and validates declarative pipelines/*/pipeline.yaml manifests."""

    def __init__(
        self,
        *,
        repo_root: Path,
        extra_pipelines_dir: Path | None = None,
    ) -> None:
        self._repo_root = repo_root
        self._schema_path = repo_root / "schemas" / "pipeline-manifest.schema.json"
        self._builtin_dir = repo_root / "pipelines"
        self._extra_dir = extra_pipelines_dir
        self._manifests: dict[str, PipelineManifest] = {}
        self.reload()

    def reload(self) -> None:
        loaded: dict[str, PipelineManifest] = {}
        search_dirs = [self._builtin_dir]
        if self._extra_dir is not None and self._extra_dir.exists():
            search_dirs.append(self._extra_dir)

        reverse_aliases: dict[str, list[str]] = {}
        for alias_id, canonical_id in PIPELINE_ALIASES.items():
            reverse_aliases.setdefault(canonical_id, []).append(alias_id)

        for base_dir in search_dirs:
            if not base_dir.is_dir():
                continue
            for manifest_file in sorted(base_dir.glob("*/pipeline.yaml")):
                raw = _load_yaml_document(manifest_file)
                validate_against_json_schema(raw, self._schema_path, str(manifest_file))
                manifest = PipelineManifest.model_validate(raw)
                manifest = manifest.model_copy(
                    update={"aliases": sorted(reverse_aliases.get(manifest.pipeline_id, []))}
                )
                loaded[manifest.pipeline_id] = manifest

        self._manifests = loaded

    def list_manifests(self) -> list[PipelineManifest]:
        return sorted(self._manifests.values(), key=lambda m: (m.category_id, m.pipeline_id))

    def resolve_pipeline_id(self, pipeline_id: str) -> str:
        clean = pipeline_id.strip()
        if clean in self._manifests:
            return clean
        aliased = PIPELINE_ALIASES.get(clean)
        if aliased and aliased in self._manifests:
            return aliased
        raise PipelineNotFoundError(f"Pipeline {pipeline_id!r} not found")

    def get_manifest(self, pipeline_id: str) -> PipelineManifest:
        canonical = self.resolve_pipeline_id(pipeline_id)
        return self._manifests[canonical]

    def validate_and_normalize_inputs(
        self,
        manifest: PipelineManifest,
        raw_inputs: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(raw_inputs, dict):
            raise PipelineInputError("inputs must be a JSON object")
        normalized = _apply_schema_defaults(raw_inputs, manifest.inputs_schema)
        if manifest.inputs_schema:
            try:
                validator = Draft202012Validator(
                    manifest.inputs_schema,
                    format_checker=FormatChecker(),
                )
                validator.validate(normalized)
            except ValidationError as exc:
                loc = ".".join(str(p) for p in exc.path) or "<root>"
                raise PipelineInputError(
                    f"Invalid input for pipeline {manifest.pipeline_id!r} at {loc}: {exc.message}"
                ) from exc
        return normalized


__all__ = [
    "PIPELINE_ALIASES",
    "ConfigValidationError",
    "PipelineInputError",
    "PipelineNotFoundError",
    "PipelineRegistry",
]
