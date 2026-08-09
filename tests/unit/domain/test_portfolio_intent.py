from dataclasses import FrozenInstanceError
from decimal import ROUND_DOWN, Decimal, localcontext
from typing import Any, cast

import pytest

from equity_risk_engine.domain.canonical import canonical_json
from equity_risk_engine.domain.portfolio_intent import (
    RETAIL_PORTFOLIO_BASE_CURRENCY,
    RETAIL_PORTFOLIO_SCHEMA_VERSION,
    RetailPortfolioIntent,
    RetailPortfolioIntentError,
    RetailWeightRow,
)
from equity_risk_engine.domain.vocabulary import FailureCode


def _rows(values: list[dict[str, str]]) -> tuple[RetailWeightRow, ...]:
    return tuple(RetailWeightRow(value["ticker"], value["weight"]) for value in values)


def _assert_error(expected_code: str, call: Any) -> RetailPortfolioIntentError:
    with pytest.raises(RetailPortfolioIntentError) as captured:
        call()
    assert captured.value.code == FailureCode(expected_code)
    return captured.value


def test_canonical_source_intent_matches_independent_fixture(
    m1_003_fixture: dict[str, Any],
) -> None:
    example = m1_003_fixture["canonical_example"]
    intent = RetailPortfolioIntent(example["portfolio_amount"], _rows(example["holding_rows"]))

    assert intent.intent_schema_version == m1_003_fixture["schema_version"]
    assert intent.base_currency == m1_003_fixture["base_currency"]
    assert intent.intent_schema_version == RETAIL_PORTFOLIO_SCHEMA_VERSION
    assert intent.base_currency == RETAIL_PORTFOLIO_BASE_CURRENCY
    assert [row.lookup_ticker for row in intent.holding_rows] == example["expected_lookup_tickers"]
    assert [str(value) for value in intent.allocation_amounts] == example["expected_allocations"]
    assert canonical_json(intent.canonical_payload()) == example["expected_canonical_json"]
    assert intent.source_intent_id == example["expected_source_intent_id"]


def test_one_and_one_hundred_row_boundaries(m1_003_fixture: dict[str, Any]) -> None:
    one = RetailPortfolioIntent("1", (RetailWeightRow("ONE", "1"),))
    recipe = m1_003_fixture["one_hundred_row_recipe"]
    hundred_rows = tuple(
        RetailWeightRow(f"{recipe['ticker_prefix']}{index:03d}", recipe["weight"])
        for index in range(recipe["count"])
    )
    hundred = RetailPortfolioIntent("100", hundred_rows)

    assert len(one.holding_rows) == 1
    assert len(hundred.holding_rows) == 100
    assert sum(hundred.allocation_amounts, Decimal(0)) == Decimal("100")

    _assert_error(
        "RETAIL_INTENT_HOLDING_COUNT",
        lambda: RetailPortfolioIntent("1", ()),
    )
    for malformed in (None, "rows"):
        _assert_error(
            "RETAIL_INTENT_HOLDING_COUNT",
            lambda malformed=malformed: RetailPortfolioIntent("1", malformed),
        )
    _assert_error(
        "RETAIL_INTENT_HOLDING_COUNT",
        lambda: RetailPortfolioIntent("101", hundred_rows + (RetailWeightRow("LAST", "0.01"),)),
    )


def test_amount_boundaries_are_exact(m1_003_fixture: dict[str, Any]) -> None:
    for value in m1_003_fixture["valid_amounts"]:
        intent = RetailPortfolioIntent(value, (RetailWeightRow("ONE", "1"),))
        assert intent.portfolio_amount == Decimal(value)

    for case in m1_003_fixture["invalid_amounts"]:
        _assert_error(
            case["code"],
            lambda case=case: RetailPortfolioIntent(case["value"], (RetailWeightRow("ONE", "1"),)),
        )

    for value in (1, 1.0, True, None):
        _assert_error(
            "RETAIL_INTENT_AMOUNT_INVALID",
            lambda value=value: RetailPortfolioIntent(value, (RetailWeightRow("ONE", "1"),)),
        )


def test_ticker_contract_is_ascii_exact_and_case_normalized(
    m1_003_fixture: dict[str, Any],
) -> None:
    class StringSubclass(str):
        pass

    assert RetailWeightRow("A", "1").lookup_ticker == "A"
    assert RetailWeightRow("A" * 20, "1").lookup_ticker == "A" * 20
    assert RetailWeightRow("brk.b", "1").lookup_ticker == "BRK.B"
    assert RetailWeightRow("A-B", "1").lookup_ticker == "A-B"

    for value in m1_003_fixture["invalid_tickers"]:
        error = _assert_error(
            "RETAIL_INTENT_TICKER_INVALID",
            lambda value=value: RetailWeightRow(value, "1"),
        )
        if value:
            assert value not in str(error)

    _assert_error(
        "RETAIL_INTENT_TICKER_INVALID",
        lambda: RetailWeightRow(StringSubclass("AAPL"), "1"),
    )


