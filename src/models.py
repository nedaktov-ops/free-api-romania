"""Canonical ApiEndpoint construction, hashing, validation and curated-field merge."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from jsonschema import Draft202012Validator

from . import config
from .normalize import infer_format_from_url

SCHEMA_VERSION = "1.0.0"
SCHEMA_PATH = config.ROOT / "schemas" / "api_endpoint.schema.json"


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_id(url: str) -> str:
    return "ep_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def make_parent_id(*parts: str) -> str:
    return "ds_" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def content_hash(record: dict[str, Any]) -> str:
    """Stable hash of a record excluding the hash field itself."""
    payload = {k: v for k, v in record.items() if k != "content_hash"}
    blob = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def new_endpoint(
    *,
    url: str,
    title: str,
    description: str = "",
    institution_raw: str = "",
    institution_normalized: str = "",
    administrative_level: str = "other",
    sector_tags: list[str] | None = None,
    format: str = "other",
    protocol: str = "unknown",
    auth_required: Any = "unknown",
    source_id: str = "",
    discovery_method: str = "connector",
    status: str = "discovered",
    raw_record_ref: str = "",
    ingest_run_id: str = "",
    resource_type: str = "STATIC_DATASET",
    parent_id: str | None = None,
    title_en: str = "",
    description_en: str = "",
    institution_normalized_en: str = "",
    domain_tags: list[str] | None = None,
    county: str | None = None,
    siruta: str | None = None,
    license: str | None = None,
    attribution: str = "",
    http_method: str = "GET",
    probe_mode: str = "not_probed",
    probe_url: str | None = None,
    docs_url: str | None = None,
) -> dict[str, Any]:
    now = utcnow()
    format = infer_format_from_url(url, format)
    record = {
        "id": make_id(url),
        "canonical_url": url,
        "title": title,
        "description": description,
        "institution_raw": institution_raw,
        "institution_normalized": institution_normalized,
        "institution_normalized_en": institution_normalized_en,
        "administrative_level": administrative_level,
        "sector_tags": sorted(set(sector_tags or [])),
        "format": format,
        "protocol": protocol,
        "auth_required": auth_required,
        "source_id": source_id,
        "discovery_method": discovery_method,
        "status": status,
        "consecutive_failures": 0,
        "latency_ms": {"p50": None, "p95": None, "last": None},
        "first_seen": now,
        "last_seen": now,
        "last_verified": None,
        "content_hash": "",
        "schema_version": SCHEMA_VERSION,
        "parent_id": parent_id,
        "resource_type": resource_type,
        "title_en": title_en,
        "description_en": description_en,
        "domain_tags": sorted(set(domain_tags or [])),
        "county": county,
        "siruta": siruta,
        "license": license,
        "attribution": attribution,
        "health_status": "unknown",
        "review_status": "unreviewed",
        "confidence": None,
        "blocked_reason": None,
        "probe_mode": probe_mode,
        "http_method": http_method,
        "probe_url": probe_url,
        "docs_url": docs_url,
        "provenance": {
            "raw_record_ref": raw_record_ref,
            "ingest_run_id": ingest_run_id,
            "prompt_version": None,
            "model_id": None,
            "curated_override_fields": [],
        },
    }
    record["content_hash"] = content_hash(record)
    return record


def new_parent(
    *,
    title_ro: str,
    title_en: str = "",
    description_ro: str = "",
    description_en: str = "",
    institution_ro: str = "",
    institution_en: str = "",
    source_id: str = "",
    source_url: str | None = None,
    domain_tags: list[str] | None = None,
    resource_types: list[str] | None = None,
    resource_type: str = "STATIC_DATASET",
    license: str | None = None,
    attribution: str = "",
    administrative_level: str = "other",
    county: str | None = None,
    siruta: str | None = None,
) -> dict[str, Any]:
    now = utcnow()
    pid = make_parent_id(source_id, title_ro, institution_ro)
    record: dict[str, Any] = {
        "id": pid,
        "title_ro": title_ro,
        "title_en": title_en or title_ro,
        "description_ro": description_ro,
        "description_en": description_en or description_ro,
        "institution_ro": institution_ro,
        "institution_en": institution_en or institution_ro,
        "administrative_level": administrative_level,
        "county": county,
        "siruta": siruta,
        "source_id": source_id,
        "source_url": source_url,
        "domain_tags": sorted(set(domain_tags or [])),
        "resource_types": sorted(set(resource_types or [resource_type])),
        "license": license,
        "attribution": attribution,
        "status": "discovered",
        "child_count": 0,
        "first_seen": now,
        "last_seen": now,
        "last_verified": None,
        "confidence": None,
        "review_status": "unreviewed",
        "content_hash": "",
        "schema_version": SCHEMA_VERSION,
        "provenance": {"created_by": "ingest", "source_id": source_id},
    }
    record["content_hash"] = content_hash(record)
    return record


def parent_validator() -> Draft202012Validator:
    with (config.ROOT / "schemas" / "parent.schema.json").open(
        "r", encoding="utf-8"
    ) as handle:
        schema = json.load(handle)
    return Draft202012Validator(schema)


def validate_parent(record: dict[str, Any]) -> list[str]:
    return sorted(e.message for e in parent_validator().iter_errors(record))


def validator() -> Draft202012Validator:
    with SCHEMA_PATH.open("r", encoding="utf-8") as handle:
        schema = json.load(handle)
    return Draft202012Validator(schema)


def validate(record: dict[str, Any]) -> list[str]:
    return sorted(e.message for e in validator().iter_errors(record))


def is_valid(record: dict[str, Any]) -> bool:
    return not validate(record)


def merge_preserving_curated(
    existing: dict[str, Any],
    incoming: dict[str, Any],
    *,
    preserve_lifecycle: bool = True,
) -> dict[str, Any]:
    """Never blindly overwrite a manually curated field."""
    curated = set(existing.get("provenance", {}).get("curated_override_fields", []))
    merged = dict(existing)
    for key, value in incoming.items():
        if key in curated and key != "content_hash":
            continue
        merged[key] = value
    # Ingest must not clobber lifecycle state; validation explicitly may update it.
    if preserve_lifecycle:
        for key in (
            "status",
            "consecutive_failures",
            "first_seen",
            "latency_ms",
            "last_verified",
        ):
            merged[key] = existing.get(key, merged.get(key))
    merged["last_seen"] = incoming.get("last_seen", utcnow())
    merged["content_hash"] = content_hash(merged)
    return merged
