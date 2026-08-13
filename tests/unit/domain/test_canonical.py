from collections.abc import Hashable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any, cast

import pytest

from equity_risk_engine.domain.canonical import (
    canonical_json,
    canonical_json_bytes,
    canonical_order,
    canonical_sha256_id,
)
from equity_risk_engine.domain.market_time import parse_aware_instant


@dataclass(frozen=True, slots=True)
class FixturePosition:
    security_id: str
    weight: Decimal


def _canonical_payload(fixture: dict[str, Any], *, reverse: bool = False) -> dict[str, object]:
    rows = fixture["positions"]
    positions = [FixturePosition(row["security_id"], Decimal(row["weight"])) for row in rows]
    if reverse:
        positions.reverse()
    ordered = canonical_order(positions, key=lambda position: position.security_id)

    return {
        "schema_version": fixture["schema_version"],
        "as_of": parse_aware_instant(fixture["as_of"]),
        "trading_date": date.fromisoformat(fixture["trading_date"]),
        "cash": Decimal(fixture["cash"]),
        "computed_ratio": fixture["computed_ratio"],
        "positions": [
            {"security_id": position.security_id, "weight": position.weight} for position in ordered
        ],
    }


def test_canonical_json_and_hash_match_fixed_fixture(m1_001_fixture: dict[str, Any]) -> None:
    fixture = m1_001_fixture["canonical"]
    payload = _canonical_payload(fixture)

    assert canonical_json(payload) == fixture["expected_json"]
    assert canonical_json_bytes(payload) == fixture["expected_json"].encode("utf-8")
    assert not canonical_json_bytes(payload).startswith(b"\xef\xbb\xbf")
    assert not canonical_json_bytes(payload).endswith(b"\n")
    assert canonical_sha256_id(payload) == fixture["expected_id"]


def test_canonical_order_removes_input_order_from_identity(
    m1_001_fixture: dict[str, Any],
) -> None:
    fixture = m1_001_fixture["canonical"]

    assert canonical_sha256_id(_canonical_payload(fixture)) == canonical_sha256_id(
        _canonical_payload(fixture, reverse=True)
    )


def test_business_value_change_changes_identity(m1_001_fixture: dict[str, Any]) -> None:
    fixture = m1_001_fixture["canonical"]
    original = _canonical_payload(fixture)
    changed = _canonical_payload(fixture)
    changed_positions = changed["positions"]
    assert isinstance(changed_positions, list)
    first_position = changed_positions[0]
    assert isinstance(first_position, dict)
    first_position["weight"] = Decimal("0.41")

    assert canonical_sha256_id(changed) != canonical_sha256_id(original)


def test_array_order_is_semantic_and_preserved() -> None:
    assert canonical_json(["second", "first"]) == '["second","first"]'


def test_canonical_json_encodes_generic_mappings_without_changing_canonical_bytes() -> None:
    payload = MappingProxyType(
        {
            "z": (Decimal("1.2300"), date(2026, 1, 2)),
            "a": {"finite": -0.0},
        }
    )

    assert canonical_json(payload) == ('{"a":{"finite":-0.0},"z":["1.23","2026-01-02"]}')


def test_duplicate_canonical_order_key_fails() -> None:
    positions = (
        FixturePosition("SEC-A", Decimal("0.4")),
        FixturePosition("SEC-A", Decimal("0.6")),
    )

    with pytest.raises(ValueError, match="unique"):
        canonical_order(positions, key=lambda position: position.security_id)


def test_canonical_order_evaluates_each_business_key_once() -> None:
    positions = (
        FixturePosition("SEC-B", Decimal("0.6")),
        FixturePosition("SEC-A", Decimal("0.4")),
    )
    calls: list[str] = []

    def observed_key(position: FixturePosition) -> str:
        calls.append(position.security_id)
        return position.security_id

    ordered = canonical_order(positions, key=observed_key)

    assert tuple(position.security_id for position in ordered) == ("SEC-A", "SEC-B")
    assert calls == ["SEC-B", "SEC-A"]


def test_invalid_canonical_order_keys_fail_deterministically() -> None:
    with pytest.raises(ValueError, match="hashable"):
        canonical_order((["SEC-A"], ["SEC-B"]), key=lambda value: cast(Hashable, value))

    with pytest.raises(ValueError, match="mutually orderable"):
        canonical_order(("SEC-A", 1), key=lambda value: value)


@pytest.mark.parametrize(
    "value",
    [
        {1: "non-string key"},
        {"value": float("nan")},
        {"value": float("inf")},
        {"value": datetime(2026, 1, 2, 3, 4, 5)},
        {"value": object()},
        {"value": "\ud800"},
    ],
)
def test_invalid_canonical_values_fail(value: object) -> None:
    with pytest.raises(ValueError, match="canonical JSON"):
        canonical_json(value)


@pytest.mark.parametrize("operation", [canonical_json_bytes, canonical_sha256_id])
def test_byte_and_hash_boundaries_reject_invalid_utf8(
    operation: object,
) -> None:
    with pytest.raises(ValueError, match="canonical JSON"):
        cast(Any, operation)({"value": "\ud800"})
