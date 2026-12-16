"""Declarative source registry: sources/*.yaml require zero Python code to add.

Each file declares its kind; src/ingest/generic.py dispatches by kind. A source can be
seeded with `enabled: false` and `verification: VERIFY` when its endpoint is unconfirmed.
"""

from __future__ import annotations

from typing import Any

import yaml

from . import config
from .logging_utils import info, warn

VALID_KINDS = {
    "dcat_jsonld",
    "ckan",
    "static_json",
    "arcgis_hub",
    "html_links",
    "manual_seed",
}


def load_registry() -> dict[str, dict[str, Any]]:
    registry: dict[str, dict[str, Any]] = {}
    for path in sorted(config.SOURCES_DIR.glob("*.yaml")):
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
        if not isinstance(data, dict) or "id" not in data:
            warn("invalid_source_file", path=str(path))
            continue
        source_id = data["id"]
        if source_id in registry:
            raise ValueError(f"duplicate source id {source_id} in {path}")
        kind = data.get("kind", "manual_seed")
        if kind not in VALID_KINDS:
            raise ValueError(f"unknown kind {kind!r} in {path}")
        data["_registry_file"] = str(path.relative_to(config.ROOT))
        data.setdefault("enabled", False)
        data.setdefault("verification", "VERIFY")
        registry[source_id] = data
    info(
        "registry_loaded",
        sources=len(registry),
        enabled=sum(1 for s in registry.values() if s["enabled"]),
        unverified=sum(1 for s in registry.values() if s["verification"] == "VERIFY"),
    )
    return registry


def active_sources(
    registry: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    registry = registry or load_registry()
    return {sid: src for sid, src in registry.items() if src.get("enabled")}


def seed_endpoints(source: dict[str, Any]) -> list[dict[str, Any]]:
    """Return declarative endpoint declarations for manual_seed/static_json sources."""
    results: list[dict[str, Any]] = []
    base = source.get("base_url", "").rstrip("/")
    for endpoint in source.get("endpoints", []) or []:
        url = endpoint.get("url") or base + endpoint.get("path", "")
        if not url:
            continue
        row = dict(endpoint)
        row["url"] = url
        row.setdefault("resource_type", source.get("default_resource_type", "LIVE_API"))
        row.setdefault("institution_ro", source.get("institution_ro", ""))
        row.setdefault("institution_en", source.get("institution_en", ""))
        row.setdefault("license", source.get("license"))
        row.setdefault("attribution", source.get("attribution", ""))
        for key in ("probe_mode", "probe_url", "docs_url", "auth_required"):
            row.setdefault(key, source.get(key))
        results.append(row)
    return results
