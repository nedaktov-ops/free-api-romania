import json

from src.evaluate import _score, load_golden, norm, run_evaluation, token_f1
from src.enrich import Enricher


def test_normalization_and_token_f1():
    assert norm("Sănătății") == norm("sanatatii")
    assert token_f1("buget anual", "buget anual de stat") > 0.6
    assert token_f1("buget anual", "transport public") == 0.0


def test_golden_set_shape():
    rows = load_golden()
    assert len(rows) >= 20
    for row in rows:
        assert {
            "expected_institution",
            "expected_resource_type",
            "expected_domain_tags",
            "expected_summary_ro",
            "expected_summary_en",
        } <= set(row)


def test_score_uses_endpoint_field_names():
    row = load_golden()[0]
    result = {
        "institution_normalized": row["expected_institution"],
        "resource_type": row["expected_resource_type"],
        "domain_tags": row["expected_domain_tags"],
        "summary_ro": row["expected_summary_ro"],
        "summary_en": row["expected_summary_en"],
    }
    assert all(_score(row, result).values())


def test_gate_with_injected_llm(tmp_path):
    payload = json.dumps(
        {
            "normalized_institution": "ANPM",
            "normalized_institution_en": "",
            "primary_domain": "environment",
            "secondary_domains": [],
            "domain_tags_en": ["Environment"],
            "confidence": 0.9,
            "summary": "Măsurători validate ale calității aerului.",
            "summary_en": "Validated air quality measurements.",
        }
    )
    enricher = Enricher(
        llm_call=lambda p, m: payload, cache_path=tmp_path / "cache.jsonl"
    )
    report = run_evaluation(enricher, dry_run=True)
    assert "accuracy" in report
    assert set(report["checks"]) == {"institution", "resource_type", "domain_tags"}
