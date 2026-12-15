"""Open Admin Data connector.

Owner decision (2026-12-16): its JSON endpoints are ALSO catalog entries, and the
administrative records are used as a geography/normalization lookup.
"""

from __future__ import annotations

from typing import Any

from .. import config
from ..models import new_endpoint
from ..normalize import infer_sectors

SOURCE_ID = "openadmindata"


def fetch_geography(client: Any) -> dict[str, Any]:
    """Load administrative divisions for normalization joins."""
    cfg = config.sources()[SOURCE_ID]
    base = cfg["base_url"].rstrip("/")
    result: dict[str, Any] = {"levels": {}, "names": []}
    for path in cfg["endpoints"]:
        payload = client.get_json(base + path)
        if not isinstance(payload, dict):
            continue
        data = payload.get("data", payload)
        for level, records in data.items() if isinstance(data, dict) else []:
            if not isinstance(records, list):
                continue
            result["levels"][level] = records
            for record in records:
                for key in ("name_local", "name_en"):
                    if isinstance(record, dict) and record.get(key):
                        result["names"].append(record[key])
    return result


def to_endpoints(client: Any, ingest_run_id: str) -> list[dict[str, Any]]:
    """Each documented static JSON API endpoint becomes a catalog entry."""
    cfg = config.sources()[SOURCE_ID]
    base = cfg["base_url"].rstrip("/")
    tax = config.taxonomy()
    endpoints: list[dict[str, Any]] = []
    descriptions = {
        "countries/ro": "Full Romanian administrative dataset — all levels and records.",
        "ro/region": "All 8 Romanian development regions (Regiune).",
        "ro/county": "All 42 Romanian counties (Județ).",
        "ro/city": "All 204 Romanian cities (Oraș).",
    }
    for path in cfg["endpoints"]:
        url = base + path
        label = path.strip("/").replace("/", " ")
        title = f"Open Admin Data — {label}"
        primary, secondary = infer_sectors(title + " administrativ", [], tax)
        endpoints.append(
            new_endpoint(
                url=url,
                title=title,
                description=descriptions.get(
                    label.lower(), "Bilingual administrative division data."
                ),
                institution_raw="Open Admin Data",
                institution_normalized="Open Admin Data",
                administrative_level="national",
                sector_tags=[primary, *secondary],
                format="json",
                protocol="static_json",
                auth_required=False,
                source_id=SOURCE_ID,
                discovery_method="connector",
                status="discovered",
                ingest_run_id=ingest_run_id,
                raw_record_ref=f"endpoint:{path}",
            )
        )
    return endpoints
