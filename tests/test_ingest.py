from src.http_client import FakeClient
from src.ingest import datagovro, openadmindata
from src.models import is_valid, validate
from src.storage import dedupe


def test_fetch_packages_pagination_and_limit(datagovro_payload):
    url = "https://data.gov.ro/api/3/action/package_search"
    client = FakeClient({url: datagovro_payload})
    limited = datagovro.fetch_packages(client, limit=1)
    assert len(limited) == 1
    all_packages = datagovro.fetch_packages(client)
    assert len(all_packages) == 2


def test_to_endpoints_maps_fields_and_preserves_diacritics(datagovro_payload):
    client = FakeClient(
        {
            "https://data.gov.ro/api/3/action/organization_list": {
                "result": [
                    {
                        "name": "departamentul-pentru-lupta-antifrauda",
                        "title": "Departamentul pentru Lupta Antifraudă",
                    }
                ]
            }
        }
    )
    organizations = datagovro.fetch_organizations(client)
    endpoints = datagovro.to_endpoints(
        datagovro_payload["result"]["results"], "run-1", organizations
    )
    assert len(endpoints) == 3
    assert all(is_valid(e) for e in endpoints), [validate(e) for e in endpoints]
    assert any("Lupta Antifraudă" in e["institution_raw"] for e in endpoints)
    formats = {e["format"] for e in endpoints}
    assert {"xlsx", "json", "csv"} <= formats
    assert all(e["source_id"] == "data.gov.ro" for e in endpoints)


def test_rerun_produces_no_duplicate_explosion(datagovro_payload):
    first = datagovro.to_endpoints(datagovro_payload["result"]["results"], "run-1")
    second = datagovro.to_endpoints(datagovro_payload["result"]["results"], "run-2")
    assert [e["id"] for e in first] == [e["id"] for e in second]
    assert len(dedupe(first + second)) == len(first)


def test_openadmindata_endpoints_are_catalog_entries():
    endpoints = openadmindata.to_endpoints(FakeClient({}), "run-1")
    assert len(endpoints) == 4
    assert all(e["protocol"] == "static_json" for e in endpoints)
    assert all(e["auth_required"] is False for e in endpoints)
    assert all(is_valid(e) for e in endpoints), [validate(e) for e in endpoints]
