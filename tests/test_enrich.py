import json

from src.enrich import Enricher, llm_output_errors
from src.models import new_endpoint


def _payload(**overrides):
    base = {
        "normalized_institution": "Instituția X",
        "normalized_institution_en": "Institution X",
        "primary_domain": "finance",
        "secondary_domains": ["administration"],
        "domain_tags_en": ["Finance", "Administration"],
        "confidence": 0.9,
        "summary": "Sumar scurt.",
        "summary_en": "Short summary.",
    }
    base.update(overrides)
    return json.dumps(base)


def test_secret_alias_mapping(monkeypatch, tmp_path):
    for name in (
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "LLM_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_API_KEY", "gemini-label-key")
    monkeypatch.setenv("LLM_PROVIDER2", "groq")
    monkeypatch.setenv("LLM_API_KEY2", "groq-label-key")
    enricher = Enricher(
        llm_call=lambda p, m: _payload(), cache_path=tmp_path / "c.jsonl"
    )
    providers = {p["name"]: p["key"] for p in enricher.available_providers()}
    assert providers["gemini"] == "gemini-label-key"
    assert providers["groq"] == "groq-label-key"


def test_high_confidence_deterministic_skips_llm():
    calls = []
    ep = new_endpoint(
        url="https://example.org/buget",
        title="Buget DLAF",
        description="Bugetul Departamentului pentru Lupta Antifraudă",
        institution_raw="Departamentul pentru Lupta Antifraudă",
        sector_tags=["finante"],
    )
    enricher = Enricher(llm_call=lambda p, m: calls.append((p, m)) or _payload())
    result = enricher.enrich(ep)
    assert calls == []
    assert "finance" in result["sector_tags"]


def test_schema_and_confidence_clamp(tmp_path):
    raw = json.loads(_payload(confidence=1.5))
    assert llm_output_errors(raw) == []
    ep = new_endpoint(
        url="https://example.org/clamp", title="Misterios", description=""
    )
    enricher = Enricher(
        llm_call=lambda p, m: json.dumps(raw), cache_path=tmp_path / "cache.jsonl"
    )
    enricher.enrich(ep, force_llm=True)
    assert list(enricher.cache.values())[0]["result"]["confidence"] == 1.0
    assert llm_output_errors({"primary_domain": "finance"})


def test_unknown_category_falls_back_and_routes_to_review():
    ep = new_endpoint(url="https://example.org/x", title="Misterios", description="")
    enricher = Enricher(llm_call=lambda p, m: _payload(primary_domain="made-up"))
    result = enricher.enrich(ep, force_llm=True)
    assert "other" in result["sector_tags"]
    assert result["review_status"] == "needs_review"
    assert result["provenance"]["prompt_version"] == "stage1_rules"


def test_cache_avoids_second_llm_call(tmp_path):
    ep = new_endpoint(url="https://example.org/y", title="Misterios", description="")
    calls = []
    cache = tmp_path / "cache.jsonl"
    first = Enricher(
        llm_call=lambda p, m: calls.append(1) or _payload(), cache_path=cache
    )
    first.enrich(ep, force_llm=True)
    first.flush_cache()
    second = Enricher(
        llm_call=lambda p, m: calls.append(1) or _payload(), cache_path=cache
    )
    second.enrich(ep, force_llm=True)
    assert len(calls) == 1
