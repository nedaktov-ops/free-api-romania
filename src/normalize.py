"""Deterministic normalization and taxonomy rules. No LLM in this module."""

from __future__ import annotations

import re
from typing import Any

# Deterministic English labels for the controlled vocabulary. LLM fills free text.
SECTOR_EN = {
    "healthcare": "Healthcare",
    "education": "Education",
    "transportation": "Transportation",
    "finance": "Finance",
    "justice": "Justice",
    "environment": "Environment",
    "procurement": "Procurement",
    "administration": "Administration",
    "agriculture": "Agriculture",
    "energy": "Energy",
    "society": "Society",
    "other": "Other",
}


def translate_sector(sector: str) -> str:
    return SECTOR_EN.get(sector, sector)


URL_FORMAT_MAP = {
    ".json": "json",
    ".geojson": "geojson",
    ".xml": "xml",
    ".xsd": "xsd",
    ".csv": "csv",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".pdf": "pdf",
    ".rdf": "rdf",
    ".ttl": "rdf",
    ".html": "html",
    ".zip": "zip",
}


def infer_format_from_url(url: str, current: str = "other") -> str:
    """Fall back to the URL extension when source metadata omits/mangles format."""
    if current and current not in {"other", "", "unknown"}:
        return current
    lowered = (url or "").split("?", 1)[0].split("#", 1)[0].lower()
    for extension, fmt in sorted(URL_FORMAT_MAP.items(), key=lambda kv: -len(kv[0])):
        if lowered.endswith(extension):
            return fmt
    return current or "other"


def infer_resource_type(url: str, text: str = "") -> str:
    """Deterministic type inference from URL/metadata (Stage 1, zero keys)."""
    lowered = (url or "").lower()
    combined = lowered + " " + (text or "").lower()
    # Explicit lookup for the declarative Open Admin Data endpoints.
    if "openadmindata" in lowered:
        if lowered.rstrip("/").endswith(("ro/county.json", "ro/city.json")):
            return "DYNAMIC_FEED"
        return "LIVE_API"
    if lowered.startswith("https://api.") or "api.anaf.ro" in lowered:
        return "LIVE_API"
    if (
        "statistici.insse.ro" in lowered
        or "arcgis.com" in lowered
        or "geoportal" in lowered
    ):
        return "LIVE_API"
    if any(token in lowered for token in ("/api/", "webservices", "rest/v", "openapi")):
        return "LIVE_API"
    if any(token in lowered for token in ("nbrfxrates", "rss", "feed")):
        return "DYNAMIC_FEED"
    if any(token in combined for token in ("xml", "flux", "feed")):
        return "DYNAMIC_FEED"
    if any(
        token in lowered
        for token in (".csv", ".xls", ".xlsx", ".zip", ".pdf", ".jsonld")
    ):
        return "STATIC_DATASET"
    return "STATIC_DATASET"


LEGAL_SUFFIXES = re.compile(
    r"\s*(?:S\.?A\.?|S\.?R\.?L\.?|S\.?C\.?|A\.?N\.?A\.?F\.?|P\.?F\.?|ONG)\s*\.?$",
    re.IGNORECASE,
)


def normalize_institution(raw: str, aliases: dict[str, str] | None = None) -> str:
    value = re.sub(r"\s+", " ", (raw or "").strip())
    value = LEGAL_SUFFIXES.sub("", value).strip(" ,.-")
    if not value:
        return "unknown"
    if aliases:
        slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
        if slug in aliases:
            return aliases[slug]
    return value


def infer_sectors(
    text: str, groups: list[str] | None, tax: dict[str, Any]
) -> tuple[str, list[str]]:
    found: set[str] = set()
    group_map = tax.get("group_to_sector", {})
    for group in groups or []:
        if group in group_map:
            found.add(group_map[group])
    lowered = (text or "").lower()
    for sector, keywords in tax.get("keyword_rules", {}).items():
        if any(keyword.lower() in lowered for keyword in keywords):
            found.add(sector)
    found.discard("")
    if not found:
        return "other", []
    primary = sorted(found)[0]
    secondary = sorted(found - {primary})
    return primary, secondary


def infer_administrative_level(
    text: str, geography: dict[str, Any] | None = None
) -> str:
    lowered = (text or "").lower()
    if any(k in lowered for k in ("municipiu", "primărie", "primarie", "city hall")):
        return "municipality"
    if any(k in lowered for k in ("județ", "judet", "county", "consiliul județean")):
        return "county"
    if any(
        k in lowered for k in ("minister", "agentie", "agenție", "autoritate", "guvern")
    ):
        return "national"
    if geography and any(name in lowered for name in geography.get("names", [])):
        return "county"
    return "other"


def deterministic_enrichment(
    endpoint: dict[str, Any],
    tax: dict[str, Any],
    geography: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the LLM output shape, produced entirely by rules."""
    title = endpoint.get("title", "")
    description = endpoint.get("description", "")
    raw_institution = endpoint.get("institution_raw", "")
    text = " ".join(filter(None, [title, description, raw_institution]))
    primary, secondary = infer_sectors(text, endpoint.get("sector_tags", []), tax)
    institution = normalize_institution(
        raw_institution, tax.get("institution_aliases", {})
    )
    # CKAN org/group mapping is high-trust; keyword-only inference is less so.
    group_hit = any(
        tag in tax.get("group_to_sector", {}) for tag in endpoint.get("sector_tags", [])
    )
    authoritative_institution = bool(raw_institution and institution != "unknown")
    confidence = (
        0.9
        if group_hit or (authoritative_institution and primary != "other")
        else 0.75
        if primary != "other"
        else 0.35
    )
    summary = (description or title or "No description provided.").strip()[:200]
    return {
        "normalized_institution": institution,
        "normalized_institution_en": "",  # filled by declarative registry or Stage 2 LLM
        "primary_domain": primary,
        "secondary_domains": secondary,
        "confidence": confidence,
        "summary": summary,
        "summary_en": "",
        "institution_known": bool(raw_institution and institution != "unknown"),
    }
