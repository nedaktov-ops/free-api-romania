"""CLI entry point — declarative sources, parent/child model, hybrid enrichment."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any

from . import (
    backup,
    config,
    evaluate,
    health,
    models,
    parents,
    publish,
    sources,
    storage,
)
from .enrich import Enricher
from .guards import QuotaGuard
from .http_client import PoliteClient
from .ingest import generic
from .logging_utils import error, info, warn


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _writable(mode: str) -> None:
    config.require_writable(mode)


def _snapshot(stage: str, dry_run: bool) -> None:
    if not dry_run:
        result = backup.snapshot(stage)
        backup.compress(result["path"])


def cmd_doctor(_: argparse.Namespace) -> int:
    registry = sources.load_registry()
    info(
        "doctor",
        python=sys.version.split()[0],
        sources=len(registry),
        enabled=sum(1 for s in registry.values() if s["enabled"]),
        schema_version=config.SCHEMA_VERSION_V2,
        pipeline_mode=config.pipeline_mode(),
        llm_configured=bool(config.env("LLM_BASE_URL") and config.env("LLM_API_KEY")),
    )
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    result = backup.snapshot(args.stage, dry_run=args.dry_run)
    if not args.dry_run:
        print(f"{result['path']} -> {backup.compress(result['path'])}")
    else:
        print(result["path"])
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    result = backup.restore(
        args.from_dir, dry_run=args.dry_run, verify_first=not args.no_verify
    )
    print(f"restored {len(result['restored'])} files")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    run_id = _run_id()
    client = PoliteClient(quota=QuotaGuard())
    incoming = generic.ingest_all(
        client,
        run_id=run_id,
        limit=args.limit,
        source_filter=args.source,
        max_pages=args.max_pages,
    )
    invalid = [e["id"] for e in incoming if not models.is_valid(e)]
    if invalid:
        warn("ingest_invalid_records", count=len(invalid), action="rejected")
        incoming = [e for e in incoming if e["id"] not in set(invalid)]
    _snapshot("pre-ingest", args.dry_run)
    merged = storage.merge_into(storage.load_catalog(), incoming)
    result = storage.write_catalog(merged, dry_run=args.dry_run)
    info("ingest_complete", run_id=run_id, candidates=len(incoming), **result)
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    report = evaluate.run_evaluation(dry_run=args.dry_run)
    if report.get("skipped"):
        return 0
    for field in (
        "institution",
        "resource_type",
        "domain_tags",
        "summary_ro",
        "summary_en",
    ):
        print(f"{field}: {report['accuracy'][field]:.1%}")
    for field, cases in report["failures"].items():
        for case in cases[:3]:
            print(
                f"FAIL {field}: {case['title']} | expected={case['expected']!r} got={case['got']!r}"
            )
    if not report["passed"]:
        error(
            "accuracy_gate_blocked_publish",
            failed=[f for f, ok in report["checks"].items() if not ok],
            action="iterate_to_v3",
        )
        return 4
    return 0


def cmd_enrich(args: argparse.Namespace) -> int:
    registry = sources.load_registry()
    en_names = {
        s.get("institution_ro", ""): s.get("institution_en", "")
        for s in registry.values()
        if s.get("institution_en")
    }
    records = storage.load_catalog()
    pending = [
        r for r in records if r.get("review_status") in {"needs_review", "unreviewed"}
    ]
    if not pending:
        pending = records
    cap = config.int_env("MAX_ENRICH_PER_RUN", 60)
    cursor_path = config.DATA_DIR / "enrich_cursor.json"
    try:
        offset = int(json.loads(cursor_path.read_text(encoding="utf-8"))["offset"])
    except Exception:
        offset = 0
    if args.limit:
        records = pending[: min(args.limit, cap)]
    else:
        total = len(pending)
        batch = pending[offset : offset + cap]
        if len(batch) < cap and total:
            batch += pending[: cap - len(batch)]
        next_offset = (offset + len(batch)) % total if total else 0
        records = batch
        if not args.dry_run:
            cursor_path.write_text(
                json.dumps({"offset": next_offset}) + "\n", encoding="utf-8"
            )
    enricher = Enricher(registry_en=en_names)
    enriched = [
        enricher.enrich(r, dry_run=args.dry_run, force_llm=args.force_llm)
        for r in records
    ]
    invalid = [r["id"] for r in enriched if not models.is_valid(r)]
    if invalid:
        error("enrich_invalid_records", ids=invalid[:5])
        return 2
    _snapshot("pre-enrich", args.dry_run)
    storage.write_catalog(
        storage.merge_into(storage.load_catalog(), enriched, preserve_lifecycle=False),
        dry_run=args.dry_run,
    )
    enricher.flush_cache(dry_run=args.dry_run)
    info(
        "enrich_complete",
        count=len(enriched),
        needs_review=sum(
            1 for r in enriched if r.get("review_status") == "needs_review"
        ),
        dry_run=args.dry_run,
    )
    return 0


def _tiered_selection(
    endpoints: list[dict[str, Any]], now: datetime, full: bool
) -> list[dict[str, Any]]:
    """LIVE_API daily; unhealthy/changed every 12-24h; STATIC_DATASET weekly."""
    selected: list[dict[str, Any]] = []
    for ep in endpoints:
        if ep.get("status") in {"archived", "quarantined"}:
            continue
        rtype = ep.get("resource_type", "STATIC_DATASET")
        unhealthy = ep.get("health_status") not in {"healthy", "slow", None, "unknown"}
        last = ep.get("last_verified")
        age_h = (
            (now - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds()
            / 3600
            if last
            else 10**6
        )
        if (
            full
            or rtype == "LIVE_API"
            or unhealthy
            or age_h >= (168 if rtype == "STATIC_DATASET" else 12)
        ):
            selected.append(ep)
    return selected


def cmd_validate(args: argparse.Namespace) -> int:
    now = datetime.now(timezone.utc)
    records = storage.load_catalog()
    selected = _tiered_selection(records, now, args.reconcile)
    # Robots Crawl-Delay: 10 on data.gov.ro means ~10s per probe; cap per run so a
    # scheduled job cannot exceed its timeout. Remaining endpoints are covered over
    # subsequent runs (weekly reconciliation catches the rest).
    cap = config.int_env("MAX_PROBES_PER_RUN", 40)
    # Rotate a window through the tiered list each run. A full pass would exceed
    # the job timeout because robots.txt mandates a 10s delay per host.
    cursor_path = config.DATA_DIR / "probe_cursor.json"
    try:
        offset = int(json.loads(cursor_path.read_text(encoding="utf-8"))["offset"])
    except Exception:
        offset = 0
    # LIVE_API and DYNAMIC_FEED are always probed first; the rotating window only
    # covers STATIC_DATASET endpoints. This keeps the default UI tab free of
    # "unknown" health badges.
    live_first = [
        e for e in selected if e.get("resource_type") in {"LIVE_API", "DYNAMIC_FEED"}
    ]
    static = [
        e
        for e in selected
        if e.get("resource_type") not in {"LIVE_API", "DYNAMIC_FEED"}
    ]
    remaining = cap - len(live_first)
    if args.limit:
        selected = (live_first + static)[: min(args.limit, cap)]
    else:
        total = len(static)
        window = static[offset : offset + remaining] if remaining > 0 else []
        if len(window) < remaining and total:
            window += static[: remaining - len(window)]
        next_offset = (offset + len(window)) % total if total else 0
        selected = live_first + window
        if not args.dry_run:
            cursor_path.write_text(
                json.dumps({"offset": next_offset}) + "\n", encoding="utf-8"
            )
    client = PoliteClient(quota=QuotaGuard())
    active_count = sum(1 for r in records if r.get("status") == "active")
    results: list[dict[str, Any]] = []
    updated: list[dict[str, Any]] = []
    for record in selected:
        result = health.probe(client, record)
        results.append(result)
        updated.append(health.apply_probe(record, result))
    # "Mass mutation" means adverse lifecycle transitions, not routine probe fields.
    mutated = sum(
        1
        for before, after in zip(selected, updated)
        if after.get("status") in {"degraded", "quarantined", "archived"}
        and before.get("status") not in {"degraded", "quarantined", "archived"}
    )
    decision = health.check_circuit_breaker(
        active_count, results, prior_count=len(records), mutated_count=mutated
    )
    if decision["tripped"]:
        error(
            "validate_aborted",
            reasons=decision["reasons"],
            action="snapshot_restore_required",
        )
        return 3
    _snapshot("pre-validate", args.dry_run)
    storage.write_catalog(
        storage.merge_into(storage.load_catalog(), updated, preserve_lifecycle=False),
        dry_run=args.dry_run,
    )
    info("validate_complete", probed=len(results), **decision)
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    if not args.dry_run:
        _writable(args.mode)
    endpoints = storage.load_catalog()
    built = parents.build_parents(endpoints, storage.load_catalog(config.PARENTS_PATH))
    storage.write_catalog(built, dry_run=args.dry_run, path=config.PARENTS_PATH)
    publish.build_outputs(built, endpoints, dry_run=args.dry_run)
    return 0


def cmd_pipeline(args: argparse.Namespace) -> int:
    info(
        "pipeline_start",
        run_id=_run_id(),
        reconcile=args.reconcile,
        dry_run=args.dry_run,
    )
    for command in (cmd_ingest, cmd_evaluate, cmd_enrich, cmd_validate, cmd_publish):
        rc = command(args)
        if rc != 0:
            error("pipeline_halted", command=command.__name__, exit_code=rc)
            return rc
    _snapshot("post-pipeline", args.dry_run)
    backup.prune(dry_run=args.dry_run)
    info("pipeline_complete")
    return 0


COMMON = dict(
    dry_run=dict(action="store_true", help="no writes, no backups"),
    limit=dict(type=int, default=None, help="cap records processed"),
    source=dict(
        default="all",
        choices=[
            "all",
            "data.gov.ro",
            "openadmindata",
            "anaf",
            "bnr",
            "insse-tempo",
            "ancpi-eterra",
            "seap-sicap",
            "municipal-timisoara",
            "municipal-iasi",
            "municipal-bucuresti",
            "municipal-cluj",
        ],
    ),
    mode=dict(default="run", choices=["run", "paused"]),
    force_llm=dict(action="store_true"),
    reconcile=dict(action="store_true", help="full weekly reconciliation"),
    max_pages=dict(type=int, default=None, help="cap DCAT pages (daily incremental)"),
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="free-api-romania", description=__doc__)
    for name, kwargs in COMMON.items():
        parser.add_argument("--" + name.replace("_", "-"), **kwargs)
    common = argparse.ArgumentParser(add_help=False)
    for name, kwargs in COMMON.items():
        kwargs = dict(kwargs)
        kwargs["default"] = argparse.SUPPRESS
        common.add_argument("--" + name.replace("_", "-"), **kwargs)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn, help_text in [
        ("doctor", cmd_doctor, "read-only environment check"),
        ("ingest", cmd_ingest, "ingest all enabled declarative sources"),
        ("evaluate", cmd_evaluate, "golden-set accuracy gate before publishing"),
        ("enrich", cmd_enrich, "two-stage hybrid enrichment"),
        ("validate", cmd_validate, "tiered health probes + circuit breaker"),
        ("publish", cmd_publish, "build catalog.json / feeds.json / search_index.json"),
        ("pipeline", cmd_pipeline, "full cycle"),
    ]:
        sub.add_parser(name, parents=[common], help=help_text).set_defaults(fn=fn)
    bp = sub.add_parser("backup", parents=[common], help="snapshot + gzip")
    bp.add_argument("stage", nargs="?", default="manual")
    bp.set_defaults(fn=cmd_backup)
    rp = sub.add_parser("restore", parents=[common], help="restore verified snapshot")
    rp.add_argument("--from", dest="from_dir", required=True)
    rp.add_argument("--no-verify", action="store_true")
    rp.set_defaults(fn=cmd_restore)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args))
    except Exception as exc:
        error("cli_error", error=str(exc), type=type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