def test_weight_boundaries_and_exact_total(m1_003_fixture: dict[str, Any]) -> None:
    for case in m1_003_fixture["invalid_weights"]:
        _assert_error(
            case["code"],
            lambda case=case: RetailWeightRow("ONE", case["value"]),
        )

    for value in (1, 0.5, True, None):
        _assert_error(
            "RETAIL_INTENT_WEIGHT_INVALID",
            lambda value=value: RetailWeightRow("ONE", value),
        )

    for first, second in m1_003_fixture["invalid_totals"]:
        _assert_error(
            "RETAIL_INTENT_WEIGHT_TOTAL",
            lambda first=first, second=second: RetailPortfolioIntent(
                "100",
                (RetailWeightRow("LEFT", first), RetailWeightRow("RIGHT", second)),
            ),
        )


def test_duplicate_lookup_ticker_fails_before_total(
    m1_003_fixture: dict[str, Any],
) -> None:
    rows = _rows(m1_003_fixture["duplicate_lookup_rows"])
    error = _assert_error(
        "RETAIL_INTENT_DUPLICATE_TICKER",
        lambda: RetailPortfolioIntent("100", rows),
    )

    assert error.row_index == 1
    assert "AAPL" not in str(error)


def test_exact_allocations_ignore_ambient_decimal_context(
    m1_003_fixture: dict[str, Any],
) -> None:
    example = m1_003_fixture["ambient_context_example"]
    reference = RetailPortfolioIntent(example["portfolio_amount"], _rows(example["holding_rows"]))

    with localcontext() as context:
        context.prec = 6
        context.rounding = ROUND_DOWN
        constrained = RetailPortfolioIntent(
            example["portfolio_amount"], _rows(example["holding_rows"])
        )

    assert [str(value) for value in reference.allocation_amounts] == example["expected_allocations"]
    assert constrained.allocation_amounts == reference.allocation_amounts
    assert constrained.source_intent_id == reference.source_intent_id
    assert sum(reference.allocation_amounts, Decimal(0)) == reference.portfolio_amount


def test_source_identity_preserves_submission_and_correction_semantics() -> None:
    lower = RetailPortfolioIntent("100.00", (RetailWeightRow("aapl", "1.000"),))
    upper = RetailPortfolioIntent("1e2", (RetailWeightRow("AAPL", "1"),))

    assert lower.holding_rows[0].lookup_ticker == upper.holding_rows[0].lookup_ticker
    assert lower.source_intent_id != upper.source_intent_id

    original = RetailPortfolioIntent(
        "100",
        (RetailWeightRow("A", "0.6"), RetailWeightRow("B", "0.4")),
    )
    reordered = RetailPortfolioIntent(
        "100",
        (RetailWeightRow("B", "0.4"), RetailWeightRow("A", "0.6")),
    )
    corrected = RetailPortfolioIntent(
        "100",
        (RetailWeightRow("A", "0.7"), RetailWeightRow("B", "0.3")),
    )

    assert original.source_intent_id != reordered.source_intent_id
    assert original.source_intent_id != corrected.source_intent_id


def test_intent_and_rows_are_immutable_and_payload_is_defensive() -> None:
    row = RetailWeightRow("ONE", "1")
    intent = RetailPortfolioIntent("100", (row,))

    with pytest.raises(FrozenInstanceError):
        row.entered_ticker = "TWO"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        intent.portfolio_amount = Decimal("200")  # type: ignore[misc]

    payload = intent.canonical_payload()
    payload["portfolio_amount"] = Decimal("999")
    assert intent.source_intent_id == RetailPortfolioIntent("100", (row,)).source_intent_id


def test_exact_row_type_and_validation_precedence_fail_closed() -> None:
    class RowSubclass(RetailWeightRow):
        pass

    valid = RetailWeightRow("ONE", "1")
    subclass = RowSubclass("ONE", "1")
    _assert_error(
        "RETAIL_INTENT_AMOUNT_INVALID",
        lambda: RetailPortfolioIntent("bad", (cast(RetailWeightRow, object()),)),
    )
    _assert_error(
        "RETAIL_INTENT_ROW_INVALID",
        lambda: RetailPortfolioIntent("1", (cast(RetailWeightRow, object()),)),
    )
    _assert_error(
        "RETAIL_INTENT_ROW_INVALID",
        lambda: RetailPortfolioIntent("1", (subclass,)),
    )
    assert RetailPortfolioIntent("1", (valid,)).holding_rows == (valid,)


def test_unsupported_and_ambiguous_candidates_remain_unresolved(
    m1_003_fixture: dict[str, Any],
) -> None:
    for case in m1_003_fixture["resolution_handoff_cases"]:
        intent = RetailPortfolioIntent("100", (RetailWeightRow(case["ticker"], "1"),))
        row = intent.holding_rows[0]

        assert row.entered_ticker == case["ticker"]
        assert row.lookup_ticker == case["lookup_ticker"]
        assert case["m1_003_state"] == "UNRESOLVED_SOURCE_INTENT"
        assert case["future_synthetic_outcome"] in {"UNSUPPORTED", "AMBIGUOUS"}
        assert not hasattr(row, "security_id")
        assert not hasattr(row, "provider_resolution_id")
        assert "security_id" not in canonical_json(intent.canonical_payload())
