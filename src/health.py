"""Health probing (HEAD -> GET Range fallback) and anomaly circuit breaker.

403/429/timeout are classified geo_or_waf_blocked and never count as failures, so a
US runner IP cannot falsely archive a Romania-only endpoint.
"""

from __future__ import annotations

from typing import Any

from . import config
from .logging_utils import warn
from .models import content_hash

SLOW_MS = 3000


def probe(client: Any, endpoint: dict[str, Any]) -> dict[str, Any]:
    # docs_or_status endpoints probe an allowed documentation/status URL instead
    # of an anonymous GET that is WAF-blocked or requires authentication.
    url = endpoint.get("probe_url") or endpoint["canonical_url"]
    if hasattr(client, "probe"):
        raw = client.probe(url)
        return {
            "healthy": raw["classification"] == "healthy",
            "skip": bool(raw.get("skip")),
            "status_code": raw.get("code"),
            "latency_ms": raw.get("latency_ms"),
            "reason": raw.get("reason", ""),
            "classification": raw.get("classification", "unknown"),
            "mode": (
                endpoint.get("probe_mode")
                if endpoint.get("probe_mode") == "docs_or_status"
                else raw.get("mode", "head")
            ),
        }
    # Offline/test client fallback.
    try:
        code, latency = client.head(url)
    except Exception as exc:
        return {
            "healthy": False,
            "skip": False,
            "status_code": None,
            "latency_ms": None,
            "reason": f"transport_error: {type(exc).__name__}",
            "classification": "dead",
            "mode": "head",
        }
    if code == 429:
        return {
            "healthy": None,
            "skip": True,
            "status_code": 429,
            "latency_ms": latency,
            "reason": "rate_limited",
            "classification": "geo_or_waf_blocked",
            "mode": "head",
        }
    healthy = 200 <= code < 400
    return {
        "healthy": healthy,
        "skip": False,
        "status_code": code,
        "latency_ms": latency,
        "reason": "ok" if healthy else f"http_{code}",
        "classification": "healthy" if healthy else "dead",
        "mode": "head",
    }


def apply_probe(endpoint: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    from .lifecycle import transition

    cfg = config.thresholds()
    updated = dict(endpoint)
    updated["probe_mode"] = result.get("mode", "head")
    if result["skip"] or result.get("classification") == "geo_or_waf_blocked":
        updated["health_status"] = "geo_or_waf_blocked"
        updated["blocked_reason"] = result.get("reason")
        updated["content_hash"] = content_hash(updated)
        return updated  # never increments failures
    updated["blocked_reason"] = None
    updated = transition(updated, bool(result["healthy"]), cfg)
    latency = dict(updated.get("latency_ms", {}))
    if result.get("latency_ms") is not None:
        last = round(float(result["latency_ms"]), 2)
        previous_p95 = latency.get("p95") or 0.0
        latency["last"] = last
        latency["p95"] = round(max(float(previous_p95), last), 2)
        latency["p50"] = (
            round(last, 2) if latency.get("p50") is None else latency["p50"]
        )
    updated["latency_ms"] = latency
    if result["healthy"]:
        updated["health_status"] = (
            "slow" if (latency.get("p95") or 0) > SLOW_MS else "healthy"
        )
    else:
        updated["health_status"] = updated["status"]
    updated["content_hash"] = content_hash(updated)
    return updated


def check_circuit_breaker(
    active_count: int,
    results: list[dict[str, Any]],
    prior_count: int = 0,
    mutated_count: int = 0,
    schema_error_count: int = 0,
    malformed_llm_count: int = 0,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = cfg or config.thresholds()
    cb = cfg["circuit_breaker"]
    evaluated = [r for r in results if not r.get("skip")]
    newly_dead = sum(1 for r in evaluated if r.get("healthy") is False)
    death_ratio = newly_dead / active_count if active_count else 0.0
    mutation_ratio = mutated_count / prior_count if prior_count else 0.0
    schema_ratio = schema_error_count / len(results) if results else 0.0
    malformed_ratio = malformed_llm_count / len(results) if results else 0.0
    reasons: list[str] = []
    if death_ratio > float(cb.get("max_mass_failure_ratio", 0.15)):
        reasons.append(f"mass_failure={death_ratio:.2%}")
    if mutation_ratio > float(cb.get("max_mutation_ratio", 0.10)):
        reasons.append(f"mass_mutation={mutation_ratio:.2%}")
    if schema_ratio > float(cb["max_schema_error_ratio"]):
        reasons.append(f"schema_errors={schema_ratio:.2%}")
    if malformed_ratio > float(cb["max_malformed_llm_ratio"]):
        reasons.append(f"malformed_llm={malformed_ratio:.2%}")
    tripped = bool(reasons)
    if tripped:
        warn("circuit_breaker_tripped", reasons=reasons, action=cb["on_trip"])
    return {
        "tripped": tripped,
        "reasons": reasons,
        "death_ratio": death_ratio,
        "mutation_ratio": mutation_ratio,
    }
