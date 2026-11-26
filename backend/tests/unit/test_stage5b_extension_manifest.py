"""Validation tests for the Contour D MV3 browser extension manifest, bundles, and secret safety."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path


class _AssetRefParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "script" and attr_map.get("src"):
            self.scripts.append(attr_map["src"] or "")
        elif tag == "link" and attr_map.get("href"):
            self.links.append(attr_map["href"] or "")


def _extension_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "extension"


def test_extension_manifest_mv3_structure_and_permissions() -> None:
    ext_dir = _extension_dir()
    manifest_path = ext_dir / "manifest.json"
    assert manifest_path.is_file(), f"Missing {manifest_path}"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert isinstance(manifest["name"], str) and len(manifest["name"]) > 0
    assert isinstance(manifest["version"], str) and len(manifest["version"]) > 0

    required_perms = {"activeTab", "storage", "alarms", "contextMenus", "scripting", "sidePanel"}
    perms = set(manifest["permissions"])
    assert required_perms.issubset(perms)
    assert perms.isdisjoint({"<all_urls>", "cookies", "webRequest", "webRequestBlocking", "debugger"})

    host_perms = set(manifest["host_permissions"])
    assert "http://127.0.0.1/*" in host_perms
    assert "http://localhost/*" in host_perms
    assert "<all_urls>" not in host_perms
    assert "*://*/*" not in host_perms

    joined_hosts = "\n".join(host_perms)
    for domain in ("claude.ai", "gamma.app", "alice.yandex.ru", "suno.com"):
        assert domain in joined_hosts, f"Missing Contour D domain {domain} in host_permissions"


def test_extension_built_artifacts_and_html_refs_exist() -> None:
    ext_dir = _extension_dir()
    manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))

    sw_rel = manifest["background"]["service_worker"]
    sw_path = (ext_dir / sw_rel).resolve()
    assert sw_path.is_relative_to(ext_dir.resolve())
    assert sw_path.is_file(), f"Missing built service worker: {sw_path}"
    assert sw_path.stat().st_size > 0

    popup_rel = manifest["action"]["default_popup"]
    sidepanel_rel = manifest["side_panel"]["default_path"]
    for html_rel in (popup_rel, sidepanel_rel):
        html_path = (ext_dir / html_rel).resolve()
        assert html_path.is_relative_to(ext_dir.resolve())
        assert html_path.is_file(), f"Missing HTML entry: {html_path}"

        parser = _AssetRefParser()
        parser.feed(html_path.read_text(encoding="utf-8"))
        assert parser.scripts, f"No <script> bundle found in {html_rel}"
        for asset_ref in [*parser.scripts, *parser.links]:
            assert isinstance(asset_ref, str)
            asset_path = (html_path.parent / asset_ref).resolve()
            assert asset_path.is_relative_to(ext_dir.resolve())
            assert asset_path.is_file(), f"Missing referenced asset {asset_ref} in {html_rel}"
            assert asset_path.stat().st_size > 0

    content_scripts = manifest.get("content_scripts", [])
    assert len(content_scripts) >= 1
    for entry in content_scripts:
        for js_rel in entry["js"]:
            js_path = (ext_dir / js_rel).resolve()
            assert js_path.is_relative_to(ext_dir.resolve())
            assert js_path.is_file(), f"Missing built content script: {js_path}"
            assert js_path.stat().st_size > 0


def test_extension_contains_no_hardcoded_secrets() -> None:
    ext_dir = _extension_dir()
    secret_patterns = [
        re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
        re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
        re.compile(r"\bghp_[0-9A-Za-z]{20,}\b"),
        re.compile(r"Bearer\s+[A-Za-z0-9._~-]{16,}"),
        re.compile(r"""client_secret\s*[:=]\s*["'][A-Za-z0-9_-]{12,}["']"""),
    ]
    checked_files = 0
    for path in ext_dir.rglob("*"):
        if not path.is_file():
            continue
        if "node_modules" in path.parts:
            continue
        if path.suffix.lower() not in {".ts", ".js", ".mjs", ".html", ".json", ".css"}:
            continue
        checked_files += 1
        content = path.read_text(encoding="utf-8")
        for pat in secret_patterns:
            match = pat.search(content)
            assert match is None, f"Potential hardcoded secret found in {path}: {match.group(0)}"

    assert checked_files >= 8
