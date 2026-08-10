import math
from dataclasses import FrozenInstanceError
from decimal import Decimal

import numpy as np
import pytest

from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.valuation.analytical import (
    ANALYTICAL_EXPOSURE_VECTOR_POLICY_ID,
    UNKNOWN_GROUP_ID,
    AnalyticalExposureError,
    AnalyticalExposureInput,
)
from equity_risk_engine.valuation.retail import (
    RETAIL_VALUATION_ORIGIN_POLICY_ID,
    RetailValuationOrigin,
    RetailValuationOriginHolding,
)

SHA_1 = "sha256-" + "1" * 64


def _exposure(
    *,
    current_value: float = 100.0,
    factors: tuple[str, ...] = ("risk-a", "risk-b"),
    values: tuple[float, ...] = (120.0, -20.0),
    groups: tuple[str, ...] | None = ("GROWTH", UNKNOWN_GROUP_ID),
) -> AnalyticalExposureInput:
    return AnalyticalExposureInput(
        portfolio_snapshot_id=SHA_1,
        valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
        currency="USD",
        current_value=current_value,
        ordered_risk_factor_ids=factors,
        signed_dollar_exposures=values,
        ordered_group_ids=groups,
    )


def test_signed_exposure_reconciles_current_gross_order_groups_and_hash() -> None:
    exposure = _exposure()

    assert exposure.current_value == 100.0
    assert exposure.signed_dollar_exposures == (120.0, -20.0)
    assert exposure.gross_market_exposure == 140.0
    assert exposure.ordered_group_ids == ("GROWTH", UNKNOWN_GROUP_ID)
    assert exposure.exposure_vector_hash == canonical_sha256_id(exposure.vector_payload())
    assert exposure.canonical_payload()["vector_policy_id"] == (
        ANALYTICAL_EXPOSURE_VECTOR_POLICY_ID
    )
    assert exposure.canonical_payload()["currency"] == "USD"
    assert exposure.exposure_vector_hash != _exposure(values=(120.0, -19.0)).exposure_vector_hash
    assert (
        exposure.exposure_vector_hash
        != _exposure(factors=("risk-b", "risk-a"), values=(-20.0, 120.0)).exposure_vector_hash
    )


@pytest.mark.parametrize("current_value", (0.0, -25.0))
def test_zero_and_negative_current_value_leave_absolute_dollar_exposure_valid(
    current_value: float,
) -> None:
    exposure = _exposure(current_value=current_value)
    assert exposure.current_value == current_value
    assert exposure.gross_market_exposure == 140.0


def test_missing_group_classification_fails_visible_to_unknown() -> None:
    exposure = _exposure(groups=None)
    assert exposure.ordered_group_ids == (UNKNOWN_GROUP_ID, UNKNOWN_GROUP_ID)


@pytest.mark.parametrize(
    ("override", "expected"),
    (
        ({"currency": "CAD"}, "ANALYTICAL_EXPOSURE_CURRENCY_INVALID"),
        ({"current_value": math.inf}, "ANALYTICAL_EXPOSURE_NUMERICAL_INVALID"),
        ({"current_value": np.float64(100.0)}, "ANALYTICAL_EXPOSURE_NUMERICAL_INVALID"),
        (
            {"signed_dollar_exposures": (1.0, math.nan)},
            "ANALYTICAL_EXPOSURE_NUMERICAL_INVALID",
        ),
        (
            {"signed_dollar_exposures": (np.float64(1.0), 2.0)},
            "ANALYTICAL_EXPOSURE_NUMERICAL_INVALID",
        ),
        (
            {"ordered_risk_factor_ids": ("risk-a", "risk-a")},
            "ANALYTICAL_EXPOSURE_VECTOR_INVALID",
        ),
        ({"ordered_group_ids": ("ONLY-ONE",)}, "ANALYTICAL_EXPOSURE_VECTOR_INVALID"),
    ),
)
def test_strict_exposure_boundary_rejects_invalid_or_non_python_values(
    override: dict[str, object],
    expected: str,
) -> None:
    values: dict[str, object] = {
        "portfolio_snapshot_id": SHA_1,
        "valuation_policy_id": "SYNTHETIC_ANALYTICAL_VALUATION_V1",
        "currency": "USD",
        "current_value": 100.0,
        "ordered_risk_factor_ids": ("risk-a", "risk-b"),
        "signed_dollar_exposures": (60.0, 40.0),
        "ordered_group_ids": ("A", "B"),
    }
    with pytest.raises(AnalyticalExposureError) as captured:
        AnalyticalExposureInput(**{**values, **override})
    assert captured.value.code == FailureCode(expected)


def test_retail_origin_builder_uses_canonical_allocation_dollars_and_unknown_groups() -> None:
    """Exercise the strict origin adapter without duplicating M2's large provider fixture."""

    snapshot = object.__new__(RetailPortfolioSnapshot)
    object.__setattr__(snapshot, "portfolio_snapshot_id", SHA_1)
    holdings = (
        RetailValuationOriginHolding(
            security_id="risk-a",
            user_ticker="AAA",
            provider_resolution_id="resolution-a",
            allocation_amount=Decimal("60"),
            weight=Decimal("0.6"),
            approved_current_mark=Decimal("12"),
            origin_adjusted_close=Decimal("11"),
            raw_source_revision_id="revision-a",
            data_vintage_id="vintage-a",
        ),
        RetailValuationOriginHolding(
            security_id="risk-b",
            user_ticker="BBB",
            provider_resolution_id="resolution-b",
            allocation_amount=Decimal("40"),
            weight=Decimal("0.4"),
            approved_current_mark=Decimal("20"),
            origin_adjusted_close=Decimal("19"),
            raw_source_revision_id="revision-b",
            data_vintage_id="vintage-b",
        ),
    )
    origin = object.__new__(RetailValuationOrigin)
    object.__setattr__(origin, "portfolio_snapshot", snapshot)
    object.__setattr__(origin, "current_value", Decimal("100"))
    object.__setattr__(origin, "holdings", holdings)

    exposure = AnalyticalExposureInput.from_retail_origin(origin)

    assert exposure.portfolio_snapshot_id == SHA_1
    assert exposure.valuation_policy_id == RETAIL_VALUATION_ORIGIN_POLICY_ID
    assert exposure.current_value == 100.0
    assert exposure.ordered_risk_factor_ids == ("risk-a", "risk-b")
    assert exposure.signed_dollar_exposures == (60.0, 40.0)
    assert exposure.ordered_group_ids == (UNKNOWN_GROUP_ID, UNKNOWN_GROUP_ID)
    assert exposure.gross_market_exposure == 100.0


def test_exposure_is_immutable_and_owns_no_marks_quantities_or_model_state() -> None:
    exposure = _exposure()
    with pytest.raises(FrozenInstanceError):
        exposure.current_value = 200.0  # type: ignore[misc]
    for forbidden in (
        "marks",
        "quantities",
        "covariance",
        "scenario_pnl",
        "portfolio_pnl",
        "provider",
        "report",
    ):
        assert not hasattr(exposure, forbidden)
