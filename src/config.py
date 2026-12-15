"""Config and environment access. One config truth: config/*.yaml + env names only."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
BACKUP_DIR = ROOT / "backups"
QUARANTINE_DIR = ROOT / "quarantine"
CATALOG_PATH = DATA_DIR / "catalog.jsonl"
INDEX_PATH = DATA_DIR / "search_index.json"
CACHE_PATH = DATA_DIR / "enrichment_cache.jsonl"


def load_yaml(name: str) -> dict[str, Any]:
    path = CONFIG_DIR / f"{name}.yaml"
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a mapping")
    return data


def sources() -> dict[str, Any]:
    return load_yaml("sources")["sources"]


def taxonomy() -> dict[str, Any]:
    return load_yaml("taxonomy")


def thresholds() -> dict[str, Any]:
    return load_yaml("thresholds")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def pipeline_mode() -> str:
    return env("PIPELINE_MODE", "run").strip().lower()


def is_paused() -> bool:
    return pipeline_mode() == "paused"


def require_writable(mode: str) -> None:
    """Fail closed: never write when dry-run or paused."""
    if mode == "dry-run":
        raise PermissionError("dry-run mode: writes are forbidden")
    if is_paused():
        raise PermissionError("PIPELINE_MODE=PAUSED: writers are halted")


def int_env(name: str, default: int) -> int:
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default
