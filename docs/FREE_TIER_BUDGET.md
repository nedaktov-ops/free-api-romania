# Free-tier budget & guardrails

Checked 2026-12-16 against first-party docs. Re-verify before production cutover.

| Resource | Free allowance | Our projected use | Guardrail |
| --- | --- | --- | --- |
| GitHub Actions (public repo) | standard runners free/unlimited; artifacts 500 MB; cache 10 GB | 1 pipeline run/day, <10 min | `MAX_REQUESTS_PER_RUN`, job timeout 30 min |
| GitHub Pages | 1 GB site, 100 GB/mo bandwidth (soft), 10 builds/hr | <2 MB index, <10k visits/mo | keep index <2 MB |
| Cloudflare Workers (optional) | 100k req/day, 10 ms CPU/invocation | <10k req/day | fail-closed on Error 1027 |
| Cloudflare D1 (optional) | 5M rows read/day, 100k written/day, 5 GB | ~5k rows | batch writes |
| Cloudflare Workers AI (optional) | 10k Neurons/day | <1k calls/day | cache by content hash |
| LLM provider key (CI) | `[VERIFY]` provider-specific | `[VERIFY]` | cache + monthly cap |

## Cold starts / timeouts / rate limits

- GitHub Actions: fresh runner per run, ~10–30 s startup, no shared memory. Assume no warm state.
- GitHub Pages builds: 10-min deploy timeout, 10 builds/hr — publish at most once per pipeline run.
- Upstream: descriptive User-Agent, ≤2 concurrent requests/host, exponential backoff + jitter,
  robots.txt respected, ≤300 probes/day (ASSUMPTION).
- data.gov.ro `Crawl-Delay: 10` is parsed from robots.txt and applied as a minimum inter-request
  delay. 53 DCAT pages ≈ 9 minutes of polite pacing per full ingestion — inside the 30-min job.
- Quota breach => set `PIPELINE_MODE=PAUSED`, halt writers, restore snapshot, alert.

## Fallbacks

- Index too large for client-side filtering => Cloudflare Worker JSON API.
- LLM key/quota exhausted => deterministic rules only, record `prompt_version=null`.
- Health probe rate-limited => skip endpoint this run, do NOT increment failure count.
