# Architecture (v2)

```
sources/*.yaml ──> declarative registry ──> generic adapter ──> child endpoints.jsonl
                                                                      │
                                                     deterministic Stage 1 (rules)
                                                                      │
                                          ambiguous + key ──> Stage 2 LLM (v2 prompt)
                                                                      │
                                                  tiered health probes (HEAD/GET-Range)
                                                                      │
                       parents.jsonl ──> catalog.json / feeds.json / search_index.json ──> index.html
```

## Components

| Module | Responsibility |
| --- | --- |
| `src/sources.py` | Loads `sources/*.yaml`; zero-code source onboarding |
| `src/ingest/generic.py` | Dispatches by `kind`: dcat_jsonld / ckan / static_json / manual_seed / arcgis_hub |
| `src/ingest/datagovro_dcat.py` | Hydra-paginated DCAT JSON-LD → endpoints (robots-compliant) |
| `src/normalize.py` | Stage 1 deterministic rules, CKAN org/tag mapping, bilingual sector labels |
| `src/enrich.py` | Stage 2 LLM, strict JSON, confidence clamp, `(hash,prompt,model)` cache, needs_review + audit |
| `src/http_client.py` | Global robots + Crawl-Delay, per-host jitter, HEAD → GET Range, WAF classification |
| `src/health.py` / `src/lifecycle.py` | Tiered probes, p95/slow, 3/7/45-day lifecycle, circuit breaker |
| `src/parents.py` | Parent Dataset/Service aggregation (1:many) |
| `src/publish.py` | Static meta-API outputs with `last_verified` |
| `src/backup.py` | Verified snapshots + gzip archives + retention |
| `index.html` | Bilingual faceted UI with default Live APIs/Feeds tab, date-series parents, UUID masking, expandable resources, Copy URL/cURL, issue links (no map in v1) |
| `src/evaluate.py` | Golden-set per-field accuracy gate before auto-publish |

## UI rules

- Default tab is `Live APIs & Feeds`; `All` sorts live resources first.
- Raw CKAN UUID institution names are never displayed; the raw value stays in `catalog.json`.
- Each parent card exposes child resources with format badges, copy buttons and a pre-filled
  broken-link issue link. A developer meta-API bar links `catalog.json`, `feeds.json`,
  `search_index.json` and the new-API issue template.

## Invariants

1. No writer runs when `PIPELINE_MODE=PAUSED` or `--dry-run`.
2. Every bulk mutation follows a verified snapshot.
3. No hard delete; lifecycle ends at `archived` after 45 days.
4. 403/429/timeout never increment failures (`geo_or_waf_blocked`).
5. `enabled: false` / `verification: VERIFY` sources never become active implicitly.
6. Writes are idempotent; unchanged content produces no commit.
7. >10% mutation in one run trips the circuit breaker and halts writes.

## Verified source caveats

- `data.gov.ro`: `/api/` disallowed by robots; DCAT `/catalog.jsonld` used instead; 53 pages.
- `data.primariatm.ro`: CKAN confirmed, but `/api/3/action/package_search` disallowed by robots — connector disabled.
- BNR: direct XML rates retired 2026-08-06; seed retained for provenance only.
- ANCPI/eTerra, ANAF, INSSE TEMPO, SEAP/SICAP, București, Cluj, Iași: VERIFY before enabling.
