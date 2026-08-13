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


def _validate_canonical_value(value: object) -> None:
    """Validate the closed value graph without duplicating it in memory."""

    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("computed float must be finite")
        return
    if isinstance(value, Decimal):
        canonical_decimal(value)
        return
    if isinstance(value, datetime):
        canonical_instant(value)
        return
    if isinstance(value, date):
        value.isoformat()
        return
    if isinstance(value, Mapping):
        for key, item in cast(Mapping[object, object], value).items():
            if not isinstance(key, str):
                raise ValueError("object keys must be strings")
            _validate_canonical_value(item)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _validate_canonical_value(item)
        return
    raise ValueError("value type is not supported")


def _canonical_json_default(value: object) -> object:
    """Convert only values the standard encoder cannot emit directly."""

    if isinstance(value, Decimal):
        return canonical_decimal(value)
    if isinstance(value, datetime):
        return canonical_instant(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return dict(cast(Mapping[str, object], value))
    raise TypeError("value type is not supported")


def _render_canonical_json(value: object) -> str:
    """Render one validated canonical preimage before its boundary-specific encoding."""

    try:
        _validate_canonical_value(value)
        return json.dumps(
            value,
            allow_nan=False,
            default=_canonical_json_default,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("canonical JSON value is invalid") from exc


def canonical_json(value: object) -> str:
    """Return the accepted no-newline canonical JSON identity preimage."""

    rendered = _render_canonical_json(value)
    try:
        rendered.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("canonical JSON value is invalid") from exc
    return rendered


def canonical_json_bytes(value: object) -> bytes:
    """Return the canonical UTF-8 identity preimage without BOM or trailing newline."""

    try:
        return _render_canonical_json(value).encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("canonical JSON value is invalid") from exc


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
