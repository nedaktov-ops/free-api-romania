from src import storage
from src.models import new_endpoint


def test_dry_run_writes_nothing(tmp_path):
    path = tmp_path / "catalog.jsonl"
    ep = new_endpoint(url="https://example.org/api", title="x")
    result = storage.write_catalog([ep], dry_run=True, path=path)
    assert result["dry_run"] is True
    assert not path.exists()


def test_write_is_idempotent(tmp_path):
    path = tmp_path / "catalog.jsonl"
    ep = new_endpoint(url="https://example.org/api", title="x")
    first = storage.write_catalog([ep], path=path)
    second = storage.write_catalog([ep], path=path)
    assert first["changed"] is True
    assert second["changed"] is False
    assert len(storage.load_catalog(path)) == 1


def test_lifecycle_updates_can_override_preservation():
    ep = new_endpoint(url="https://example.org/status", title="x", status="discovered")
    updated = dict(ep, status="active", last_verified="2026-12-16T00:00:00Z")
    assert storage.merge_into([ep], [updated])[0]["status"] == "discovered"
    assert (
        storage.merge_into([ep], [updated], preserve_lifecycle=False)[0]["status"]
        == "active"
    )


def test_merge_dedupes_by_id(tmp_path):
    ep = new_endpoint(url="https://example.org/api", title="x")
    merged = storage.merge_into([ep], [ep])
    assert len(storage.dedupe(merged)) == 1
