"""Publish static meta-API outputs: catalog.json, feeds.json, search_index.json.

All outputs are written on every run to GitHub Pages/CDN — the site is itself a
zero-cost meta-API. Default views are LIVE_API and DYNAMIC_FEED only.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .logging_utils import info

DEFAULT_VIEWS = {"LIVE_API", "DYNAMIC_FEED"}
PARENT_FIELDS = (
    "id",
    "title_ro",
    "title_en",
    "description_ro",
    "description_en",
    "institution_ro",
    "institution_en",
    "administrative_level",
    "county",
    "siruta",
    "source_id",
    "source_url",
    "domain_tags",
    "resource_types",
    "license",
    "attribution",
    "status",
    "review_status",
    "child_count",
    "last_verified",
    "confidence",
)
CHILD_FIELDS = (
    "id",
    "parent_id",
    "canonical_url",
    "resource_type",
    "format",
    "protocol",
    "http_method",
    "auth_required",
    "health_status",
    "latency_ms",
    "last_verified",
    "title_ro",
    "title_en",
    "institution_ro",
    "institution_en",
    "license",
    "attribution",
)
RESOURCE_FIELDS = (
    "id",
    "canonical_url",
    "resource_type",
    "format",
    "protocol",
    "http_method",
    "auth_required",
    "health_status",
    "last_verified",
)


def _resources_by_parent(
    endpoints: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    from .parents import parent_key

    result: dict[str, list[dict[str, Any]]] = {}
    for endpoint in endpoints:
        key = endpoint.get("parent_id") or parent_key(endpoint)
        result.setdefault(key, []).append(
            {field: endpoint.get(field) for field in RESOURCE_FIELDS}
        )
    return result


def _write(path: Path, payload: Any, dry_run: bool) -> int:
    text = (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    )
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return len(text)


def build_outputs(
    parents: list[dict[str, Any]],
    endpoints: list[dict[str, Any]],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    live = [
        e
        for e in endpoints
        if e.get("resource_type") in DEFAULT_VIEWS
        and e.get("health_status") not in {"archived", "quarantined"}
    ]
    # Faster endpoints rank higher.
    live.sort(key=lambda e: (e.get("latency_ms") or {}).get("p95") or 10**9)
    listed_parents = [
        p
        for p in parents
        if p.get("status") in {"active", "degraded", "discovered"}
        and p.get("review_status") != "needs_review"
    ]
    listed_parents.sort(key=lambda p: p.get("confidence") or 0, reverse=True)
    by_parent = _resources_by_parent(endpoints)

    def parent_row(parent: dict[str, Any]) -> dict[str, Any]:
        row = {k: parent.get(k) for k in PARENT_FIELDS}
        row["resources"] = by_parent.get(parent["id"], [])
        return row

    meta = {
        "generated_at": now,
        "schema_version": config.SCHEMA_VERSION_V2,
        "total_parents": len(parents),
        "total_endpoints": len(endpoints),
        "listed_parents": len(listed_parents),
        "live_endpoints": len(live),
        "default_views": sorted(DEFAULT_VIEWS),
    }
    sizes = {
        "catalog.json": _write(
            config.CATALOG_JSON_PATH,
            {
                "meta": meta,
                "parents": [
                    {k: p.get(k) for k in PARENT_FIELDS} for p in listed_parents
                ],
            },
            dry_run,
        ),
        "feeds.json": _write(
            config.FEEDS_JSON_PATH,
            {
                "meta": meta,
                "endpoints": [{k: e.get(k) for k in CHILD_FIELDS} for e in live],
            },
            dry_run,
        ),
        "search_index.json": _write(
            config.INDEX_PATH,
            {
                "meta": meta,
                "endpoints": [parent_row(p) for p in listed_parents],
            },
            dry_run,
        ),
    }
    info("outputs_built", dry_run=dry_run, **sizes)
    return {"meta": meta, "sizes": sizes}
