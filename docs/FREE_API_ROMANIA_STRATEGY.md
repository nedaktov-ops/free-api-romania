# FREE API ROMANIA — Master Engineering Strategy

## v3 wiring (owner decisions, 2026-12-16)

- **Provider chain:** `GEMINI_API_KEY` → `GROQ_API_KEY` → `OPENROUTER_API_KEY` → legacy
  `LLM_API_KEY`/`LLM_BASE_URL`. Graceful skip when none are set. Verified endpoints:
  Gemini `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`,
  Groq `https://api.groq.com/openai/v1/chat/completions`, OpenRouter
  `https://openrouter.ai/api/v1/chat/completions`. Live-verified model IDs (2026-12-16):
  `gemini-3.5-flash-lite` (the suggested `gemini-2.5-flash-lite` is retired for new users)
  and `openai/gpt-oss-20b` (the suggested `llama-3.3-70b-versatile` is unavailable).
- **Accuracy gate:** `categorize_v2` failed (institution 0%, resource_type 70%, tags 50%),
  `categorize_v3` improved institution to 100% but failed tags/resource_type, and
  `categorize_v4` passes: institution 100%, resource_type 100%, domain_tags ≥85%.
  Gate runs before auto-publish; failure halts the pipeline with printed failure cases.
- **Adapters:** BNR enabled as DYNAMIC_FEED (live HTTP 200 on `curs.bnr.ro`), but that host's
  robots.txt disallows `/`, so probes use the allowed `www.bnr.ro` docs page. ANAF POST VAT
  endpoint indexed with `auth_required: none` (WAF-rejected from CI IP → docs probe),
  e-Factura indexed with `auth_required: oauth2_certificate`. INSSE/ANCPI/SEAP and all four
  municipal portals are catalogued as docs/portal entries with `auth_required` labeled and
  `probe_mode: docs_or_status`; machine-readable APIs remain `VERIFY`. Timișoara's CKAN
  `/api/` is disallowed by robots — portal catalogued, API not used.

## v2 overrides (owner decisions, 2026-12-16)

The 24 architectural overrides are implemented. Key deltas from v1:

- **Catalog model:** parent Dataset/Service → child Resources/Endpoints (1:many). Search at
  parent level. `resource_type` = `LIVE_API | DYNAMIC_FEED | STATIC_DATASET`; default views
  are live APIs and feeds.
- **Sources:** declarative `sources/*.yaml` registry (11 seeded, 2 enabled). Mandatory
  adapters ANAF, BNR, INSSE TEMPO, ANCPI/eTerra, SEAP/SICAP are seeded with
  `enabled: false`, `verification: VERIFY` — no unconfirmed endpoint is asserted as fact.
  VERIFIED caveats: BNR retired direct XML rates 2026-08-06; Timișoara CKAN robots.txt
  disallows `/api/`; eTerra was disrupted by a July 2026 ransomware incident; ANAF/INSSE/
  SEAP have no confirmed unauthenticated official API.
- **Freshness:** tiered polling (LIVE_API daily, unhealthy/changed 12–24h, STATIC_DATASET
  weekly), HEAD → GET `Range: bytes=0-1024` fallback, 403/429/timeout classified
  `geo_or_waf_blocked` (never a failure), p95 latency + `slow` badge >3s, faster ranked higher.
- **Lifecycle:** degrade after 3 failures, quarantine after 7 days, archive after 45 days,
  never hard-delete.
- **AI:** two-stage funnel (deterministic/CKAN mapping first, LLM only for ambiguous records
  with a key). Auto-publish ≥0.85; below that or unknown institution → `needs_review` + audit
  log. Targets: ≥95% institution/resource_type, ≥85% domain tags/summaries.
- **Output:** bilingual RO+EN fields; first-class facets format/auth/resource_type/health;
  county/SIRUTA normalized in schema (no map in v1); static `catalog.json`, `feeds.json`,
  `search_index.json` on every run; `last_verified` shown.
- **Operations:** 03:17 UTC; daily incremental (`--max-pages 1`) + Sunday full reconciliation;
  7 daily + 4 weekly gzip snapshots + git-diffable exports; circuit breaker halts writes at
  >10% mutation; solo approval; issue templates for broken links and new sources.
- **DCAT paging:** full crawl = 53 pages × `Crawl-Delay: 10` ≈ 9 minutes (inside the 30-min
  job); daily incremental reads only page 1.


> Saved from the architecture response on 2026-12-16. This is the source of truth
> for the build. Facts are tagged `[VERIFIED]`, `[ASSUMPTION]`, or `[VERIFY]`.
> Never present a tagged-unknown as a verified fact.

## Owner decisions (confirmed 2026-12-16)

| Decision | Answer |
| --- | --- |
| Project location | New public repo `nedaktov-ops/free-api-romania`; local working copy at `~/Desktop/free-api-romania` |
| Catalog scope | Include both true service APIs and downloadable datasets, typed by `format`/`protocol` |
| Open Admin Data | Also ingest its records as catalog entries (in addition to using it as a geography lookup) |
| LLM enrichment | In CI via a free provider key (provider/endpoint `[VERIFY]`) |

