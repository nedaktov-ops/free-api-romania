# Architecture (v0.1 skeleton)

```
data.gov.ro DCAT JSON-LD ─┐  (CKAN /api/ disallowed by robots.txt)
                  ├─> ingest ─> quarantine/<run>/raw ─> normalize ─> enrich (rules → LLM) ─> validate ─> publish ─> index.html
openadmindata ────┘        │                                  │              │
                           └──> backup/<ts>_<stage>/ <──────────┴──────────────┘
```

## Components

| Module | Responsibility |
| --- | --- |
| `src/ingest/datagovro_dcat.py` | Primary: hydra-paginated DCAT JSON-LD → endpoints (robots-compliant) |
| `src/ingest/datagovro.py` | CKAN connector retained but **disabled** — robots.txt disallows `/api/` |
| `src/ingest/openadmindata.py` | 4 static JSON endpoints as catalog entries + geography lookup |
| `src/normalize.py` | Deterministic institution/sector/level rules (no LLM) |
| `src/enrich.py` | Versioned prompt, strict JSON, confidence clamp, category rejection, cache, fallback |
| `src/health.py` / `src/lifecycle.py` | Probes, 429-as-skip, state machine, circuit breaker |
| `src/backup.py` | Checksummed snapshots, verified restore, retention |
| `src/storage.py` | Idempotent, atomic JSONL writes; curated-field preservation |
| `src/publish.py` | Compact static index + status metadata |
| `index.html` | GitHub Pages faceted search UI (client-side, diacritics-insensitive) |

## Invariants

1. No writer runs when `PIPELINE_MODE=PAUSED` or `--dry-run`.
2. Every bulk mutation is preceded by a verified snapshot.
3. No hard delete; lifecycle ends at `archived`.
4. 429/rate-limit never increments a failure counter.
5. LLM output is validated, clamped, cached and falls back to deterministic rules.
6. Prompt `v1` is immutable; changes create `v2`.
7. All writes are idempotent: unchanged content produces no commit.

## Open verification items

- Provider endpoint/quota for in-CI LLM key — `[VERIFY]`.
- data.gov.ro robots — VERIFIED: `/api/` disallowed, `Crawl-Delay: 10`; DCAT used instead.
- Open Admin Data robots — `[VERIFY before production crawl]`.
- Lifecycle thresholds and sector vocabulary — `[ASSUMPTION]`, tunable in `config/`.
