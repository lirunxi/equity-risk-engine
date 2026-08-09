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


@pytest.fixture(scope="session")
def m1_003_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_003_retail_portfolio_intent.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-003 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_004_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_004_quantity_portfolio.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-004 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_005_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_005_acquisition_contract.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-005 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_006_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_006_snapshots.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-006 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_007_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_007_result_seal.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-007 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_008_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_008_workflow_api.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-008 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_009_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_009_presentation.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-009 fixture root must be an object")
    return cast(dict[str, Any], loaded)


@pytest.fixture(scope="session")
def m1_010_fixture() -> dict[str, Any]:
    fixture_path = Path(__file__).parent / "fixtures" / "m1_010_synthetic_catalog.v1.json"
    loaded = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("M1-010 fixture root must be an object")
    return cast(dict[str, Any], loaded)
