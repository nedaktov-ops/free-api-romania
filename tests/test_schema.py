from src import models


def test_new_endpoint_is_schema_valid():
    ep = models.new_endpoint(
        url="https://data.gov.ro/api/3/action/package_show?id=buget-dlaf",
        title="Buget DLAF",
        institution_raw="Departamentul pentru Lupta Antifraudă",
        source_id="data.gov.ro",
    )
    assert models.is_valid(ep), models.validate(ep)
    assert ep["id"].startswith("ep_")
    assert len(ep["content_hash"]) == 64


def test_invalid_id_is_rejected():
    ep = models.new_endpoint(url="https://example.org/api", title="x")
    ep["id"] = "not-an-id"
    assert not models.is_valid(ep)


def test_content_hash_is_stable_and_changes_with_data():
    ep = models.new_endpoint(url="https://example.org/api", title="x")
    first = models.content_hash(ep)
    assert first == models.content_hash(ep)
    ep["title"] = "y"
    assert models.content_hash(ep) != first


def test_merge_preserves_curated_fields():
    existing = models.new_endpoint(url="https://example.org/api", title="Curated title")
    existing["provenance"]["curated_override_fields"] = ["title", "description"]
    incoming = models.new_endpoint(
        url="https://example.org/api", title="Ingested title"
    )
    merged = models.merge_preserving_curated(existing, incoming)
    assert merged["title"] == "Curated title"
    assert models.is_valid(merged), models.validate(merged)
