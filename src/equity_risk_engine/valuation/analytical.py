"""Valuation-owned signed-dollar exposure inputs for analytical risk methods."""

import math
import re
from dataclasses import dataclass
from typing import Final

from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.valuation.retail import (
    RETAIL_VALUATION_ORIGIN_POLICY_ID,
    RetailValuationOrigin,
)

ANALYTICAL_EXPOSURE_VECTOR_POLICY_ID: Final = "ANALYTICAL_EXPOSURE_VECTOR_V1"
UNKNOWN_GROUP_ID: Final = "UNKNOWN"

_DIGEST = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)


class AnalyticalExposureError(ValueError):
    """Stable typed failure at the analytical-exposure boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> AnalyticalExposureError:
    return AnalyticalExposureError(FailureCode(code), field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("ANALYTICAL_EXPOSURE_IDENTIFIER_INVALID", field) from None


def _digest(value: object, *, field: str) -> str:
    if type(value) is not str or _DIGEST.fullmatch(value) is None:
        raise _error("ANALYTICAL_EXPOSURE_LINEAGE_INVALID", field)
    return value


def _identifiers(value: object, *, field: str, unique: bool) -> tuple[str, ...]:
    if type(value) is not tuple or not value:
        raise _error("ANALYTICAL_EXPOSURE_VECTOR_INVALID", field)
    checked = tuple(_identifier(item, field=field) for item in value)
    if unique and len(set(checked)) != len(checked):
        raise _error("ANALYTICAL_EXPOSURE_VECTOR_INVALID", field)
    return checked


def _finite_float(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error("ANALYTICAL_EXPOSURE_NUMERICAL_INVALID", field)
    return 0.0 if value == 0.0 else value


@dataclass(frozen=True, slots=True, init=False)
class AnalyticalExposureInput:
    """One exact ordered signed USD exposure vector produced by valuation.

    ``ordered_group_ids`` is attribution metadata aligned with the vector. The current
    retail boundary has no governed classification taxonomy, so its builder assigns
    the explicit ``UNKNOWN`` group rather than inferring a provider classification.
    """

    portfolio_snapshot_id: str
    valuation_policy_id: str
    currency: str
    current_value: float
    ordered_risk_factor_ids: tuple[str, ...]
    signed_dollar_exposures: tuple[float, ...]
    ordered_group_ids: tuple[str, ...]
    gross_market_exposure: float
    exposure_vector_hash: str

    def __init__(
        self,
        *,
        portfolio_snapshot_id: object,
        valuation_policy_id: object,
        currency: object,
        current_value: object,
        ordered_risk_factor_ids: object,
        signed_dollar_exposures: object,
        ordered_group_ids: object | None = None,
    ) -> None:
        if currency != "USD" or type(currency) is not str:
            raise _error("ANALYTICAL_EXPOSURE_CURRENCY_INVALID", "currency")
        factors = _identifiers(
            ordered_risk_factor_ids,
            field="ordered_risk_factor_ids",
            unique=True,
        )
        if type(signed_dollar_exposures) is not tuple or len(signed_dollar_exposures) != len(
            factors
        ):
            raise _error("ANALYTICAL_EXPOSURE_VECTOR_INVALID", "signed_dollar_exposures")
        exposures = tuple(
            _finite_float(value, field="signed_dollar_exposures")
            for value in signed_dollar_exposures
        )
        groups = (
            (UNKNOWN_GROUP_ID,) * len(factors)
            if ordered_group_ids is None
            else _identifiers(ordered_group_ids, field="ordered_group_ids", unique=False)
        )
        if len(groups) != len(factors):
            raise _error("ANALYTICAL_EXPOSURE_VECTOR_INVALID", "ordered_group_ids")
        checked_current_value = _finite_float(current_value, field="current_value")
        try:
            gross = math.fsum(abs(value) for value in exposures)
        except (OverflowError, ValueError):
            raise _error(
                "ANALYTICAL_EXPOSURE_NUMERICAL_INVALID",
                "gross_market_exposure",
            ) from None
        if not math.isfinite(gross):
            raise _error("ANALYTICAL_EXPOSURE_NUMERICAL_INVALID", "gross_market_exposure")

        checked_snapshot = _digest(portfolio_snapshot_id, field="portfolio_snapshot_id")
        checked_policy = _identifier(valuation_policy_id, field="valuation_policy_id")
        vector_payload = {
            "currency": "USD",
            "ordered_risk_factor_ids": list(factors),
            "signed_dollar_exposures": list(exposures),
            "vector_policy_id": ANALYTICAL_EXPOSURE_VECTOR_POLICY_ID,
        }
        object.__setattr__(self, "portfolio_snapshot_id", checked_snapshot)
        object.__setattr__(self, "valuation_policy_id", checked_policy)
        object.__setattr__(self, "currency", "USD")
        object.__setattr__(self, "current_value", checked_current_value)
        object.__setattr__(self, "ordered_risk_factor_ids", factors)
        object.__setattr__(self, "signed_dollar_exposures", exposures)
        object.__setattr__(self, "ordered_group_ids", groups)
        object.__setattr__(self, "gross_market_exposure", gross)
        object.__setattr__(self, "exposure_vector_hash", canonical_sha256_id(vector_payload))

    @classmethod
    def from_retail_origin(cls, origin: object) -> "AnalyticalExposureInput":
        """Use the origin's frozen allocation dollars in its canonical factor order."""

        if type(origin) is not RetailValuationOrigin:
            raise _error("ANALYTICAL_EXPOSURE_ORIGIN_INVALID", "origin")
        try:
            current_value = float(origin.current_value)
            exposures = tuple(float(row.allocation_amount) for row in origin.holdings)
        except (TypeError, ValueError, OverflowError):
            raise _error("ANALYTICAL_EXPOSURE_NUMERICAL_INVALID", "origin") from None
        return cls(
            portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
            valuation_policy_id=RETAIL_VALUATION_ORIGIN_POLICY_ID,
            currency="USD",
            current_value=current_value,
            ordered_risk_factor_ids=tuple(row.security_id for row in origin.holdings),
            signed_dollar_exposures=exposures,
            ordered_group_ids=(UNKNOWN_GROUP_ID,) * len(origin.holdings),
        )

    def vector_payload(self) -> dict[str, object]:
        """Return the exact exposure-vector hash preimage."""

        return {
            "currency": self.currency,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "signed_dollar_exposures": list(self.signed_dollar_exposures),
            "vector_policy_id": ANALYTICAL_EXPOSURE_VECTOR_POLICY_ID,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {
            "currency": self.currency,
            "current_value": self.current_value,
            "exposure_vector_hash": self.exposure_vector_hash,
            "gross_market_exposure": self.gross_market_exposure,
            "ordered_group_ids": list(self.ordered_group_ids),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "signed_dollar_exposures": list(self.signed_dollar_exposures),
            "valuation_policy_id": self.valuation_policy_id,
            "vector_policy_id": ANALYTICAL_EXPOSURE_VECTOR_POLICY_ID,
        }


__all__ = [
    "ANALYTICAL_EXPOSURE_VECTOR_POLICY_ID",
    "UNKNOWN_GROUP_ID",
    "AnalyticalExposureError",
    "AnalyticalExposureInput",
]
