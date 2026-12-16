from src import config, health, publish, sources
from src.models import new_endpoint
from src.parents import build_parents

MANDATORY = {"anaf", "bnr", "insse-tempo", "ancpi-eterra", "seap-sicap"}


def test_declarative_registry_seeds_mandatory_sources():
    registry = sources.load_registry()
    assert MANDATORY <= set(registry)
    assert registry["bnr"]["verification"] == "VERIFIED"
    assert registry["bnr"]["enabled"] is True
    assert registry["anaf"]["endpoints"][0]["http_method"] == "POST"
    assert registry["anaf"]["endpoints"][1]["auth_required"] == "oauth2_certificate"
    assert registry["data.gov.ro"]["enabled"] is True
    assert registry["openadmindata"]["kind"] == "static_json"


def test_waf_block_is_a_skip_not_a_failure():
    class ProbeClient:
        def probe(self, url):
            return {
                "code": 403,
                "latency_ms": None,
                "mode": "head",
                "classification": "geo_or_waf_blocked",
                "reason": "http_403",
                "skip": True,
            }

    ep = new_endpoint(url="https://example.org/blocked", title="x")
    result = health.probe(ProbeClient(), ep)
    assert result["skip"] is True
    assert result["classification"] == "geo_or_waf_blocked"
    updated = health.apply_probe(ep, result)
    assert updated["consecutive_failures"] == 0
    assert updated["health_status"] == "geo_or_waf_blocked"


def test_get_range_fallback_is_recorded():
    class ProbeClient:
        def probe(self, url):
            return {
                "code": 200,
                "latency_ms": 40.0,
                "mode": "get_range",
                "classification": "healthy",
                "reason": "http_200",
                "skip": False,
            }

    ep = new_endpoint(url="https://example.org/range", title="x")
    updated = health.apply_probe(ep, health.probe(ProbeClient(), ep))
    assert updated["probe_mode"] == "get_range"
    assert updated["health_status"] == "healthy"


def test_parent_aggregation_groups_children():
    a = new_endpoint(
        url="https://example.org/a", title="Dataset", parent_id="ds_parent"
    )
    b = new_endpoint(
        url="https://example.org/b",
        title="Dataset extra",
        parent_id="ds_parent",
        resource_type="LIVE_API",
    )
    built = build_parents([a, b])
    assert len(built) == 1
    assert built[0]["id"].startswith("ds_")
    assert built[0]["child_count"] == 2
    assert set(built[0]["resource_types"]) == {"STATIC_DATASET", "LIVE_API"}


def test_format_inferred_from_url_extension():
    from src.normalize import infer_format_from_url

    assert infer_format_from_url("https://curs.bnr.ro/nbrfxrates10days.xml") == "xml"
    assert infer_format_from_url("https://curs.bnr.ro/xsd/nbrfxrates.xsd") == "xsd"
    assert infer_format_from_url("https://x.ro/a.geojson") == "geojson"
    assert infer_format_from_url("https://x.ro/a.csv", "other") == "csv"
    assert infer_format_from_url("https://x.ro/a.csv", "json") == "json"  # source wins


def test_bnr_seeded_descriptions_present():
    from src.sources import load_registry, seed_endpoints

    bnr = load_registry()["bnr"]
    rows = seed_endpoints(bnr)
    assert len(rows) == 3
    assert all(r.get("description_ro") and r.get("description_en") for r in rows)


def test_date_stamped_packages_collapse_into_one_series():
    from src.parents import series_title

    a = new_endpoint(
        url="https://example.org/a.xls",
        title="Plati PNRR 10 noiembrie 2026.xls",
        institution_raw="MFP",
        institution_normalized="MFP",
        source_id="data.gov.ro",
    )
    b = new_endpoint(
        url="https://example.org/b.xls",
        title="Plati PNRR 11 noiembrie 2026.xls",
        institution_raw="MFP",
        institution_normalized="MFP",
        source_id="data.gov.ro",
    )
    assert series_title(a["title"]) == series_title(b["title"])
    built = build_parents([a, b])
    assert len(built) == 1
    assert built[0]["child_count"] == 2
    assert "noiembrie" not in built[0]["title_ro"].lower()


def test_publish_outputs_are_dry_run_capable():
    parent = build_parents(
        [
            new_endpoint(
                url="https://example.org/api", title="API", resource_type="LIVE_API"
            )
        ]
    )[0]
    child = new_endpoint(
        url="https://example.org/api", title="API", resource_type="LIVE_API"
    )
    result = publish.build_outputs([parent], [child], dry_run=True)
    assert result["meta"]["live_endpoints"] == 1
    assert all(size > 0 for size in result["sizes"].values())
