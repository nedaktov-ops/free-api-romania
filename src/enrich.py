"""Two-stage hybrid enrichment.

Stage 1: deterministic rules + declarative CKAN org/tag mapping (zero keys, always).
Stage 2: LLM only for ambiguous records and only when an API key is present.
Never mutate v1/v2 prompts; version bumps create new files and new cache keys.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any, Callable

import requests
from jsonschema import Draft202012Validator

from . import config
from .logging_utils import info, warn
from .normalize import (
    deterministic_enrichment,
    infer_format_from_url,
    infer_resource_type,
    translate_sector,
)

PROMPT_VERSION = config.env("PROMPT_VERSION", "v4")
PROMPT_PATH = config.ROOT / "prompts" / f"categorize_{PROMPT_VERSION}.md"
AUTO_PUBLISH = 0.85

# Priority fallback chain. Endpoints verified against provider docs 2026-12-16:
# Gemini OpenAI compatibility, Groq OpenAI compatibility, OpenRouter OpenAI SDK.
# Model defaults are VERIFY — override with the matching *_MODEL_ID secret.
PROVIDERS: list[dict[str, str]] = [
    {
        "name": "gemini",
        "key_env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL_ID",
        "default_model": "gemini-3.5-flash-lite",
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    },
    {
        "name": "groq",
        "key_env": "GROQ_API_KEY",
        "model_env": "GROQ_MODEL_ID",
        "default_model": "openai/gpt-oss-20b",
        "url": "https://api.groq.com/openai/v1/chat/completions",
    },
    {
        "name": "openrouter",
        "key_env": "OPENROUTER_API_KEY",
        "model_env": "OPENROUTER_MODEL_ID",
        "default_model": "google/gemini-2.0-flash-001:free",
        "url": "https://openrouter.ai/api/v1/chat/completions",
    },
    {
        "name": "generic",
        "key_env": "LLM_API_KEY",
        "model_env": "LLM_MODEL_ID",
        "default_model": "",
        "url_env": "LLM_BASE_URL",
        "url": "",
    },
]

LLM_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "normalized_institution",
        "normalized_institution_en",
        "primary_domain",
        "secondary_domains",
        "domain_tags_en",
        "confidence",
        "summary",
        "summary_en",
    ],
    "properties": {
        "normalized_institution": {"type": "string", "minLength": 1},
        "normalized_institution_en": {"type": "string"},
        "primary_domain": {"type": "string"},
        "secondary_domains": {"type": "array", "items": {"type": "string"}},
        "domain_tags_en": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},  # clamped in code
        "summary": {"type": "string"},
        "summary_en": {"type": "string"},
    },
}
_LLM_VALIDATOR = Draft202012Validator(LLM_OUTPUT_SCHEMA)


def llm_output_errors(payload: Any) -> list[str]:
    return sorted(e.message for e in _LLM_VALIDATOR.iter_errors(payload))


def _load_cache(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    result: dict[str, Any] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        result[row["cache_key"]] = row
    return result


def append_audit(row: dict[str, Any], *, dry_run: bool = False) -> None:
    if dry_run:
        return
    path = config.AUDIT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


class Enricher:
    def __init__(
        self,
        tax: dict[str, Any] | None = None,
        cache_path: Path | None = None,
        llm_call: Callable[[str, str], str] | None = None,
        registry_en: dict[str, str] | None = None,
    ) -> None:
        self.tax = tax or config.taxonomy()
        self.cache_path = cache_path or config.CACHE_PATH
        self.cache = _load_cache(self.cache_path)
        self.model_id = config.env("GEMINI_MODEL_ID") or config.env(
            "LLM_MODEL_ID", "unconfigured"
        )
        self.provider_name = "unconfigured"
        self._require_key = llm_call is None
        self.llm_call = llm_call or self._provider_call
        self.registry_en = registry_en or {}

    def available_providers(self) -> list[dict[str, str]]:
        """Providers with a key, in priority order.

        Accepts both the documented names (GEMINI_API_KEY/GROQ_API_KEY) and the
        owner's actual GitHub Secrets (LLM_API_KEY + LLM_PROVIDER,
        LLM_API_KEY2 + LLM_PROVIDER2), which are labeled by provider.
        """
        hints = [
            (config.env("LLM_PROVIDER", "").lower(), config.env("LLM_API_KEY", "")),
            (config.env("LLM_PROVIDER2", "").lower(), config.env("LLM_API_KEY2", "")),
        ]
        result = []
        for spec in PROVIDERS:
            key = config.env(spec["key_env"])
            if not key:
                for hint, candidate in hints:
                    if candidate and spec["name"] in hint:
                        key = candidate
                        break
            url = config.env(spec.get("url_env", "")) or spec.get("url", "")
            if not key or not url:
                continue
            model = config.env(spec["model_env"]) or spec["default_model"]
            if not model:
                continue
            result.append({**spec, "key": key, "url": url, "model": model})
        return result

    def _provider_call(self, prompt: str, model_id: str) -> str:
        """Try each configured provider in order, backing off on HTTP 429."""
        errors: list[str] = []
        for spec in self.available_providers():
            for attempt in range(3):
                try:
                    response = requests.post(
                        spec["url"],
                        timeout=45,
                        headers={
                            "Authorization": f"Bearer {spec['key']}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": spec["model"],
                            "temperature": 0,
                            "response_format": {"type": "json_object"},
                            "messages": [{"role": "user", "content": prompt}],
                        },
                    )
                    if response.status_code == 429 and attempt < 2:
                        time.sleep(2**attempt + random.uniform(0, 1))
                        continue
                    response.raise_for_status()
                    text = response.json()["choices"][0]["message"]["content"]
                    time.sleep(0.35)  # polite pacing between free-tier calls
                    self.provider_name = spec["name"]
                    self.model_id = spec["model"]
                    info(
                        "llm_provider_used", provider=spec["name"], model=spec["model"]
                    )
                    return text
                except Exception as exc:
                    errors.append(f"{spec['name']}:{type(exc).__name__}")
                    warn(
                        "llm_provider_failed",
                        provider=spec["name"],
                        error=str(exc)[:200],
                        action="try_next_provider",
                    )
                    break
        raise RuntimeError("all providers failed: " + ", ".join(errors))

    def cache_key(self, endpoint: dict[str, Any], model_id: str | None = None) -> str:
        model = model_id or self.model_id
        return f"{endpoint.get('content_hash', '')}|{PROMPT_VERSION}|{model}"

    def _render_prompt(self, endpoint: dict[str, Any]) -> str:
        metadata = {
            "title": endpoint.get("title", ""),
            "notes": endpoint.get("description", ""),
            "organization": endpoint.get("institution_raw", ""),
            "groups": endpoint.get("sector_tags", []),
            "format": endpoint.get("format", ""),
        }
        return PROMPT_PATH.read_text(encoding="utf-8").replace(
            "{{METADATA_JSON}}", json.dumps(metadata, ensure_ascii=False)
        )

    def _stage2(self, endpoint: dict[str, Any]) -> dict[str, Any] | None:
        providers = self.available_providers()
        if self._require_key and not providers:
            info("stage2_skipped", reason="no_llm_key_configured")
            return None
        if not self._require_key:
            providers = [{"name": "injected", "model": self.model_id}]
        prompt = self._render_prompt(endpoint)
        for spec in providers:
            model = spec["model"]
            key = self.cache_key(endpoint, model)
            if key in self.cache:
                info("enrich_cache_hit", cache_key=key, provider=spec["name"])
                self.model_id, self.provider_name = model, spec["name"]
                return self.cache[key]["result"]
            try:
                raw = self.llm_call(prompt, model)
                payload = json.loads(raw)
            except Exception as exc:
                warn(
                    "enrich_llm_error",
                    provider=spec["name"],
                    error=str(exc)[:200],
                    action="try_next_provider",
                )
                continue
            errors = llm_output_errors(payload)
            if errors:
                warn(
                    "enrich_schema_error",
                    provider=spec["name"],
                    errors=errors,
                    action="try_next_provider",
                )
                continue
            valid = set(self.tax.get("sectors", []))
            if payload["primary_domain"] not in valid:
                warn("enrich_unknown_category", category=payload["primary_domain"])
                continue
            payload["secondary_domains"] = [
                s for s in payload["secondary_domains"] if s in valid
            ]
            payload["confidence"] = max(0.0, min(1.0, float(payload["confidence"])))
            self.cache[key] = {"cache_key": key, "result": payload}
            self.model_id, self.provider_name = model, spec["name"]
            return payload
        warn(
            "stage2_unavailable",
            reason="all_providers_failed_or_unconfigured",
            action="stage1_fallback",
        )
        return None

    def enrich(
        self,
        endpoint: dict[str, Any],
        *,
        dry_run: bool = False,
        force_llm: bool = False,
    ) -> dict[str, Any]:
        stage1 = deterministic_enrichment(endpoint, self.tax)
        result = dict(stage1)
        used_llm = False
        needs_review = False

        institution_en = self.registry_en.get(
            stage1["normalized_institution"], stage1["normalized_institution_en"]
        )
        if (force_llm or stage1["confidence"] < AUTO_PUBLISH) or not stage1[
            "institution_known"
        ]:
            stage2 = self._stage2(endpoint)
            if stage2 is not None:
                result.update(stage2)
                used_llm = True
                institution_en = stage2["normalized_institution_en"] or institution_en
                result["domain_tags_en"] = stage2["domain_tags_en"]

        confidence = float(result["confidence"])
        if confidence < AUTO_PUBLISH or result["normalized_institution"] == "unknown":
            needs_review = True

        enriched = dict(endpoint)
        enriched["institution_normalized"] = result["normalized_institution"]
        enriched["institution_normalized_en"] = institution_en
        enriched["sector_tags"] = sorted(
            {result["primary_domain"], *result["secondary_domains"]}
        )
        enriched["domain_tags"] = enriched["sector_tags"]
        enriched["description_en"] = result.get("summary_en", "")
        enriched["summary_ro"] = result.get("summary", "")
        enriched["summary_en"] = result.get("summary_en", "")
        enriched["format"] = infer_format_from_url(
            enriched.get("canonical_url", ""), enriched.get("format", "other")
        )
        if not enriched.get("resource_type"):
            enriched["resource_type"] = infer_resource_type(
                enriched.get("canonical_url", ""),
                f"{enriched.get('title', '')} {enriched.get('description', '')}",
            )
        enriched["confidence"] = round(confidence, 3)
        enriched["review_status"] = "needs_review" if needs_review else "auto_published"
        enriched["provenance"] = dict(enriched.get("provenance", {}))
        enriched["provenance"]["prompt_version"] = (
            PROMPT_VERSION if used_llm else "stage1_rules"
        )
        enriched["provenance"]["model_id"] = self.model_id if used_llm else None
        from .models import content_hash

        enriched["content_hash"] = content_hash(enriched)
        if needs_review:
            append_audit(
                {
                    "id": enriched["id"],
                    "url": enriched["canonical_url"],
                    "confidence": enriched["confidence"],
                    "institution": enriched["institution_normalized"],
                    "reason": "low_confidence_or_unknown_institution",
                    "prompt_version": enriched["provenance"]["prompt_version"],
                },
                dry_run=dry_run,
            )
        return enriched

    def flush_cache(self, *, dry_run: bool = False) -> int:
        if dry_run:
            return len(self.cache)
        rows = [self.cache[k] for k in sorted(self.cache)]
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            "\n".join(
                json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                for r in rows
            )
            + ("\n" if rows else ""),
            encoding="utf-8",
        )
        return len(rows)
