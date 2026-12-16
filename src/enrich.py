"""Two-stage hybrid enrichment.

Stage 1: deterministic rules + declarative CKAN org/tag mapping (zero keys, always).
Stage 2: LLM only for ambiguous records and only when an API key is present.
Never mutate v1/v2 prompts; version bumps create new files and new cache keys.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import requests
from jsonschema import Draft202012Validator

from . import config
from .logging_utils import info, warn
from .normalize import deterministic_enrichment, translate_sector

PROMPT_PATH = config.ROOT / "prompts" / "categorize_v2.md"
PROMPT_VERSION = "v2"
AUTO_PUBLISH = 0.85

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
        self.model_id = config.env("LLM_MODEL_ID", "unconfigured")
        self._require_key = llm_call is None
        self.llm_call = llm_call or self._provider_call
        self.registry_en = registry_en or {}

    def _provider_call(self, prompt: str, model_id: str) -> str:
        base_url = config.env("LLM_BASE_URL")
        key = config.env("LLM_API_KEY")
        if not base_url or not key:
            raise RuntimeError("LLM_BASE_URL / LLM_API_KEY not configured")
        response = requests.post(
            base_url,
            timeout=30,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model_id,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]

    def cache_key(self, endpoint: dict[str, Any]) -> str:
        return f"{endpoint.get('content_hash', '')}|{PROMPT_VERSION}|{self.model_id}"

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
        if self._require_key and not (
            config.env("LLM_BASE_URL") and config.env("LLM_API_KEY")
        ):
            return None
        key = self.cache_key(endpoint)
        if key in self.cache:
            info("enrich_cache_hit", cache_key=key)
            return self.cache[key]["result"]
        try:
            payload = json.loads(
                self.llm_call(self._render_prompt(endpoint), self.model_id)
            )
        except Exception as exc:
            warn("enrich_llm_error", error=str(exc), action="stage1_fallback")
            return None
        errors = llm_output_errors(payload)
        if errors:
            warn("enrich_schema_error", errors=errors, action="stage1_fallback")
            return None
        valid = set(self.tax.get("sectors", []))
        if payload["primary_domain"] not in valid:
            warn("enrich_unknown_category", category=payload["primary_domain"])
            return None
        payload["secondary_domains"] = [
            s for s in payload["secondary_domains"] if s in valid
        ]
        payload["confidence"] = max(0.0, min(1.0, float(payload["confidence"])))
        self.cache[key] = {"cache_key": key, "result": payload}
        return payload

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