## Verified ground truth (checked 2026-12-16)

### Romanian sources

- **data.gov.ro** — CKAN portal (SGG), ~5,265 datasets, ~181 organizations, ~14 groups,
  ~40,564 resources. License OGL-ROU 1.0. Official CKAN v3 action API documented on the
  portal: `package_list`, `package_search` (`rows`, `q`, `start`), `package_show`,
  `group_list`, `organization_list?all_fields=true`, `tag_list`, `resource_search`,
  `recently_changed_packages_activity_list`, DataStore `datastore_search` /
  `datastore_search_sql`. DCAT exports `catalog.rdf/.ttl/.n3/.xml/.jsonld`. Groups include
  `finante, drept, sanatate, transport, mediu-inconjurator, energie, orase-regiuni,
  probleme-sociale, politica, nomenclatoare`. `[VERIFIED]`
- **openadmindata.org** — Romania = 8 regions, 42 counties, 204 cities. Static JSON API,
  CORS-enabled, CDN-served, "no authentication, no rate limits":
  `/api/v1/countries/ro.json`, `/api/v1/ro/region.json`, `/api/v1/ro/county.json`,
  `/api/v1/ro/city.json`. Data CC BY 4.0, code MIT. `[VERIFIED]`
- **CRITICAL FINDING (verified 2026-12-16):** `https://data.gov.ro/robots.txt` contains
  `User-agent: *`, `Disallow: /api/`, `Crawl-Delay: 10`. The CKAN action API — despite being
  documented by the portal — is therefore **not used** by the pipeline. Ingestion switched
  to the DCAT-AP JSON-LD catalog at `/catalog.jsonld` (outside `/api/`), which is
  hydra-paginated: 100 items/page, 53 pages, 5,295 datasets (1.86 MB/page). The polite client
  honors `Crawl-Delay: 10`. Do not bypass robots.txt; seek written permission first.
- Open Admin Data robots policy: `[VERIFY before production crawl]`.

### Free tiers (first-party docs where available)

| Platform | Free limit | Fit |
| --- | --- | --- |
| GitHub Actions (public repo) | Standard runners free & unlimited (4 vCPU/16 GB); private $12/mo ≈ 2,000 min; artifacts 500 MB, cache 10 GB; jobs up to ~6 h | Ingest/enrich/validate compute `[VERIFIED]` |
| GitHub Pages | 1 GB site, 100 GB/mo bandwidth (soft), 10 builds/hr, 10-min deploy | UI + static index `[VERIFIED]` |
| Cloudflare Workers Free | 100k req/day, 10 ms CPU/invocation, 128 MB; KV 100k reads/1k writes/day 1 GB; D1 5M rows read/100k written/day 5 GB; 5 cron triggers; Workers AI 10k Neurons/day | Optional query API / LLM fallback `[VERIFIED]` |
| Vercel Hobby | 100 GB transfer, 1M CDN req, 1M invocations, 4 CPU-hrs, 300 s function, 100 deploys/day, **non-commercial only** | Optional UI escalation `[VERIFIED]` |

## Cross-wave foundation

- **Store:** `catalog.jsonl` committed to git; git history = versioned backup + audit;
  content hashes = idempotency.
- **Scheduler/compute:** GitHub Actions `cron` on the public repo; each run commits only
  when the computed content hash changed.
- **Query/UI:** GitHub Pages static index, client-side faceted search; Cloudflare Worker
  is the escalation path.
- **LLM enrichment:** deterministic rules first; LLM in CI via free provider key,
  versioned prompt, strict JSON, cache by `(content_hash, prompt_version, model_id)`.
- **Cold starts:** fresh Actions runner per run (~10–30 s); no in-memory continuity.
- **Politeness:** descriptive User-Agent, robots.txt, per-host concurrency ≤2,
  exponential backoff + jitter, capped probes (ASSUMPTION ≤300 endpoints/day). `[VERIFY]`

---

## Wave 1 — Foundations, Data Contracts & Backup Harness

### Stage 1.1 — Repository, environment, free-tier budget
- **Design:** `src/ config/ prompts/ schemas/ backups/ quarantine/ tests/ data/ docs/`.
  One config truth; env via `.env.example` names only; flags `--dry-run --limit --source
  --mode`. Structured JSON logs. Secret scan on commit.
- **Backup/rollback:** establish `backups/<ts>_<stage>/manifest.json` convention (snapshot
  + config/prompt copies + sha256 manifest); no data mutated yet.
- **Check-in:** secret-scan clean; `--dry-run --limit 50 --source data.gov.ro` end-to-end
  with zero writes; free-tier guardrails documented. `[ASSUMPTION]` Python 3.12; `[VERIFY]`
  Actions may auto-commit (needs `contents: write`).
- **Open:** new public repo confirmed; workplace language Python; git commit permissions.

