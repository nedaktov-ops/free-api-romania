# FREE API ROMANIA

Zero-cost, self-updating catalog, search/filter index and health monitor for publicly
available APIs and open-data endpoints tied to Romanian public institutions.

- **Repo:** `github.com/nedaktov-ops/free-api-romania` (public)
- **Local working copy:** `~/Desktop/free-api-romania`
- **Strategy / source of truth:** `docs/FREE_API_ROMANIA_STRATEGY.md`
- **Data sources:** `data.gov.ro` (CKAN), `openadmindata.org` (static JSON API)
- **Design principle:** git is the store; every mutation is idempotent, dry-run capable and reversible.

> Status: v0.1 skeleton. All endpoints/quotas tagged `[VERIFIED]`, `[ASSUMPTION]` or
> `[VERIFY]` in the strategy document. Do not treat unknowns as facts.

## Important verified finding

`data.gov.ro/robots.txt` disallows `/api/` for all user agents and sets `Crawl-Delay: 10`.
The CKAN action API is therefore **not used**, even though the portal documents it.
Ingestion uses the robots-compliant DCAT JSON-LD catalog at `/catalog.jsonld` instead
(hydra-paginated, 100 items/page, 53 pages, 5,295 datasets), and the HTTP client honors
the declared crawl delay. Do not bypass robots.txt — request written permission first.

## Layout

```
src/            pipeline code (CLI, connectors, normalize, enrich, health, lifecycle, backup, publish)
config/         sources.yaml, taxonomy.yaml, thresholds.yaml (single source of truth)
schemas/        api_endpoint.schema.json (canonical record contract)
prompts/        versioned LLM prompts (categorize_v1.md — immutable)
data/           published catalog.jsonl + search index
backups/        timestamped verified snapshots
quarantine/     bad batches and raw ingest artifacts
tests/          pytest suite + fixtures + golden set
docs/           strategy, architecture, free-tier budget
.github/        scheduled pipeline workflows
```

## Quick start

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# Read-only smoke check (no network, no writes)
python3 -m src.cli --help

# Dry-run ingest (first DCAT page only, writes nothing)
python3 -m src.cli --dry-run --max-pages 1 --limit 50 --source data.gov.ro ingest

# Full cycle locally: daily incremental
python3 -m src.cli --max-pages 1 pipeline

# Sunday full reconciliation (all 53 DCAT pages, ~9 min)
python3 -m src.cli --reconcile pipeline

# Offline tests
python3 -m pytest -q
```

## CLI flags

`--dry-run`, `--limit N`, `--source <id>`, `--mode {run,paused}`, `--force-llm`,
`--reconcile` (full weekly crawl), `--max-pages N` (daily incremental cap). Flags work
before or after the subcommand. Structured logs go to stderr as JSON.

## Outputs

`data/catalog.json` (parents), `data/feeds.json` (live APIs/feeds),
`data/search_index.json` (parent-level search), `data/parents.jsonl`,
`data/catalog.jsonl` (children), `data/review_audit.jsonl`.

## Sources

11 declarative entries in `sources/*.yaml` — adding a source needs no Python. Only 2 are
enabled; the five mandatory institutional adapters are seeded with `verification: VERIFY`
and `enabled: false` because their official machine-readable endpoints are unconfirmed.

## Safety

- `PIPELINE_MODE=PAUSED` stops all writers.
- Every bulk mutation requires a verified backup first (`backups/<ts>_<stage>/`).
- Rollback: `python3 -m src.cli restore --from <backup-dir> --verify`.
