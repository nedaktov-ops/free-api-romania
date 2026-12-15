"""Build the compact static search index consumed by the GitHub Pages UI."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .lifecycle import is_publicly_listed
from .logging_utils import info

FIELDS = (
    "id",
    "canonical_url",
    "title",
    "description",
    "institution_normalized",
    "administrative_level",
    "sector_tags",
    "format",
    "protocol",
    "status",
    "last_verified",
    "source_id",
)


def build_index(
    records: list[dict[str, Any]], *, dry_run: bool = False, path: Path | None = None
) -> dict[str, Any]:
    path = path or config.INDEX_PATH
    listed = [r for r in records if is_publicly_listed(r)]
    payload = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "schema_version": "1.0.0",
            "total_in_catalog": len(records),
            "listed": len(listed),
            "healthy_count": sum(1 for r in listed if r["status"] == "active"),
            "by_source": _counts(records, "source_id"),
            "by_status": _counts(records, "status"),
        },
        "endpoints": [{key: r.get(key) for key in FIELDS} for r in listed],
    }
    text = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    info("index_built", listed=len(listed), bytes=len(text), dry_run=dry_run)
    return {"listed": len(listed), "bytes": len(text), "path": str(path)}


def _counts(records: list[dict[str, Any]], key: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for record in records:
        value = str(record.get(key, "unknown"))
        result[value] = result.get(value, 0) + 1
    return dict(sorted(result.items()))
