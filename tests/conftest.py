import json
from pathlib import Path
from typing import Any, cast

import pytest


@pytest.fixture(scope="session")
def m1_001_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_001_domain_primitives.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-001 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_002_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_002_vocabulary.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-002 fixture root must be an object")
    return cast(dict[str, Any], loaded)
