"""Deterministic endpoint lifecycle state machine. Never hard-deletes."""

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
    failures = int(endpoint.get("consecutive_failures", 0))
    if healthy:
        result["status"] = life["healthy"]
        result["consecutive_failures"] = 0
        result["last_verified"] = now
        if endpoint.get("status") in {"discovered", "pending_review"}:
            result["discovery_method"] = endpoint.get("discovery_method", "discovered")
    else:
        failures += 1
        result["consecutive_failures"] = failures
        if failures >= int(life["k2_quarantine_after_failures"]):
            result["status"] = "quarantined"
        elif failures >= int(life["k1_degraded_after_failures"]):
            result["status"] = "degraded"
    result["content_hash"] = content_hash(result)
    return result


def archive_if_grace_expired(
    endpoint: dict[str, Any], cfg: dict[str, Any], *, now: str | None = None
) -> dict[str, Any]:
    """Archive only after grace period AND only when hard-delete is forbidden."""
    life = cfg["lifecycle"]
    if life.get("hard_delete_allowed") is True:
        raise RuntimeError("hard_delete_allowed must be false")
    if endpoint.get("status") != "quarantined":
        return endpoint
    last = _parse(endpoint.get("last_verified") or endpoint.get("last_seen"))
    now_dt = _parse(now or utcnow())
    if last is None or now_dt is None:
        return endpoint
    grace = timedelta(days=int(life["grace_period_days"]))
    if now_dt - last >= grace:
        result = dict(endpoint)
        result["status"] = "archived"
        result["provenance"] = dict(result.get("provenance", {}))
        result["provenance"]["archived_at"] = now
        result["content_hash"] = content_hash(result)
        return result
    return endpoint


def is_publicly_listed(endpoint: dict[str, Any]) -> bool:
    return endpoint.get("status") in {"active", "degraded"}
