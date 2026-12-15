import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def golden_set():
    path = ROOT / "tests" / "fixtures" / "golden_set.jsonl"
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.fixture(scope="session")
def datagovro_dcat_payload():
    path = ROOT / "tests" / "fixtures" / "datagovro_dcat_sample.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def datagovro_payload():
    path = ROOT / "tests" / "fixtures" / "datagovro_sample.json"
    return json.loads(path.read_text(encoding="utf-8"))
