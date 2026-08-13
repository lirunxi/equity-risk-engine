"""Exact source-decimal parsing and canonical serialization."""

import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Final

_DECIMAL_TEXT: Final[re.Pattern[str]] = re.compile(
    r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$"
)


def parse_exact_decimal(value: object) -> Decimal:
    """Return a finite exact decimal without accepting binary numeric values."""

    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, str):
        if not value or value.strip() != value or _DECIMAL_TEXT.fullmatch(value) is None:
            raise ValueError("value must be a finite exact decimal")
        try:
            parsed = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("value must be a finite exact decimal") from exc
    else:
        raise ValueError("exact decimal input must be a string or Decimal")

    if not parsed.is_finite():
        raise ValueError("value must be a finite exact decimal")
    if parsed.is_zero():
        return Decimal(0)
    return parsed


@lru_cache(maxsize=4096)
def _cached_canonical_decimal(parsed: Decimal) -> str:
    """Serialize one validated immutable Decimal with bounded exact reuse."""

    if parsed.is_zero():
        return "0"

    rendered = format(parsed, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def canonical_decimal(value: object) -> str:
    """Serialize a finite decimal in minimal non-exponent base-10 form."""

    return _cached_canonical_decimal(parse_exact_decimal(value))
