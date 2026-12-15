from src import config
from src.health import check_circuit_breaker
from src.lifecycle import archive_if_grace_expired, transition
from src.models import new_endpoint

CFG = config.thresholds()


def test_transitions_and_recovery():
    ep = new_endpoint(url="https://example.org/api", title="x", status="active")
    for _ in range(CFG["lifecycle"]["k1_degraded_after_failures"]):
        ep = transition(ep, False, CFG)
    assert ep["status"] == "degraded"
    for _ in range(
        CFG["lifecycle"]["k2_quarantine_after_failures"]
        - CFG["lifecycle"]["k1_degraded_after_failures"]
    ):
        ep = transition(ep, False, CFG)
    assert ep["status"] == "quarantined"
    ep = transition(ep, True, CFG)
    assert ep["status"] == "active"
    assert ep["consecutive_failures"] == 0


def test_archive_requires_grace_and_never_hard_deletes():
    ep = new_endpoint(url="https://example.org/api", title="x", status="quarantined")
    ep["last_verified"] = "2026-01-01T00:00:00Z"
    unchanged = archive_if_grace_expired(ep, CFG, now="2026-01-05T00:00:00Z")
    assert unchanged["status"] == "quarantined"
    archived = archive_if_grace_expired(ep, CFG, now="2026-03-01T00:00:00Z")
    assert archived["status"] == "archived"
    assert CFG["lifecycle"]["hard_delete_allowed"] is False


def test_circuit_breaker_trips_on_mass_failure():
    results = [{"healthy": True, "skip": False} for _ in range(85)]
    results += [{"healthy": False, "skip": False} for _ in range(15)]
    results += [{"healthy": True, "skip": False}]
    decision = check_circuit_breaker(100, results)
    # 15 dead / 100 active = 15%, not strictly > 15%; add one more dead.
    assert decision["tripped"] is False
    results.append({"healthy": False, "skip": False})
    decision = check_circuit_breaker(100, results)
    assert decision["tripped"] is True


def test_rate_limited_probe_is_not_a_failure():
    from src.health import apply_probe

    ep = new_endpoint(url="https://example.org/api", title="x", status="active")
    result = {
        "healthy": None,
        "skip": True,
        "status_code": 429,
        "latency_ms": None,
        "reason": "rate_limited",
    }
    assert apply_probe(ep, result) == ep
