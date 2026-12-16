"""Deterministic lifecycle state machine. Never hard-deletes metadata.

Decision 2026-12-16: degrade after K1 failures, hide from default search (quarantined)
after 7 days of degradation, archive only after 45 further days, with a backup.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .models import content_hash, utcnow


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _days_since(value: str | None, now: datetime) -> float:
    parsed = _parse(value)
    return (now - parsed).total_seconds() / 86400 if parsed else 0.0


def transition(
    endpoint: dict[str, Any],
    healthy: bool,
    cfg: dict[str, Any],
    *,
    now: str | None = None,
) -> dict[str, Any]:
    now = now or utcnow()
    life = cfg["lifecycle"]
    result = dict(endpoint)
    provenance = dict(result.get("provenance", {}))
    failures = int(endpoint.get("consecutive_failures", 0))
    current = datetime.now(timezone.utc)
    if _parse(now):
        current = _parse(now)  # type: ignore[assignment]

    if healthy:
        result["status"] = life["healthy"]
        result["consecutive_failures"] = 0
        result["last_verified"] = now
        provenance.pop("degraded_since", None)
        provenance.pop("quarantined_since", None)
    else:
        failures += 1
        result["consecutive_failures"] = failures
        if failures >= int(life["k1_degraded_after_failures"]):
            if result["status"] not in ("degraded", "quarantined", "archived"):
                provenance["degraded_since"] = now
            result["status"] = "degraded"
            days = _days_since(provenance.get("degraded_since"), current)
            if days >= int(life["k2_quarantine_after_days"]):
                provenance.setdefault("quarantined_since", now)
                result["status"] = "quarantined"
    result["provenance"] = provenance
    result["content_hash"] = content_hash(result)
    return result


def archive_if_grace_expired(
    endpoint: dict[str, Any], cfg: dict[str, Any], *, now: str | None = None
) -> dict[str, Any]:
    life = cfg["lifecycle"]
    if life.get("hard_delete_allowed") is True:
        raise RuntimeError("hard_delete_allowed must be false")
    if endpoint.get("status") != "quarantined":
        return endpoint
    now_dt = _parse(now or utcnow()) or datetime.now(timezone.utc)
    since = endpoint.get("provenance", {}).get("quarantined_since")
    if not since or _days_since(since, now_dt) < int(life["k3_archive_after_days"]):
        return endpoint
    result = dict(endpoint)
    result["status"] = "archived"
    result["provenance"] = dict(result.get("provenance", {}))
    result["provenance"]["archived_at"] = now
    result["content_hash"] = content_hash(result)
    return result


def is_publicly_listed(endpoint: dict[str, Any]) -> bool:
    """Default search shows live APIs/feeds that are active, slow or degraded."""
    if endpoint.get("status") not in {"active", "degraded"}:
        return False
    return endpoint.get("health_status") not in {
        "quarantined",
        "archived",
        "geo_or_waf_blocked",
    }
