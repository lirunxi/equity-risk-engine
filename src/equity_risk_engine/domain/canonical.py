"""Canonical JSON, content identity, and semantic collection ordering."""

import json
import math
from collections.abc import Callable, Hashable, Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any, TypeAlias, TypeVar, cast

from equity_risk_engine.domain.decimal_values import canonical_decimal
from equity_risk_engine.domain.market_time import canonical_instant

JSONScalar: TypeAlias = None | bool | int | float | str
JSONValue: TypeAlias = JSONScalar | list["JSONValue"] | dict[str, "JSONValue"]

_Item = TypeVar("_Item")
_Key = TypeVar("_Key", bound=Hashable)


def _canonical_value(value: object) -> JSONValue:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("computed float must be finite")
        return value
    if isinstance(value, Decimal):
        return canonical_decimal(value)
    if isinstance(value, datetime):
        return canonical_instant(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        output: dict[str, JSONValue] = {}
        for key, item in cast(Mapping[object, object], value).items():
            if not isinstance(key, str):
                raise ValueError("object keys must be strings")
            output[key] = _canonical_value(item)
        return output
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    raise ValueError("value type is not supported")


def canonical_json(value: object) -> str:
    """Return the accepted no-newline canonical JSON identity preimage."""

    try:
        rendered = json.dumps(
            _canonical_value(value),
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        rendered.encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("canonical JSON value is invalid") from exc
    return rendered


def canonical_json_bytes(value: object) -> bytes:
    """Return the canonical UTF-8 identity preimage without BOM or trailing newline."""

    return canonical_json(value).encode("utf-8")


def canonical_sha256_id(value: object) -> str:
    """Return a lowercase content identifier over the canonical UTF-8 preimage."""

    digest = sha256(canonical_json_bytes(value)).hexdigest()
    return f"sha256-{digest}"


def canonical_order(items: Iterable[_Item], *, key: Callable[[_Item], _Key]) -> tuple[_Item, ...]:
    """Sort by one stable business key and reject duplicate keys."""

    keyed_items: list[tuple[_Key, _Item]] = []
    seen: set[_Key] = set()
    for item in items:
        item_key = key(item)
        try:
            if item_key in seen:
                raise ValueError("canonical order keys must be unique")
            seen.add(item_key)
        except TypeError as exc:
            raise ValueError("canonical order keys must be hashable") from exc
        keyed_items.append((item_key, item))

    try:
        keyed_items.sort(key=lambda keyed_item: cast(Any, keyed_item[0]))
    except TypeError as exc:
        raise ValueError("canonical order keys must be mutually orderable") from exc
    return tuple(item for _, item in keyed_items)
