"""Timestamped, checksum-verified snapshot/restore with retention."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .logging_utils import info, warn

MANIFEST = "manifest.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_commit(repo_root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return result.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _candidate_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    catalog = repo_root / "data" / "catalog.jsonl"
    if catalog.exists():
        files.append(catalog)
    for folder in ("config", "prompts", "schemas"):
        base = repo_root / folder
        if base.is_dir():
            files.extend(sorted(p for p in base.rglob("*") if p.is_file()))
    return files


def snapshot(
    stage: str, *, repo_root: Path | None = None, dry_run: bool = False
) -> dict[str, Any]:
    repo_root = repo_root or config.ROOT
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = repo_root / "backups" / f"{ts}_{stage}"
    files = _candidate_files(repo_root)
    checksums = {str(p.relative_to(repo_root)): _sha256(p) for p in files}
    manifest = {
        "created_at": ts + "Z" if not ts.endswith("Z") else ts,
        "stage": stage,
        "git_commit": _git_commit(repo_root),
        "source_counts": {"catalog_records": _count_catalog(repo_root)},
        "checksums": checksums,
        "verified": False,
    }
    if dry_run:
        return {
            "path": str(dest),
            "dry_run": True,
            "files": list(checksums),
            "manifest": manifest,
        }
    dest.mkdir(parents=True, exist_ok=False)
    for path in files:
        rel = path.relative_to(repo_root)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    (dest / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    result = verify(dest, repo_root=repo_root)
    if not result["ok"]:
        raise RuntimeError(f"snapshot verification failed: {result['errors']}")
    manifest["verified"] = True
    (dest / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    info("backup_snapshot", path=str(dest), files=len(checksums), verified=True)
    return {
        "path": str(dest),
        "dry_run": False,
        "files": list(checksums),
        "manifest": manifest,
    }


def _count_catalog(repo_root: Path) -> int:
    path = repo_root / "data" / "catalog.jsonl"
    if not path.exists():
        return 0
    return sum(
        1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    )


def verify(backup_dir: Path, *, repo_root: Path | None = None) -> dict[str, Any]:
    repo_root = repo_root or config.ROOT
    backup_dir = Path(backup_dir)
    errors: list[str] = []
    manifest_path = backup_dir / MANIFEST
    if not manifest_path.exists():
        return {"ok": False, "errors": ["manifest missing"], "checked": 0}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"ok": False, "errors": [f"manifest invalid: {exc}"], "checked": 0}
    checksums = manifest.get("checksums", {})
    if not checksums:
        errors.append("manifest has no checksums")
    for rel, expected in checksums.items():
        path = backup_dir / rel
        if not path.exists():
            errors.append(f"missing file: {rel}")
            continue
        if path.stat().st_size == 0:
            errors.append(f"empty file: {rel}")
            continue
        if _sha256(path) != expected:
            errors.append(f"checksum mismatch: {rel}")
    catalog = backup_dir / "data" / "catalog.jsonl"
    if catalog.exists():
        for lineno, line in enumerate(
            catalog.read_text(encoding="utf-8").splitlines(), 1
        ):
            if not line.strip():
                continue
            try:
                json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append(f"invalid JSONL line {lineno}: {exc}")
                break
    info("backup_verify", path=str(backup_dir), ok=not errors, checked=len(checksums))
    return {"ok": not errors, "errors": errors, "checked": len(checksums)}


def restore(
    backup_dir: Path,
    *,
    repo_root: Path | None = None,
    dry_run: bool = False,
    verify_first: bool = True,
) -> dict[str, Any]:
    repo_root = repo_root or config.ROOT
    backup_dir = Path(backup_dir)
    if verify_first:
        result = verify(backup_dir, repo_root=repo_root)
        if not result["ok"]:
            raise RuntimeError(
                f"refusing to restore unverified backup: {result['errors']}"
            )
    manifest = json.loads((backup_dir / MANIFEST).read_text(encoding="utf-8"))
    restored = list(manifest.get("checksums", {}))
    if not dry_run:
        for rel in restored:
            src = backup_dir / rel
            dest = repo_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        info("backup_restore", path=str(backup_dir), restored=len(restored))
    else:
        info("backup_restore_dry", path=str(backup_dir), restored=len(restored))
    return {"restored": restored, "dry_run": dry_run}


def compress(backup_dir: Path) -> str:
    """Compress a verified snapshot into a portable .tar.gz archive."""
    backup_dir = Path(backup_dir)
    archive = backup_dir.with_suffix(".tar.gz")
    import tarfile

    with tarfile.open(archive, "w:gz") as tar:
        tar.add(backup_dir, arcname=backup_dir.name)
    info("backup_compressed", path=str(archive))
    return str(archive)


def prune(
    *,
    repo_root: Path | None = None,
    keep_daily: int | None = None,
    keep_weekly: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    cfg = config.thresholds()["backups"]
    keep_daily = keep_daily if keep_daily is not None else cfg["keep_daily"]
    keep_weekly = keep_weekly if keep_weekly is not None else cfg["keep_weekly"]
    repo_root = repo_root or config.ROOT
    backup_root = repo_root / "backups"
    dirs = (
        sorted(
            (
                p
                for p in backup_root.iterdir()
                if p.is_dir() and (p / MANIFEST).exists()
            ),
            key=lambda p: p.name,
        )
        if backup_root.exists()
        else []
    )
    keep = set(dirs[-keep_daily:]) if keep_daily else set()
    weeks: dict[str, Path] = {}
    for path in reversed(dirs[:-keep_daily] if keep_daily else dirs):
        week = path.name[:8]
        try:
            week = datetime.strptime(path.name[:8], "%Y%m%d").strftime("%G-W%V")
        except ValueError:
            pass
        if (
            week not in weeks
            and len([p for p in keep if p.name[:8] == path.name[:8]]) < 1
        ):
            weeks[week] = path
    for path in list(weeks.values())[-keep_weekly:]:
        keep.add(path)
    removed = []
    for path in dirs:
        if path not in keep:
            if not dry_run:
                shutil.rmtree(path)
            removed.append(path.name)
    info("backup_prune", kept=len(keep), removed=len(removed), dry_run=dry_run)
    return {"kept": [p.name for p in keep], "removed": removed}
