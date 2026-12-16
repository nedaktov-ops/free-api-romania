from src import config
from src.health import apply_probe, check_circuit_breaker
from src.lifecycle import archive_if_grace_expired, transition
from src.models import new_endpoint

CFG = config.thresholds()


def test_degrade_quarantine_and_recovery():
    ep = new_endpoint(url="https://example.org/api", title="x", status="active")
    day1 = "2026-01-01T00:00:00Z"
    for _ in range(CFG["lifecycle"]["k1_degraded_after_failures"]):
        ep = transition(ep, False, CFG, now=day1)
    assert ep["status"] == "degraded"
    assert ep["provenance"]["degraded_since"] == day1
    # 7 days later: hidden from default search.
    ep = transition(ep, False, CFG, now="2026-01-08T00:00:00Z")
    assert ep["status"] == "quarantined"
    ep = transition(ep, True, CFG, now="2026-01-09T00:00:00Z")
    assert ep["status"] == "active"
    assert ep["consecutive_failures"] == 0


def test_archive_requires_45_days_and_never_hard_deletes():
    ep = new_endpoint(url="https://example.org/api", title="x", status="quarantined")
    ep["provenance"]["quarantined_since"] = "2026-01-01T00:00:00Z"
    assert (
        archive_if_grace_expired(ep, CFG, now="2026-02-01T00:00:00Z")["status"]
        == "quarantined"
    )
    archived = archive_if_grace_expired(ep, CFG, now="2026-03-01T00:00:00Z")
    assert archived["status"] == "archived"
    assert CFG["lifecycle"]["hard_delete_allowed"] is False


def test_circuit_breaker_trips_on_mass_failure_and_mass_mutation():
    results = [{"healthy": True, "skip": False} for _ in range(85)]
    results += [{"healthy": False, "skip": False} for _ in range(16)]
    assert check_circuit_breaker(100, results)["tripped"] is True
    ok = [{"healthy": True, "skip": False} for _ in range(100)]
    assert (
        check_circuit_breaker(100, ok, prior_count=100, mutated_count=11)["tripped"]
        is True
    )
    assert (
        check_circuit_breaker(100, ok, prior_count=100, mutated_count=5)["tripped"]
        is False
    )


def test_waf_block_does_not_increment_failure():
    ep = new_endpoint(url="https://example.org/api", title="x", status="active")
    result = {
        "healthy": None,
        "skip": True,
        "status_code": 403,
        "latency_ms": None,
        "reason": "http_403",
        "classification": "geo_or_waf_blocked",
        "mode": "head",
    }
    updated = apply_probe(ep, result)
    assert updated["consecutive_failures"] == 0
    assert updated["health_status"] == "geo_or_waf_blocked"
    assert updated["blocked_reason"] == "http_403"


def test_slow_badge_over_3s():
    ep = new_endpoint(url="https://example.org/slow", title="x", status="active")
    result = {
        "healthy": True,
        "skip": False,
        "status_code": 200,
        "latency_ms": 4200,
        "reason": "ok",
        "classification": "healthy",
        "mode": "head",
    }
    updated = apply_probe(ep, result)
    assert updated["health_status"] == "slow"
    assert updated["latency_ms"]["p95"] >= 4200
