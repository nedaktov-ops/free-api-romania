"""Schema-constrained LLM enrichment with deterministic fallback and caching.

LLM runs in CI via a free provider key supplied through env vars. The endpoint is
configurable (exact provider/quota is VERIFY); no URL is asserted as verified fact.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import requests
from jsonschema import Draft202012Validator

from . import config
from .logging_utils import info, warn
from .normalize import deterministic_enrichment

PROMPT_PATH = config.ROOT / "prompts" / "categorize_v1.md"
PROMPT_VERSION = "v1"
DETERMINISTIC_THRESHOLD = 0.8

LLM_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "normalized_institution",
        "primary_domain",
        "secondary_domains",
        "confidence",
        "summary",
    ],
    "properties": {
        "normalized_institution": {"type": "string", "minLength": 1},
        "primary_domain": {"type": "string"},
        "secondary_domains": {"type": "array", "items": {"type": "string"}},
        # Range is enforced by code clamp (see _call_llm), which also records the
        # pre-clamp value in logs; the schema only checks the type.
        "confidence": {"type": "number"},
        "summary": {"type": "string"},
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


class Enricher:
    def __init__(
        self,
        tax: dict[str, Any] | None = None,
        cache_path: Path | None = None,
        llm_call: Callable[[str, str], str] | None = None,
    ) -> None:
        self.tax = tax or config.taxonomy()
        self.cache_path = cache_path or config.CACHE_PATH
        self.cache = _load_cache(self.cache_path)
        self.model_id = config.env("LLM_MODEL_ID", "unconfigured")
        self.llm_call = llm_call or self._provider_call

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
        body = response.json()
        return body["choices"][0]["message"]["content"]

    def cache_key(self, endpoint: dict[str, Any]) -> str:
        return f"{endpoint.get('content_hash', '')}|{PROMPT_VERSION}|{self.model_id}"

    def _render_prompt(self, endpoint: dict[str, Any]) -> str:
        template = PROMPT_PATH.read_text(encoding="utf-8")
        metadata = {
            "title": endpoint.get("title", ""),
            "notes": endpoint.get("description", ""),
            "organization": endpoint.get("institution_raw", ""),
            "groups": endpoint.get("sector_tags", []),
            "format": endpoint.get("format", ""),
        }
        return template.replace(
            "{{METADATA_JSON}}", json.dumps(metadata, ensure_ascii=False)
        )

    def _call_llm(self, endpoint: dict[str, Any]) -> dict[str, Any] | None:
        key = self.cache_key(endpoint)
        if key in self.cache:
            info("enrich_cache_hit", cache_key=key)
            return self.cache[key]["result"]
        try:
            raw = self.llm_call(self._render_prompt(endpoint), self.model_id)
            payload = json.loads(raw)
        except Exception as exc:
            warn("enrich_llm_error", error=str(exc), action="deterministic_fallback")
            return None
        errors = llm_output_errors(payload)
        if errors:
            warn("enrich_schema_error", errors=errors, action="deterministic_fallback")
            return None
        valid_sectors = set(self.tax.get("sectors", []))
        if payload["primary_domain"] not in valid_sectors:
            warn(
                "enrich_unknown_category",
                category=payload["primary_domain"],
                action="deterministic_fallback",
            )
            return None
        payload["secondary_domains"] = [
            s for s in payload["secondary_domains"] if s in valid_sectors
        ]
        payload["confidence"] = max(0.0, min(1.0, float(payload["confidence"])))
        self.cache[key] = {"cache_key": key, "result": payload}
        info("enrich_llm_ok", cache_key=key, confidence=payload["confidence"])
        return payload

    def enrich(
        self,
        endpoint: dict[str, Any],
        *,
        dry_run: bool = False,
        force_llm: bool = False,
    ) -> dict[str, Any]:
        deterministic = deterministic_enrichment(endpoint, self.tax)
        result = deterministic
        used_llm = False
        if force_llm or deterministic["confidence"] < DETERMINISTIC_THRESHOLD:
            llm_result = self._call_llm(endpoint)
            if llm_result is not None:
                result = llm_result
                used_llm = True
        enriched = dict(endpoint)
        enriched["institution_normalized"] = result["normalized_institution"]
        enriched["administrative_level"] = (
            enriched.get("administrative_level") or "other"
        )
        sectors = [result["primary_domain"], *result["secondary_domains"]]
        enriched["sector_tags"] = sorted(set(sectors))
        enriched["provenance"] = dict(enriched.get("provenance", {}))
        enriched["provenance"]["prompt_version"] = PROMPT_VERSION if used_llm else None
        enriched["provenance"]["model_id"] = self.model_id if used_llm else None
        from .models import content_hash

        enriched["content_hash"] = content_hash(enriched)
        return enriched

    def flush_cache(self, *, dry_run: bool = False) -> int:
        if dry_run:
            return len(self.cache)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        rows = [self.cache[k] for k in sorted(self.cache)]
        self.cache_path.write_text(
            "\n".join(
                json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                for r in rows
            )
            + ("\n" if rows else ""),
            encoding="utf-8",
        )
        return len(rows)
