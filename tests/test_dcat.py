from src.http_client import FakeClient
from src.ingest import datagovro_dcat
from src.models import is_valid, validate


def test_fetch_pages_reads_graph_and_stops_without_next(datagovro_dcat_payload):
    url = "https://data.gov.ro/catalog.jsonld"
    client = FakeClient({url: datagovro_dcat_payload})
    nodes = datagovro_dcat.fetch_pages(client)
    assert len(nodes) == 4
    assert [call[0] for call in client.calls] == [url]


def test_dcat_to_endpoints(datagovro_dcat_payload):
    endpoints = datagovro_dcat.to_endpoints(
        datagovro_dcat_payload["@graph"], "run-dcat"
    )
    assert len(endpoints) == 2
    assert all(is_valid(e) for e in endpoints), [validate(e) for e in endpoints]
    assert all(e["source_id"] == "data.gov.ro" for e in endpoints)
    assert any("Sănătății" in e["institution_raw"] for e in endpoints)
    assert {e["format"] for e in endpoints} == {"csv", "json"}
    assert any(e["protocol"] == "download" for e in endpoints)
    assert "healthcare" in {s for e in endpoints for s in e["sector_tags"]}
