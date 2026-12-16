"""Robots-compliant ingestion from data.gov.ro's DCAT-AP JSON-LD catalog.

VERIFIED 2026-12-16: data.gov.ro/robots.txt disallows /api/ for all user agents and
sets Crawl-Delay: 10. The CKAN action API connector is therefore DISABLED by
default. The DCAT JSON-LD catalog lives at /catalog.jsonld (outside /api/) and is
paginated via hydra:nextPage (100 items/page, 53 pages, 5,295 datasets).
"""

from __future__ import annotations

from typing import Any

from .. import config
from ..models import new_endpoint
from ..normalize import infer_sectors, normalize_institution
from .datagovro import _format_of, _protocol_of

SOURCE_ID = "data.gov.ro"
DCAT = "http://www.w3.org/ns/dcat#"
DCT = "http://purl.org/dc/terms/"
HYDRA = "http://www.w3.org/ns/hydra/core#"
FOAF = "http://xmlns.com/foaf/0.1/"


def _values(node: dict[str, Any], key: str) -> list[Any]:
    return node.get(key, []) if isinstance(node, dict) else []


def _value(node: dict[str, Any], key: str) -> str:
    items = _values(node, key)
    if not items:
        return ""
    first = items[0]
    if isinstance(first, dict):
        return str(first.get("@value") or first.get("@id") or "")
    return str(first)


def fetch_pages(
    client: Any, *, limit: int | None = None, max_pages: int | None = None
) -> list[dict[str, Any]]:
    """Follow hydra:nextPage; respect the client's crawl delay."""
    cfg = config.sources()[SOURCE_ID]
    url = cfg["base_url"].rstrip("/") + cfg["dcat"]
    nodes: list[dict[str, Any]] = []
    seen: set[str] = set()
    page = 0
    while url and url not in seen:
        seen.add(url)
        payload = client.get_json(url)
        if isinstance(payload, dict):
            batch = payload.get("@graph", [payload])
        elif isinstance(payload, list):
            batch = payload
        else:
            break
        nodes.extend(batch)
        page += 1
        if max_pages and page >= max_pages:
            break
        if limit and len(nodes) >= limit:
            break
        next_pages = [
            n
            for n in batch
            if any(HYDRA + "PagedCollection" in str(t) for t in _values(n, "@type"))
        ]
        if not next_pages:
            break
        url = _value(next_pages[0], HYDRA + "nextPage")
    # Do NOT truncate nodes here: Dataset and Organization nodes needed for
    # mapping may appear after the first Distribution nodes. Cap endpoints later.
    return nodes


def to_endpoints(
    nodes: list[dict[str, Any]], ingest_run_id: str, tax: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    tax = tax or config.taxonomy()
    datasets = {
        n["@id"]: n
        for n in nodes
        if any(DCAT + "Dataset" in str(t) for t in _values(n, "@type"))
    }
    org_names = {
        n["@id"]: (
            _value(n, FOAF + "name") or _value(n, "http://www.w3.org/2006/vcard/ns#fn")
        )
        for n in nodes
        if any(k in str(n.get("@type", "")) for k in ("Organization", "vcard"))
    }
    endpoints: list[dict[str, Any]] = []
    for node in nodes:
        if not any(DCAT + "Distribution" in str(t) for t in _values(node, "@type")):
            continue
        url = _value(node, DCAT + "accessURL")
        if not url or not url.startswith(("http://", "https://")):
            continue
        dataset_id = node.get("@id", "").split("/resource/")[0]
        dataset = datasets.get(dataset_id, {})
        keywords = [
            str(k.get("@value", ""))
            for k in _values(dataset, DCAT + "keyword")
            if isinstance(k, dict)
        ]
        publisher = _value(dataset, DCT + "publisher")
        institution = org_names.get(publisher, "") or publisher.rsplit("/", 1)[-1]
        fmt = _format_of(_value(node, DCT + "format"))
        title = (
            _value(node, DCT + "title") or _value(dataset, DCT + "title") or "Untitled"
        )
        description = _value(dataset, DCT + "description")
        text = " ".join(filter(None, [title, description, institution, *keywords]))
        primary, secondary = infer_sectors(text, keywords, tax)
        endpoints.append(
            new_endpoint(
                url=url,
                title=title,
                description=description[:1000],
                institution_raw=institution,
                institution_normalized=normalize_institution(
                    institution, tax.get("institution_aliases", {})
                ),
                sector_tags=[primary, *secondary],
                format=fmt,
                protocol=_protocol_of(url, fmt),
                auth_required=False,
                source_id=SOURCE_ID,
                discovery_method="connector",
                status="discovered",
                ingest_run_id=ingest_run_id,
                raw_record_ref=f"dcat:{node.get('@id', '')}",
            )
        )
    return endpoints
