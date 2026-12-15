from src import config
from src.models import new_endpoint
from src.normalize import deterministic_enrichment, infer_sectors, normalize_institution


def test_diacritics_preserved():
    assert normalize_institution("  Ministerul Sănătății  ") == "Ministerul Sănătății"


def test_alias_mapping():
    aliases = config.taxonomy()["institution_aliases"]
    assert (
        normalize_institution("ministerul-sanatatii", aliases) == "Ministerul Sănătății"
    )


def test_sector_from_group_and_keywords():
    tax = config.taxonomy()
    primary, secondary = infer_sectors("achizitii publice SEAP", ["finante"], tax)
    assert "procurement" in {primary, *secondary}


def test_golden_set_deterministic_baseline(golden_set):
    tax = config.taxonomy()
    correct = 0
    for row in golden_set:
        ep = new_endpoint(
            url=f"https://example.org/dataset/{row['title']}",
            title=row["title"],
            description=row["notes"],
            institution_raw=row["organization"],
            sector_tags=[],
        )
        # Simulate CKAN group metadata by injecting the group into the text path.
        ep["description"] = row["notes"] + " " + " ".join(row["groups"])
        result = deterministic_enrichment(ep, tax)
        if result["primary_domain"] == row["expected_primary_domain"]:
            correct += 1
    recall = correct / len(golden_set)
    assert recall >= 0.6, f"deterministic baseline recall {recall:.2%}"
