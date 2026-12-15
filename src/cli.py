"""CLI entry point for the FREE API ROMANIA pipeline."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from typing import Any

from . import backup, config, health, models, publish, storage
from .enrich import Enricher
from .guards import QuotaGuard
from .http_client import PoliteClient
from .ingest import datagovro_dcat, openadmindata
from .logging_utils import error, info, warn


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _writable(mode: str) -> None:
    config.require_writable(mode)


def cmd_doctor(_args: argparse.Namespace) -> int:
    checks = {
        "python": sys.version.split()[0],
        "catalog_path": str(config.CATALOG_PATH),
        "sources": sorted(config.sources()),
        "schema_version": models.SCHEMA_VERSION,
        "pipeline_mode": config.pipeline_mode(),
        "llm_configured": bool(
            config.env("LLM_BASE_URL") and config.env("LLM_API_KEY")
        ),
    }
    info("doctor", **checks)
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    result = backup.snapshot(args.stage, dry_run=args.dry_run)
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
    incoming: list[dict[str, Any]] = []
    if args.source in ("all", "data.gov.ro"):
        # robots.txt disallows /api/ for all user agents — use DCAT catalog instead.
        nodes = datagovro_dcat.fetch_pages(client, limit=args.limit)
        incoming += datagovro_dcat.to_endpoints(nodes, run_id)
        info(
            "ingest_source",
            source="data.gov.ro",
            dcat_nodes=len(nodes),
            endpoints=len(incoming),
        )
    if args.source in ("all", "openadmindata"):
        incoming += openadmindata.to_endpoints(client, run_id)
        info("ingest_source", source="openadmindata", endpoints=len(incoming))
    invalid = [e["id"] for e in incoming if not models.is_valid(e)]
    if invalid:
        warn("ingest_invalid_records", count=len(invalid), action="rejected")
        incoming = [e for e in incoming if e["id"] not in set(invalid)]
    if not args.dry_run:
        _writable(args.mode)
        backup.snapshot("pre-ingest")
    existing = storage.load_catalog()
    merged = storage.merge_into(existing, incoming)
    result = storage.write_catalog(merged, dry_run=args.dry_run)
    info("ingest_complete", run_id=run_id, candidates=len(incoming), **result)
    return 0


def cmd_enrich(args: argparse.Namespace) -> int:
    records = storage.load_catalog()
    if args.limit:
        records = records[: args.limit]
    enricher = Enricher()
    enriched = [
        enricher.enrich(r, dry_run=args.dry_run, force_llm=args.force_llm)
        for r in records
    ]
    invalid = [r["id"] for r in enriched if not models.is_valid(r)]
    if invalid:
        error("enrich_invalid_records", ids=invalid[:5])
        return 2
    if not args.dry_run:
        _writable(args.mode)
        backup.snapshot("pre-enrich")
        storage.write_catalog(storage.merge_into(storage.load_catalog(), enriched))
        enricher.flush_cache()
    info("enrich_complete", count=len(enriched), dry_run=args.dry_run)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    records = storage.load_catalog()
    if args.limit:
        records = records[: args.limit]
    client = PoliteClient(quota=QuotaGuard())
    active_count = sum(1 for r in records if r["status"] == "active")
    results: list[dict[str, Any]] = []
    updated: list[dict[str, Any]] = []
    for record in records:
        if record["status"] in {"archived"}:
            continue
        result = health.probe(client, record)
        results.append(result)
        updated.append(health.apply_probe(record, result))
    decision = health.check_circuit_breaker(active_count, results)
    if decision["tripped"]:
        error(
            "validate_aborted",
            reasons=decision["reasons"],
            action="snapshot_restore_required",
        )
        return 3
    if not args.dry_run:
        _writable(args.mode)
        backup.snapshot("pre-validate")
        storage.write_catalog(
            storage.merge_into(
                storage.load_catalog(), updated, preserve_lifecycle=False
            )
        )
    info("validate_complete", probed=len(results), **decision)
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    if not args.dry_run:
        _writable(args.mode)
    publish.build_index(storage.load_catalog(), dry_run=args.dry_run)
    return 0


def cmd_pipeline(args: argparse.Namespace) -> int:
    info("pipeline_start", run_id=_run_id(), dry_run=args.dry_run)
    for command in (cmd_ingest, cmd_enrich, cmd_validate, cmd_publish):
        rc = command(args)
        if rc != 0:
            error("pipeline_halted", command=command.__name__, exit_code=rc)
            return rc
    if not args.dry_run:
        backup.snapshot("post-pipeline")
    info("pipeline_complete")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="free-api-romania", description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="no writes, no backups")
    parser.add_argument("--limit", type=int, default=None, help="cap records processed")
    parser.add_argument(
        "--source", default="all", choices=["all", "data.gov.ro", "openadmindata"]
    )
    parser.add_argument("--mode", default="run", choices=["run", "paused"])
    parser.add_argument("--force-llm", action="store_true")

    # Shared flags are also accepted AFTER the subcommand. SUPPRESS prevents a
    # subparser default from clobbering a value given before the subcommand.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
    common.add_argument("--limit", type=int, default=argparse.SUPPRESS)
    common.add_argument(
        "--source",
        choices=["all", "data.gov.ro", "openadmindata"],
        default=argparse.SUPPRESS,
    )
    common.add_argument("--mode", choices=["run", "paused"], default=argparse.SUPPRESS)
    common.add_argument("--force-llm", action="store_true", default=argparse.SUPPRESS)

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "doctor", parents=[common], help="read-only environment check"
    ).set_defaults(fn=cmd_doctor)
    sub.add_parser("ingest", parents=[common], help="ingest connectors").set_defaults(
        fn=cmd_ingest
    )
    sub.add_parser(
        "enrich", parents=[common], help="normalize/categorize records"
    ).set_defaults(fn=cmd_enrich)
    sub.add_parser(
        "validate", parents=[common], help="health probes + circuit breaker"
    ).set_defaults(fn=cmd_validate)
    sub.add_parser(
        "publish", parents=[common], help="build static search index"
    ).set_defaults(fn=cmd_publish)
    sub.add_parser("pipeline", parents=[common], help="full cycle").set_defaults(
        fn=cmd_pipeline
    )

    bp = sub.add_parser(
        "backup", parents=[common], help="snapshot catalog/config/prompts"
    )
    bp.add_argument("stage", nargs="?", default="manual")
    bp.set_defaults(fn=cmd_backup)

    rp = sub.add_parser("restore", parents=[common], help="restore a verified snapshot")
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
