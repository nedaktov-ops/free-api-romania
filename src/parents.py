"""Parent Dataset/Service aggregation: one searchable parent, many child endpoints."""

from __future__ import annotations

import re
from typing import Any

from . import config
from .models import content_hash, make_parent_id, new_parent, utcnow
from .storage import dedupe


RO_MONTHS = (
    "ianuarie|februarie|martie|aprilie|mai|iunie|iulie|august|septembrie|octombrie|"
    "noiembrie|decembrie|ian|feb|mar|apr|iun|iul|aug|sep|oct|nov|dec"
)


def series_title(title: str) -> str:
    """Strip file extensions and date stamps so daily/monthly packages share a parent."""
    text = re.sub(r"\s+", " ", (title or "").strip())
    text = re.sub(r"\.(xlsx?|csv|json|pdf|zip|xml)$", "", text, flags=re.IGNORECASE)
    text = re.sub(
        rf"\b\d{{1,2}}\s+(?:{RO_MONTHS})\s+\d{{4}}\b", "", text, flags=re.IGNORECASE
    )
    text = re.sub(rf"\b(?:{RO_MONTHS})\s+\d{{4}}\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\b\d{4}-\d{2}(?:-\d{2})?\b", "", text)
    text = re.sub(r"\b\d{1,2}[-_]\d{1,2}[-_]\d{2,4}\b", "", text)
    text = re.sub(r"\b\d{1,2}\s+\d{4}\b", "", text)
    return re.sub(r"[\s_—–-]+$", "", text).strip()


def parent_key(endpoint: dict[str, Any]) -> str:
    explicit = endpoint.get("parent_id")
    if explicit:
        return str(explicit)
    title = series_title(endpoint.get("title", "")).lower()
    title = re.sub(r"\s+—\s+.*$", "", title)
    institution = (endpoint.get("institution_normalized") or "").lower()
    source = endpoint.get("source_id", "")
    return f"derived:{source}:{institution}:{title[:80]}"


def build_parents(
    endpoints: list[dict[str, Any]], existing: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for endpoint in endpoints:
        groups.setdefault(parent_key(endpoint), []).append(endpoint)

    previous = {p["id"]: p for p in (existing or [])}
    parents: dict[str, dict[str, Any]] = {}
    for key, children in groups.items():
        first = children[0]
        pid = key if re.fullmatch(r"ds_[0-9a-f]{16}", key) else make_parent_id(key)
        for child in children:
            child["parent_id"] = pid
        base = dict(previous.get(pid, {}))
        if not base:
            base = new_parent(
                title_ro=series_title(first.get("title", ""))
                or first.get("title", "Untitled"),
                title_en=first.get("title_en", ""),
                description_ro=first.get("description", ""),
                description_en=first.get("description_en", ""),
                institution_ro=first.get("institution_normalized", ""),
                institution_en=first.get("institution_normalized_en", ""),
                source_id=first.get("source_id", ""),
                domain_tags=sorted(
                    {
                        t
                        for c in children
                        for t in (c.get("domain_tags") or c.get("sector_tags") or [])
                    }
                ),
                resource_types=sorted(
                    {c.get("resource_type", "STATIC_DATASET") for c in children}
                ),
                license=next(
                    (c.get("license") for c in children if c.get("license")), None
                ),
                attribution=next(
                    (c.get("attribution") for c in children if c.get("attribution")), ""
                ),
                county=first.get("county"),
                siruta=first.get("siruta"),
            )
        # Refresh descriptive fields from the newest child data (older parents may
        # have been created before descriptions existed).
        if not base.get("title_ro"):
            base["title_ro"] = series_title(first.get("title", "")) or first.get(
                "title", "Untitled"
            )
        if not base.get("title_en") and first.get("title_en"):
            base["title_en"] = first["title_en"]
        if not base.get("description_ro") and first.get("description"):
            base["description_ro"] = first["description"]
        if not base.get("description_en") and first.get("description_en"):
            base["description_en"] = first["description_en"]
        base["child_count"] = len(children)
        base["domain_tags"] = sorted(
            {
                t
                for c in children
                for t in (c.get("domain_tags") or c.get("sector_tags") or [])
            }
        )
        base["resource_types"] = sorted(
            {c.get("resource_type", "STATIC_DATASET") for c in children}
        )
        statuses = {c.get("status") for c in children}
        base["status"] = (
            "active"
            if "active" in statuses
            else "degraded"
            if "degraded" in statuses
            else "needs_review"
            if any(c.get("review_status") == "needs_review" for c in children)
            else "discovered"
        )
        verified = [c["last_verified"] for c in children if c.get("last_verified")]
        base["last_verified"] = max(verified) if verified else None
        base["last_seen"] = utcnow()
        reviews = [c.get("review_status") for c in children]
        base["review_status"] = (
            "needs_review" if "needs_review" in reviews else "auto_published"
        )
        confidences = [
            c["confidence"] for c in children if c.get("confidence") is not None
        ]
        base["confidence"] = round(min(confidences), 3) if confidences else None
        base["id"] = pid
        base["content_hash"] = content_hash(base)
        parents[pid] = base
    return dedupe(list(parents.values()))
