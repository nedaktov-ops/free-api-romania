"""data.gov.ro CKAN v3 connector (source-confirmed action API, 2026-12-16).

Supports pagination, a cap (--limit), and is client-injectable for offline tests.
"""

from __future__ import annotations

from typing import Any

from .. import config
from ..models import new_endpoint
from ..normalize import infer_sectors, normalize_institution

SOURCE_ID = "data.gov.ro"
FORMAT_MAP = {
    "JSON": "json",
    "XML": "xml",
    "CSV": "csv",
    "XLSX": "xlsx",
    "XLS": "xls",
    "RDF": "rdf",
    "TTL": "rdf",
    "N3": "rdf",
    "GEOJSON": "json",
    "HTML": "html",
    "ZIP": "zip",
    "TXT": "other",
    "PDF": "other",
}
DOWNLOAD_FORMATS = {"csv", "xlsx", "xls", "zip"}


def _format_of(raw: str) -> str:
    return FORMAT_MAP.get((raw or "").strip().upper().lstrip("."), "other")


def _protocol_of(url: str, fmt: str) -> str:
    lowered = url.lower()
    if "sparql" in lowered:
        return "sparql"
    if fmt == "rdf":
        return "dcat"
    if fmt in DOWNLOAD_FORMATS:
        return "download"
    if fmt == "json" and ("/api/" in lowered or "datastore" in lowered):
        return "rest"
    return "unknown"


def fetch_packages(
    client: Any, *, limit: int | None = None, page_size: int = 100
) -> list[dict[str, Any]]:
    base = config.sources()[SOURCE_ID]
    url = base["base_url"].rstrip("/") + base["legacy_ckan_api_disabled"]["packages"]
    packages: list[dict[str, Any]] = []
    start = 0
    while True:
        params = {"rows": page_size, "start": start, "q": ""}
        payload = client.get_json(url, params=params)
        result = payload.get("result", {}) if isinstance(payload, dict) else {}
        batch = result.get("results", []) or []
        packages.extend(batch)
        start += len(batch)
        if limit is not None and len(packages) >= limit:
            return packages[:limit]
        total = int(result.get("count", 0))
        if not batch or start >= total:
            return packages


def fetch_organizations(client: Any) -> list[dict[str, Any]]:
    base = config.sources()[SOURCE_ID]
    url = (
        base["base_url"].rstrip("/") + base["legacy_ckan_api_disabled"]["organizations"]
    )
    payload = client.get_json(url, params={"all_fields": "true"})
    return (payload.get("result") or []) if isinstance(payload, dict) else []


def fetch_groups(client: Any) -> list[str]:
    base = config.sources()[SOURCE_ID]
    url = base["base_url"].rstrip("/") + base["legacy_ckan_api_disabled"]["groups"]
    payload = client.get_json(url, params={"all_fields": "false"})
    result = (payload.get("result") or []) if isinstance(payload, dict) else []
    return [g if isinstance(g, str) else g.get("name", "") for g in result]


def to_endpoints(
    packages: list[dict[str, Any]],
    ingest_run_id: str,
    organizations: list[dict[str, Any]] | None = None,
    tax: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    tax = tax or config.taxonomy()
    org_titles = {
        org.get("name", ""): org.get("title", org.get("name", ""))
        for org in (organizations or [])
    }
    endpoints: list[dict[str, Any]] = []
    for package in packages:
        org = package.get("organization") or {}
        org_name = org.get("name", "")
        institution_raw = org_titles.get(org_name) or org.get("title", "") or ""
        groups = [
            g.get("name", "") if isinstance(g, dict) else g
            for g in package.get("groups", [])
        ]
        notes = package.get("notes", "") or ""
        for index, resource in enumerate(package.get("resources", []) or []):
            url = resource.get("url")
            if not url:
                continue
            fmt = _format_of(resource.get("format", ""))
            title_parts = [package.get("title", "Untitled dataset")]
            resource_name = resource.get("name")
            if resource_name and resource_name != title_parts[0]:
                title_parts.append(resource_name)
            title = " — ".join(title_parts)
            text = " ".join(filter(None, [title, notes, institution_raw]))
            primary, secondary = infer_sectors(text, groups, tax)
            endpoints.append(
                new_endpoint(
                    url=url,
                    title=title,
                    description=(notes or resource.get("description", ""))[:1000],
                    institution_raw=institution_raw,
                    institution_normalized=normalize_institution(
                        institution_raw, tax.get("institution_aliases", {})
                    ),
                    sector_tags=[primary, *secondary],
                    format=fmt,
                    protocol=_protocol_of(url, fmt),
                    auth_required=False,
                    source_id=SOURCE_ID,
                    discovery_method="connector",
                    status="discovered",
                    ingest_run_id=ingest_run_id,
                    raw_record_ref=f"package:{package.get('id', '')}:resource:{index}",
                )
            )
    return endpoints