### Stage 1.2 — Canonical schema & backup/rollback engine
- **Design:** canonical `ApiEndpoint` schema v1.0.0 — `id` (sha256(url)[:16]), `canonical_url`,
  `title`, `description`, `institution_raw`, `institution_normalized`,
  `administrative_level`, `sector_tags[]`, `format`, `protocol`, `auth_required`,
  `source_id`, `discovery_method`, `status`, `consecutive_failures`,
  `latency_ms{p50,p95,last}`, `first_seen`, `last_seen`, `last_verified`, `content_hash`,
  `provenance{raw_record_ref, ingest_run_id, prompt_version, model_id}`. UTF-8 diacritics
  preserved; curated fields never blindly overwritten.
- **Backup/rollback:** snapshot writer + `restore --verify` (sha256 + JSONL parse);
  retention 7 daily + 4 weekly; rollback drill on synthetic fixture.
- **Check-in:** schema rejects malformed records; backup→mutate→restore drill reproduces
  pre-mutation hash set with zero loss; retention verified.
- **Open:** `[ASSUMPTION]` K1=3, K2=7, K3=14 days, breaker >15% (tunable). `[VERIFY]` stable-ID
  policy for moved URLs.

## Wave 2 — Ingestion Connectors & Discovery Pipeline

### Stage 2.1 — Primary connectors
- **Design:** CKAN `package_search` paginated (`rows`/`start`, `q`), `organization_list` for
  institutions, `group_list` for sectors, `recently_changed_packages_activity_list` for
  deltas. Backoff + jitter, politeness delay, User-Agent. Raw → `quarantine/<run_id>/raw/`;
  normalized candidates with provenance. Open Admin Data ingested both as catalog entries
  (owner decision) and geography lookup.
- **Backup/rollback:** `backups/<ts>_pre-ingest/` before first sample; pause/restore/
  quarantine on mapping errors.
- **Check-in:** `--limit 50` mapped with diacritics preserved; re-run yields identical ID set;
  mapping reviewed. `[VERIFY]` pagination limits, rate limits, robots.txt.

### Stage 2.2 — Discovery
- **Design:** controlled discovery from CKAN resource URLs, `catalog.jsonld`, OpenAPI/Swagger,
  Atom feeds; robots.txt + per-host limits; new candidates → `pending_review`/`discovered`,
  never `active` pre-verification; log discovered vs skipped + reasons.
- **Check-in:** dry-run seed list reviewed; no HTML-as-API false positives; no blocked hosts.

## Wave 3 — Normalization, Categorization & LLM Pipeline

### Stage 3.1 — Deterministic normalization
- **Design:** controlled sectors `healthcare, education, transportation, finance, justice,
  environment, procurement, administration, agriculture, energy, society, other`; institution
  alias preservation; geography join via Open Admin Data; golden set 50–100 records.
- **Check-in:** reproducible baseline precision/recall + schema conformance. `[ASSUMPTION]`
  sector vocabulary; `[VERIFY]` golden-set ground truth.

### Stage 3.2 — Schema-constrained LLM enrichment
- **Design:** `prompts/categorize_v1.md` immutable → strict JSON
  (`normalized_institution`, `primary_domain`, `secondary_domains[]`, `confidence [0,1]`,
  one-line summary). Validate schema, clamp confidence, reject unknown categories, fall back
  to deterministic on parse/schema error or low confidence. Cache key
  `(content_hash, prompt_version, model_id)`. CI provider key via env. Never mutate v1.
- **Check-in:** golden-set accuracy ≥85%, JSON validity ≥90%, malformed <5%, quota within
  free allocation `[ASSUMPTION targets]`. `[VERIFY]` provider quotas/endpoint.

## Wave 4 — Health Validation, Lifecycle Pruning & Query/UI

### Stage 4.1 — Health checks & state machine
- **Design:** probes for reachability/status/latency/payload sanity. Transitions: healthy →
  `active` (reset failures); transient/5xx/timeout → failures++, ≥K1 `degraded`, ≥K2
  `quarantined`, beyond K3 grace + backup + audit → `archived`. Never hard-delete.
  Circuit breaker on >15% mass-failure, schema errors, >5% malformed LLM, quota breach.
- **Check-in:** simulated mass-failure trips breaker; sampled degraded/quarantined reviewed.

### Stage 4.2 — Search/Filter API, UI & cutover
- **Design:** keyword/institution/sector/format/status filters + export status metadata
  (`last_run`, totals, healthy count). Static index on GitHub Pages; optional Cloudflare
  Worker. Full scheduled cycle tested; tag `v1.0` + backup baseline.
- **Check-in (final gate):** all wave check-ins green; post-deploy restore verified; quotas
  within limits; failure alerting active; no unverified facts published.

## Backup & rollback protocol (all waves)

1. Before schema change / bulk import / taxonomy update / pruning: timestamped
   `backups/YYYYMMDDTHHMMSSZ_<stage>/` with catalog snapshot, config, parser rules,
   prompt/taxonomy versions, run manifest (git hash, source counts, checksums).
2. Retain 7 daily + 4 weekly; verify non-empty, valid checksum, JSONL parse before proceeding.
3. On anomaly: `PIPELINE_MODE=PAUSED` → restore latest verified snapshot → revert code/config
   to last-good tag → quarantine bad batch → read-only verification → manual sign-off to unpause.
