"""Idempotent catalog persistence. Writes are atomic and hash-stable."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from . import config
from .models import merge_preserving_curated
from .logging_utils import info


def load_catalog(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or config.CATALOG_PATH
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{lineno}: {exc}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"record at {path}:{lineno} is not an object")
            records.append(record)
    return records


def dedupe(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Last record wins per id; deterministic sorted output."""
    by_id: dict[str, dict[str, Any]] = {}
    for record in records:
        by_id[record["id"]] = record
    return [by_id[key] for key in sorted(by_id)]


def merge_into(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    *,
    preserve_lifecycle: bool = True,
) -> list[dict[str, Any]]:
    current = {r["id"]: r for r in existing}
    for record in incoming:
        key = record["id"]
        if key in current:
            current[key] = merge_preserving_curated(
                current[key], record, preserve_lifecycle=preserve_lifecycle
            )
        else:
            current[key] = record
    return [current[key] for key in sorted(current)]


def _payload(records: list[dict[str, Any]]) -> str:
    lines = [
        json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for r in dedupe(records)
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def write_catalog(
    records: list[dict[str, Any]], *, dry_run: bool = False, path: Path | None = None
) -> dict[str, Any]:
    path = path or config.CATALOG_PATH
    final = dedupe(records)
    payload = _payload(final)
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    changed = payload != before
    if changed and not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix="catalog-", suffix=".jsonl", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        info("catalog_written", path=str(path), records=len(final), changed=True)
    else:
        info(
            "catalog_unchanged_or_dry",
            path=str(path),
            records=len(final),
            changed=changed,
            dry_run=dry_run,
        )
    return {"changed": changed, "count": len(final), "dry_run": dry_run}
