from decimal import Decimal
from typing import Any

import pytest

from equity_risk_engine.domain.decimal_values import canonical_decimal, parse_exact_decimal


def test_exact_decimals_canonicalize_without_rounding(
    m1_001_fixture: dict[str, Any],
) -> None:
    for source, expected in m1_001_fixture["decimals"]["valid"]:
        assert canonical_decimal(source) == expected

    value = Decimal("1234567890.12345678901234567890")
    parsed = parse_exact_decimal(value)
    assert parsed.as_tuple() == value.as_tuple()
    assert canonical_decimal(parsed) == "1234567890.1234567890123456789"


def test_invalid_decimal_text_fails(m1_001_fixture: dict[str, Any]) -> None:
    for source in m1_001_fixture["decimals"]["invalid_text"]:
        with pytest.raises(ValueError, match="finite exact decimal"):
            parse_exact_decimal(source)


@pytest.mark.parametrize("value", [1, 1.0, True, None])
def test_non_decimal_python_numeric_types_fail(value: object) -> None:
    with pytest.raises(ValueError, match="string or Decimal"):
        parse_exact_decimal(value)


@pytest.mark.parametrize(
    "value",
    [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")],
)
def test_non_finite_decimal_objects_fail(value: Decimal) -> None:
    with pytest.raises(ValueError, match="finite exact decimal"):
        parse_exact_decimal(value)
