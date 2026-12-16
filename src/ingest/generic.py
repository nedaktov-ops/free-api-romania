"""Generic adapter driven entirely by sources/*.yaml — no Python code per source.

`enabled: false` sources are skipped; `verification: VERIFY` sources are logged as
seed-only and are never enabled implicitly.
"""

from __future__ import annotations

from typing import Any

from .. import config
from ..logging_utils import info, warn
from ..models import new_endpoint
from ..sources import active_sources, load_registry, seed_endpoints
from . import datagovro, datagovro_dcat


def _declarative_endpoints(
    source_id: str, source: dict[str, Any], run_id: str
) -> list[dict[str, Any]]:
    endpoints: list[dict[str, Any]] = []
    for row in seed_endpoints(source):
        endpoints.append(
            new_endpoint(
                url=row["url"],
                title=row.get("name_ro") or row.get("name_en") or source["id"],
                description=row.get("description_ro", ""),
                title_en=row.get("name_en", ""),
                description_en=row.get("description_en", ""),
                institution_raw=source.get("institution_ro", ""),
                institution_normalized=source.get("institution_ro", ""),
                institution_normalized_en=source.get("institution_en", ""),
                license=row.get("license") or source.get("license"),
                attribution=row.get("attribution") or source.get("attribution", ""),
                resource_type=row.get(
                    "resource_type", source.get("default_resource_type", "LIVE_API")
                ),
                auth_required=row.get(
                    "auth_required", source.get("auth_required", False)
                ),
                http_method=row.get("http_method", "GET"),
                probe_mode=row.get(
                    "probe_mode", source.get("probe_mode", "not_probed")
                ),
                probe_url=row.get("probe_url"),
                docs_url=row.get("docs_url"),
                source_id=source_id,
                discovery_method="connector",
                status="discovered",
                ingest_run_id=run_id,
                raw_record_ref=f"registry:{source_id}:{row['url']}",
            )
        )
    return endpoints


def _dcat(
    source_id: str,
    source: dict[str, Any],
    client: Any,
    run_id: str,
    limit: int | None,
    max_pages: int | None = None,
) -> list[dict[str, Any]]:
    nodes = datagovro_dcat.fetch_pages(client, max_pages=max_pages)
    endpoints = datagovro_dcat.to_endpoints(nodes, run_id)
    if limit:
        endpoints = endpoints[:limit]
    for ep in endpoints:
        ep["license"] = source.get("license")
        ep["attribution"] = source.get("attribution", "")
        ep["institution_normalized_en"] = source.get(
            "institution_en", ep["institution_normalized"]
        )
        ep["resource_type"] = source.get("default_resource_type", "STATIC_DATASET")
        ep["source_id"] = source_id
    return endpoints


def _ckan(
    source_id: str, source: dict[str, Any], client: Any, run_id: str, limit: int | None
) -> list[dict[str, Any]]:
    base = source["base_url"].rstrip("/")
    url = base + source.get("api_path", "/api/3/action/package_search")
    payload = client.get_json(url, params={"rows": 100, "start": 0, "q": ""})
    packages = (
        (payload.get("result", {}) or {}).get("results", [])[:limit]
        if limit
        else (payload.get("result", {}) or {}).get("results", [])
    )
    endpoints = datagovro.to_endpoints(packages, run_id)
    for ep in endpoints:
        ep["license"] = source.get("license")
        ep["attribution"] = source.get("attribution", "")
        ep["institution_normalized_en"] = source.get("institution_en", "")
        ep["resource_type"] = source.get("default_resource_type", "STATIC_DATASET")
        ep["source_id"] = source_id
    return endpoints


def ingest_all(
    client: Any,
    *,
    run_id: str,
    limit: int | None = None,
    source_filter: str = "all",
    max_pages: int | None = None,
) -> list[dict[str, Any]]:
    registry = load_registry()
    sources = active_sources(registry)
    if source_filter != "all" and source_filter in sources:
        sources = {source_filter: sources[source_filter]}
    results: list[dict[str, Any]] = []
    for source_id, source in sources.items():
        if source["verification"] == "VERIFY":
            warn(
                "seed_only_source",
                source=source_id,
                note=source.get("verification_note", ""),
            )
        kind = source["kind"]
        try:
            if kind == "dcat_jsonld":
                results += _dcat(source_id, source, client, run_id, limit, max_pages)
            elif kind == "ckan":
                results += _ckan(source_id, source, client, run_id, limit)
            elif kind in {"static_json", "manual_seed", "arcgis_hub", "html_links"}:
                results += _declarative_endpoints(source_id, source, run_id)
            else:
                warn("unsupported_kind", source=source_id, kind=kind)
        except Exception as exc:
            warn("source_ingest_failed", source=source_id, error=str(exc))
        info("generic_source_done", source=source_id, kind=kind, total=len(results))
    return results
