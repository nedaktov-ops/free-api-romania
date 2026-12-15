"""Health probing and anomaly circuit breaker."""

from __future__ import annotations

from typing import Any

from . import config
from .logging_utils import warn


def probe(client: Any, endpoint: dict[str, Any]) -> dict[str, Any]:
    """Return a probe result. 429 is a SKIP, never a failure."""
    url = endpoint["canonical_url"]
    try:
        code, latency = client.head(url)
    except Exception as exc:
        return {
            "healthy": False,
            "skip": False,
            "status_code": None,
            "latency_ms": None,
            "reason": f"transport_error: {type(exc).__name__}",
        }
    if code == 429:
        return {
            "healthy": None,
            "skip": True,
            "status_code": 429,
            "latency_ms": latency,
            "reason": "rate_limited",
        }
    healthy = 200 <= code < 400
    return {
        "healthy": healthy,
        "skip": False,
        "status_code": code,
        "latency_ms": latency,
        "reason": "ok" if healthy else f"http_{code}",
    }


def apply_probe(endpoint: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    from .lifecycle import transition

    cfg = config.thresholds()
    if result["skip"]:
        return endpoint
    updated = transition(endpoint, bool(result["healthy"]), cfg)
    latency = dict(updated.get("latency_ms", {}))
    if result["latency_ms"] is not None:
        previous = latency.get("p50")
        latency["last"] = round(float(result["latency_ms"]), 2)
        latency["p50"] = (
            round(float(result["latency_ms"]), 2) if previous is None else previous
        )
    updated["latency_ms"] = latency
    from .models import content_hash

    updated["content_hash"] = content_hash(updated)
    return updated


def check_circuit_breaker(
    active_count: int,
    results: list[dict[str, Any]],
    schema_error_count: int = 0,
    malformed_llm_count: int = 0,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = cfg or config.thresholds()
    cb = cfg["circuit_breaker"]
    evaluated = [r for r in results if not r.get("skip")]
    newly_dead = sum(1 for r in evaluated if r.get("healthy") is False)
    death_ratio = newly_dead / active_count if active_count else 0.0
    schema_ratio = schema_error_count / len(results) if results else 0.0
    malformed_ratio = malformed_llm_count / len(results) if results else 0.0
    reasons: list[str] = []
    if death_ratio > float(cb["max_mass_failure_ratio"]):
        reasons.append(f"mass_failure={death_ratio:.2%}")
    if schema_ratio > float(cb["max_schema_error_ratio"]):
        reasons.append(f"schema_errors={schema_ratio:.2%}")
    if malformed_ratio > float(cb["max_malformed_llm_ratio"]):
        reasons.append(f"malformed_llm={malformed_ratio:.2%}")
    tripped = bool(reasons)
    if tripped:
        warn("circuit_breaker_tripped", reasons=reasons, action=cb["on_trip"])
    return {"tripped": tripped, "reasons": reasons, "death_ratio": death_ratio}
