import json

from src import backup


def _make_repo(tmp_path):
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "schemas").mkdir(exist_ok=True)
    (tmp_path / "prompts").mkdir(exist_ok=True)
    (tmp_path / "backups").mkdir(exist_ok=True)
    (tmp_path / "data" / "catalog.jsonl").write_text(
        '{"id":"ep_1"}\n', encoding="utf-8"
    )
    (tmp_path / "config" / "sources.yaml").write_text("sources: {}\n", encoding="utf-8")
    (tmp_path / "schemas" / "s.json").write_text(
        '{"type":"object"}\n', encoding="utf-8"
    )
    (tmp_path / "prompts" / "categorize_v1.md").write_text(
        "v1 prompt\n", encoding="utf-8"
    )
    return tmp_path


def test_snapshot_restore_roundtrip(tmp_path):
    repo = _make_repo(tmp_path)
    result = backup.snapshot("pre-ingest", repo_root=repo)
    from pathlib import Path

    backup_dir = Path(result["path"])
    assert backup.verify(backup_dir, repo_root=repo)["ok"]
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["verified"] is True
    assert manifest["source_counts"]["catalog_records"] == 1

    # Mutate then restore.
    (repo / "data" / "catalog.jsonl").write_text(
        '{"id":"ep_corrupt"}\n', encoding="utf-8"
    )
    restore = backup.restore(backup_dir, repo_root=repo)
    assert "data/catalog.jsonl" in restore["restored"]
    assert (repo / "data" / "catalog.jsonl").read_text(
        encoding="utf-8"
    ) == '{"id":"ep_1"}\n'


def test_verify_detects_checksum_mismatch(tmp_path):
    repo = _make_repo(tmp_path)
    from pathlib import Path

    result = backup.snapshot("stage", repo_root=repo)
    backup_dir = Path(result["path"])
    (backup_dir / "data" / "catalog.jsonl").write_text(
        '{"id":"tampered"}\n', encoding="utf-8"
    )
    check = backup.verify(backup_dir, repo_root=repo)
    assert check["ok"] is False
    assert any("checksum mismatch" in e for e in check["errors"])


def test_prune_keeps_newest_and_one_per_week(tmp_path):
    repo = _make_repo(tmp_path)
    for day in range(1, 9):
        name = f"202612{day:02d}T000000Z_stage"
        d = repo / "backups" / name
        d.mkdir()
        (d / "manifest.json").write_text("{}", encoding="utf-8")
    result = backup.prune(repo_root=repo, keep_daily=2, keep_weekly=1)
    assert len(result["kept"]) == 3
    assert all((repo / "backups" / name).exists() for name in result["kept"])
