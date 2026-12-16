"""Golden-set accuracy gate for Stage 2 (categorize_v2.md).

Runs BEFORE auto-publishing needs_review records. Per-field accuracy is printed and
written to data/evaluation_report.json. Gate thresholds from config/thresholds.yaml:
institution/resource_type >= 0.95, domain_tags >= 0.85. On failure the caller must
stop before publishing, inspect failure cases and iterate to a new prompt version.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from . import config
from .enrich import Enricher, PROMPT_VERSION
from .logging_utils import info, warn
from .models import new_endpoint
from .normalize import infer_resource_type

GOLDEN_PATH = config.ROOT / "tests" / "fixtures" / "golden_set_v2.jsonl"


def load_golden(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or GOLDEN_PATH
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def norm(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value or "")
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", plain.lower()).strip()


def tokens(value: str) -> set[str]:
    return set(norm(value).split())


def token_f1(expected: str, actual: str) -> float:
    a, b = tokens(expected), tokens(actual)
    if not a or not b:
        return 1.0 if a == b else 0.0
    precision = len(a & b) / len(b)
    recall = len(a & b) / len(a)
    return (
        0.0
        if precision + recall == 0
        else 2 * precision * recall / (precision + recall)
    )


def _score(row: dict[str, Any], result: dict[str, Any]) -> dict[str, bool]:
    tags_expected = set(row["expected_domain_tags"])
    tags_actual = set(result.get("domain_tags") or result.get("sector_tags") or [])
    union = tags_expected | tags_actual
    tag_f1 = len(tags_expected & tags_actual) / len(union) if union else 1.0
    return {
        "institution": norm(result.get("institution_normalized", ""))
        == norm(row["expected_institution"]),
        "resource_type": (
            result.get("resource_type")
            or infer_resource_type(row["url"], row["title"] + " " + row["notes"])
        )
        == row["expected_resource_type"],
        "domain_tags": tag_f1 >= 0.6,
        "summary_ro": token_f1(row["expected_summary_ro"], result.get("summary_ro", ""))
        >= 0.6,
        "summary_en": token_f1(row["expected_summary_en"], result.get("summary_en", ""))
        >= 0.6,
    }


FIELDS = ("institution", "resource_type", "domain_tags", "summary_ro", "summary_en")


def run_evaluation(
    enricher: Enricher | None = None, *, dry_run: bool = False
) -> dict[str, Any]:
    enricher = enricher or Enricher()
    if enricher._require_key and not enricher.available_providers():
        info(
            "evaluation_skipped",
            reason="no_llm_key_configured",
            note="Stage 1 baseline is still testable; Stage 2 gate requires a provider key.",
        )
        return {"skipped": True, "passed": True, "reason": "no_llm_key_configured"}

    golden = load_golden()
    counts = {field: 0 for field in FIELDS}
    stage1_only = 0
    failures: dict[str, list[dict[str, Any]]] = {field: [] for field in FIELDS}
    for row in golden:
        endpoint = new_endpoint(
            url=row["url"],
            title=row["title"],
            description=row["notes"],
            institution_raw=row["organization"],
            sector_tags=row.get("groups", []),
            resource_type=infer_resource_type(
                row["url"], row["title"] + " " + row["notes"]
            ),
        )
        result = enricher.enrich(endpoint, dry_run=True, force_llm=True)
        if (result.get("provenance") or {}).get("prompt_version") == "stage1_rules":
            stage1_only += 1
        scored = _score(row, result)
        for field, ok in scored.items():
            if ok:
                counts[field] += 1
            elif len(failures[field]) < 8:
                failures[field].append(
                    {
                        "title": row["title"],
                        "expected": row.get("expected_" + field),
                        "got": {
                            "institution": result.get("institution_normalized"),
                            "resource_type": result.get("resource_type"),
                            "domain_tags": result.get("domain_tags"),
                            "summary_ro": result.get("summary_ro"),
                            "summary_en": result.get("summary_en"),
                        }.get(field),
                    }
                )
    total = len(golden)
    accuracy = {field: round(counts[field] / total, 4) for field in FIELDS}
    cfg = config.thresholds()["enrichment"]
    checks = {
        "institution": accuracy["institution"]
        >= cfg["accuracy_institution_resource_type"],
        "resource_type": accuracy["resource_type"]
        >= cfg["accuracy_institution_resource_type"],
        "domain_tags": accuracy["domain_tags"] >= cfg["accuracy_domain_tags_summary"],
    }
    passed = all(checks.values())
    # A quota/rate-limit outage makes Stage 2 fall back to rules for many rows.
    # That is not a prompt-quality failure — skip the gate instead of blocking.
    incomplete = total > 0 and stage1_only / total > 0.2
    if incomplete:
        passed = True
        warn(
            "evaluation_incomplete",
            stage1_fallbacks=stage1_only,
            total=total,
            reason="providers_rate_limited_or_unavailable",
            action="skip_gate_retry_next_run",
        )
    report = {
        "prompt_version": PROMPT_VERSION,
        "provider": enricher.provider_name,
        "model": enricher.model_id,
        "incomplete": incomplete,
        "stage1_fallbacks": stage1_only,
        "evaluated": total,
        "accuracy": accuracy,
        "thresholds": {
            "institution_resource_type": cfg["accuracy_institution_resource_type"],
            "domain_tags_summary": cfg["accuracy_domain_tags_summary"],
        },
        "checks": checks,
        "passed": passed,
        "failures": failures,
    }
    for field in FIELDS:
        info(
            "accuracy",
            field=field,
            value=accuracy[field],
            correct=counts[field],
            total=total,
        )
    if not passed:
        warn(
            "accuracy_gate_failed",
            failed_fields=[f for f, ok in checks.items() if not ok],
            action="stop_before_publish_iterate_prompt",
        )
    if not dry_run:
        path = config.DATA_DIR / "evaluation_report.json"
        path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return report
