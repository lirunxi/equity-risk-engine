from pathlib import Path
from typing import Any

import pytest

from equity_risk_engine.domain.portfolio_intent import (
    RetailPortfolioIntent,
    RetailPortfolioIntentError,
    RetailWeightRow,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.testing.catalog import (
    FixtureCategory,
    SyntheticCatalogError,
    SyntheticFixtureCatalog,
    require_shareable_evidence,
)


def _assert_code(expected: str, call: Any) -> SyntheticCatalogError:
    with pytest.raises(SyntheticCatalogError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_catalog_is_complete_closed_and_content_addressed(
    m1_010_fixture: dict[str, Any],
) -> None:
    catalog = SyntheticFixtureCatalog.from_mapping(m1_010_fixture)

    assert tuple(case.category for case in catalog.cases) == tuple(FixtureCategory)
    assert len(catalog.cases) == 16
    assert catalog.catalog_id == m1_010_fixture["expected_catalog_id"]
    assert all(not case.network_allowed for case in catalog.cases)
    assert all(case.synthetic_shareable for case in catalog.cases)


def test_catalog_rejects_missing_category_and_unsafe_path(
    m1_010_fixture: dict[str, Any],
) -> None:
    missing = dict(m1_010_fixture)
    missing["cases"] = list(m1_010_fixture["cases"][:-1])
    _assert_code(
        "SYNTHETIC_CATALOG_INCOMPLETE",
        lambda: SyntheticFixtureCatalog.from_mapping(missing),
    )

    unsafe = dict(m1_010_fixture)
    cases = [dict(case) for case in m1_010_fixture["cases"]]
    cases[0]["source_paths"] = ["../private.json"]
    unsafe["cases"] = cases
    _assert_code(
        "SYNTHETIC_FIXTURE_PATH_INVALID",
        lambda: SyntheticFixtureCatalog.from_mapping(unsafe),
    )


def test_catalog_invalid_intent_code_matches_actual_contract_outcome(
    m1_010_fixture: dict[str, Any],
) -> None:
    catalog = SyntheticFixtureCatalog.from_mapping(m1_010_fixture)
    invalid_case = next(
        case for case in catalog.cases if case.category is FixtureCategory.INVALID_RETAIL_INTENT
    )
    with pytest.raises(RetailPortfolioIntentError) as captured:
        RetailPortfolioIntent(
            "100",
            (RetailWeightRow("AAA", "0.4"), RetailWeightRow("BBB", "0.4")),
        )
    assert captured.value.code == FailureCode("RETAIL_INTENT_WEIGHT_TOTAL")
    assert captured.value.code in invalid_case.expected_codes


def test_every_catalog_source_is_shareable_text(
    m1_010_fixture: dict[str, Any],
) -> None:
    catalog = SyntheticFixtureCatalog.from_mapping(m1_010_fixture)
    repository_root = Path(__file__).parents[3]
    unique_paths = sorted({path for case in catalog.cases for path in case.source_paths})
    evidence = {path: (repository_root / path).read_bytes() for path in unique_paths}

    assert require_shareable_evidence(evidence).startswith("sha256-")


def test_shareable_scan_rejects_secret_private_path_and_licensed_payload() -> None:
    unsafe_values = (
        b"Authorization: Bearer secret-value",
        b'{"Authorization":"Bearer secret-value"}',
        b'api_token="secret-value"',
        b'{"api_key":"secret-value"}',
        b"/Users/example/private-portfolio.csv",
        b"/home/example/private-portfolio.csv",
        b'"raw_licensed_provider_payload":"not-shareable"',
    )
    for content in unsafe_values:
        _assert_code(
            "SYNTHETIC_EVIDENCE_UNSAFE",
            lambda content=content: require_shareable_evidence(
                {"tests/fixtures/example.json": content}
            ),
        )
