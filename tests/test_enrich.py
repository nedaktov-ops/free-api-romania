import json

from src.enrich import Enricher, llm_output_errors
from src.models import new_endpoint


def test_high_confidence_deterministic_skips_llm():
    calls = []
    ep = new_endpoint(
        url="https://example.org/buget",
        title="Buget DLAF",
        description="Bugetul Departamentului pentru Lupta Antifraudă",
        institution_raw="Departamentul pentru Lupta Antifraudă",
        sector_tags=["finante"],
    )
    enricher = Enricher(llm_call=lambda p, m: calls.append((p, m)) or "{}")
    result = enricher.enrich(ep)
    assert calls == []
    assert result["sector_tags"] == ["finance"]


def test_llm_output_is_schema_validated_and_confidence_clamped():
    out_of_range = {
        "normalized_institution": "X",
        "primary_domain": "finance",
        "secondary_domains": [],
        "confidence": 1.5,
        "summary": "s",
    }
    assert llm_output_errors(out_of_range) == []  # type check; clamp happens in code
    ep = new_endpoint(
        url="https://example.org/clamp", title="Misterios", description=""
    )
    enricher = Enricher(llm_call=lambda p, m: json.dumps(out_of_range))
    result = enricher.enrich(ep, force_llm=True)
    assert result["provenance"]["prompt_version"] == "v1"
    cached = list(enricher.cache.values())[0]["result"]
    assert cached["confidence"] == 1.0
    assert llm_output_errors({"primary_domain": "finance"})


def test_unknown_category_falls_back_to_deterministic():
    ep = new_endpoint(url="https://example.org/x", title="Misterios", description="")
    payload = json.dumps(
        {
            "normalized_institution": "X",
            "primary_domain": "made-up",
            "secondary_domains": [],
            "confidence": 0.9,
            "summary": "s",
        }
    )
    enricher = Enricher(llm_call=lambda p, m: payload)
    result = enricher.enrich(ep, force_llm=True)
    assert result["sector_tags"] == ["other"]
    assert result["provenance"]["prompt_version"] is None


def test_cache_avoids_second_llm_call(tmp_path):
    ep = new_endpoint(url="https://example.org/y", title="Misterios", description="")
    payload = json.dumps(
        {
            "normalized_institution": "Instituția X",
            "primary_domain": "finance",
            "secondary_domains": ["administration"],
            "confidence": 0.7,
            "summary": "s",
        }
    )
    calls = []

    def call(prompt, model):
        calls.append(1)
        return payload

    cache = tmp_path / "cache.jsonl"
    first = Enricher(llm_call=call, cache_path=cache)
    first.enrich(ep, force_llm=True)
    first.flush_cache()
    second = Enricher(llm_call=call, cache_path=cache)
    second.enrich(ep, force_llm=True)
    assert len(calls) == 1
