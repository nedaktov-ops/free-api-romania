"""Deterministic normalization and taxonomy rules. No LLM in this module."""

from __future__ import annotations

import re
from typing import Any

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
    confidence = 0.8 if primary != "other" else 0.35
    summary = (description or title or "No description provided.").strip()[:200]
    return {
        "normalized_institution": institution,
        "primary_domain": primary,
        "secondary_domains": secondary,
        "confidence": confidence,
        "summary": summary,
    }
