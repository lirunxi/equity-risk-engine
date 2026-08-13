import math
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

import equity_risk_engine.data.returns as return_module
from equity_risk_engine.data.returns import (
    ReturnExclusionReason,
    ReturnHistoryError,
    ReturnQualityDisposition,
    adjusted_log_return,
    build_aligned_return_history,
    classify_return_quality,
    construct_security_returns,
)
from equity_risk_engine.data.snapshots import (
    MarketPriceObservation,
    MarketSnapshot,
    SourceVintage,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    parse_aware_instant,
)
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode, HistoricalMode

_CUTOFF_DATE = date(2026, 7, 10)
_AVAILABLE = parse_aware_instant("2026-07-11T00:15:00Z")
_ISSUED = parse_aware_instant("2026-07-11T00:30:00Z")


def _sessions(return_count: int) -> tuple[date, ...]:
    calendar = USEquitiesCalendar()
    current = calendar.session(_CUTOFF_DATE)
    output = [current.session_date]
    for _ in range(return_count):
        current = calendar.previous_session(current.session_date)
        output.append(current.session_date)
    return tuple(reversed(output))


def _synthetic_snapshot(
    return_count: int,
    *,
    missing: frozenset[tuple[str, date]] = frozenset(),
    raw_overrides: dict[tuple[str, date], Decimal] | None = None,
    adjusted_scale_from: tuple[date, Decimal] | None = None,
    revision: str = "BASE",
    historical_mode: HistoricalMode = HistoricalMode.RECONSTRUCTED_RESEARCH,
    late_price: tuple[str, date] | None = None,
    reverse_input: bool = False,
) -> tuple[MarketSnapshot, tuple[date, ...]]:
    calendar_dates = _sessions(return_count)
    raw_values = {} if raw_overrides is None else raw_overrides
    vintage_id = f"SYNTHETIC-VINTAGE-{revision}"
    prices: list[MarketPriceObservation] = []
    for security_offset, security_id in enumerate(("SECURITY-A", "SECURITY-B")):
        base = Decimal(100 + (security_offset * 100))
        for ordinal, trading_date in enumerate(calendar_dates):
            if (security_id, trading_date) in missing:
                continue
            raw_close = raw_values.get(
                (security_id, trading_date),
                base + (Decimal(ordinal) / Decimal(100)),
            )
            adjusted_close = base + (Decimal(ordinal) / Decimal(100))
            if adjusted_scale_from is not None and trading_date >= adjusted_scale_from[0]:
                adjusted_close *= adjusted_scale_from[1]
            available_at = (
                _ISSUED + timedelta(minutes=1)
                if late_price == (security_id, trading_date)
                else _AVAILABLE
            )
            prices.append(
                MarketPriceObservation(
                    security_id=security_id,
                    trading_date=trading_date,
                    close=raw_close,
                    adjusted_close=adjusted_close,
                    currency="USD",
                    source="SYNTHETIC-EOD",
                    ingestion_timestamp=_AVAILABLE,
                    available_at=available_at,
                    data_vintage_id=vintage_id,
                    source_revision_id=f"REV-{revision}-{security_id}-{ordinal:04d}",
                )
            )
    if reverse_input:
        prices.reverse()
    origin = (
        HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION
        if historical_mode is HistoricalMode.RECONSTRUCTED_RESEARCH
        else HistoryOrigin.ENGINE_ARCHIVED_VINTAGE
    )
    provenance = HistoryProvenance(
        historical_mode=historical_mode,
        history_origin=origin,
        vintage_available_at=_AVAILABLE,
        forecast_issued_at=_ISSUED,
    )
    table_digest = canonical_sha256_id(
        {
            "fixture": "M2-005",
            "revision": revision,
            "rows": len(prices),
        }
    )
    return (
        MarketSnapshot(
            market_data_cutoff=USEquitiesCalendar().session(_CUTOFF_DATE).close_at,
            provenance=provenance,
            calendar_id=US_EQUITIES_CALENDAR_ID,
            calendar_version=US_EQUITIES_CALENDAR_VERSION,
            selection_policy_version="SYNTHETIC-M2-005-SELECTION-V1",
            price_observations=tuple(prices),
            corporate_actions=(),
            source_vintages=(
                SourceVintage(
                    data_vintage_id=vintage_id,
                    source="SYNTHETIC-EOD",
                    history_origin=origin,
                    available_at=_AVAILABLE,
                    canonical_table_digest=table_digest,
                ),
            ),
        ),
        calendar_dates,
    )


def _assert_code(expected: str, call: Any) -> ReturnHistoryError:
    with pytest.raises(ReturnHistoryError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_hand_adjusted_log_return_uses_binary64_and_preserves_source_lineage(
    m2_005_fixture: dict[str, Any],
) -> None:
    hand = m2_005_fixture["hand_return"]
    actual = adjusted_log_return(
        Decimal(hand["previous_adjusted_close"]),
        Decimal(hand["current_adjusted_close"]),
    )
    assert math.isclose(
        actual,
        hand["expected_log_return"],
        rel_tol=0,
        abs_tol=hand["absolute_tolerance"],
    )

    snapshot, dates = _synthetic_snapshot(2)
    observations = construct_security_returns(snapshot)
    first = next(
        row for row in observations if row.security_id == "SECURITY-A" and row.end_date == dates[1]
    )
    assert first.start_date == dates[0]
    assert first.start_source_revision_id.endswith("0000")
    assert first.end_source_revision_id.endswith("0001")
    assert first.data_snapshot_id == snapshot.market_snapshot_id
    assert math.isfinite(first.log_return)


def test_snapshot_validation_occurs_once_per_public_return_or_history_build(
    monkeypatch: pytest.MonkeyPatch,
    m2_005_fixture: dict[str, Any],
) -> None:
    snapshot, _ = _synthetic_snapshot(750)
    validation_calls: list[object] = []
    grouping_calls: list[MarketSnapshot] = []
    original_validate = return_module._validate_snapshot
    original_group = return_module._group_prices

    def counted_validate(value: object) -> MarketSnapshot:
        validation_calls.append(value)
        return original_validate(value)

    def counted_group(value: MarketSnapshot):  # type: ignore[no-untyped-def]
        grouping_calls.append(value)
        return original_group(value)

    monkeypatch.setattr(return_module, "_validate_snapshot", counted_validate)
    monkeypatch.setattr(return_module, "_group_prices", counted_group)

    observations = construct_security_returns(snapshot)
    assert validation_calls == [snapshot]
    assert grouping_calls == [snapshot]
    assert canonical_sha256_id([row.canonical_payload() for row in observations]) == (
        "sha256-c60f9aeaf5a540b597ec26368fc4676fe8c9703d0e47ce8087b08350ea34519d"
    )

    validation_calls.clear()
    grouping_calls.clear()

    def forbidden_disposition_pass(*_: object, **__: object) -> object:
        raise AssertionError("clean selected history entered the extreme-disposition rebuild")

    monkeypatch.setattr(
        return_module,
        "_apply_extreme_dispositions",
        forbidden_disposition_pass,
    )
    history = build_aligned_return_history(snapshot)
    assert validation_calls == [snapshot]
    assert grouping_calls == [snapshot]
    assert history.return_snapshot_id == m2_005_fixture["fixed_default_return_snapshot_id"]
    observations_by_key = {(row.security_id, row.end_date): row.return_id for row in observations}
    assert tuple(
        tuple(
            observations_by_key[(security_id, row.end_date)]
            for security_id in history.ordered_security_ids
        )
        for row in history.aligned_rows
    ) == tuple(row.return_ids for row in history.aligned_rows)


def test_return_construction_resolves_each_distinct_previous_session_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot, dates = _synthetic_snapshot(10)
    calls: list[date] = []
    original = USEquitiesCalendar.previous_session

    def counted(calendar: USEquitiesCalendar, session_date: date):  # type: ignore[no-untyped-def]
        calls.append(session_date)
        return original(calendar, session_date)

    monkeypatch.setattr(USEquitiesCalendar, "previous_session", counted)

    observations = construct_security_returns(snapshot)

    assert len(observations) == 20
    assert calls == list(dates)


def test_minimum_target_order_and_fixed_identity_boundaries(
    m2_005_fixture: dict[str, Any],
) -> None:
    too_short, _ = _synthetic_snapshot(749)
    _assert_code(
        "INSUFFICIENT_ALIGNED_HISTORY",
        lambda: build_aligned_return_history(too_short),
    )

    minimum, _ = _synthetic_snapshot(750)
    at_minimum = build_aligned_return_history(minimum)
    assert at_minimum.eligible_aligned_count == 750
    assert at_minimum.selected_observation_count == 750
    assert at_minimum.short_history_warning == FindingCode("SHORT_ALIGNED_HISTORY_WARNING")
    assert at_minimum.return_snapshot_id == m2_005_fixture["fixed_default_return_snapshot_id"]

    reordered, _ = _synthetic_snapshot(750, reverse_input=True)
    assert (
        build_aligned_return_history(reordered).return_snapshot_id == at_minimum.return_snapshot_id
    )

    above_target, dates = _synthetic_snapshot(1251)
    targeted = build_aligned_return_history(above_target)
    assert targeted.eligible_aligned_count == 1251
    assert targeted.selected_observation_count == 1250
    assert targeted.short_history_warning is None
    assert targeted.aligned_rows[0].end_date == dates[2]
    assert all(
        exclusion.reason is ReturnExclusionReason.OUTSIDE_ESTIMATION_WINDOW
        for exclusion in targeted.exclusions
        if exclusion.end_date == dates[1]
    )


def test_missing_session_breaks_returns_and_uses_explicit_intersection_without_fill() -> None:
    dates = _sessions(754)
    missing_date = dates[300]
    snapshot, _ = _synthetic_snapshot(
        754,
        missing=frozenset({("SECURITY-B", missing_date)}),
    )
    history = build_aligned_return_history(snapshot)
    next_date = USEquitiesCalendar().next_session(missing_date).session_date

    assert history.eligible_aligned_count == 752
    assert history.gap_count == 1
    assert not history.selected_dates_are_consecutive
    assert missing_date not in {row.end_date for row in history.aligned_rows}
    assert next_date not in {row.end_date for row in history.aligned_rows}
    reasons = {(row.security_id, row.end_date): row.reason for row in history.exclusions}
    assert reasons[("SECURITY-B", missing_date)] is ReturnExclusionReason.PRICE_MISSING_AT_END
    assert reasons[("SECURITY-B", next_date)] is ReturnExclusionReason.PRICE_MISSING_AT_START
    assert (
        reasons[("SECURITY-A", missing_date)] is ReturnExclusionReason.NOT_IN_ALIGNED_INTERSECTION
    )
    assert reasons[("SECURITY-A", next_date)] is ReturnExclusionReason.NOT_IN_ALIGNED_INTERSECTION


def test_strict_late_availability_fails_but_reconstructed_current_vintage_is_labeled() -> None:
    dates = _sessions(750)
    strict, _ = _synthetic_snapshot(
        750,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        late_price=("SECURITY-A", dates[100]),
    )
    _assert_code(
        "RETURN_FUTURE_AVAILABILITY",
        lambda: build_aligned_return_history(strict),
    )

    reconstructed, _ = _synthetic_snapshot(750)
    history = build_aligned_return_history(reconstructed)
    assert history.historical_mode is HistoricalMode.RECONSTRUCTED_RESEARCH
    assert history.history_origin is HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION


def test_revised_vintage_changes_return_identity_without_mutating_prior_history() -> None:
    original, _ = _synthetic_snapshot(750, revision="ORIGINAL")
    revised, _ = _synthetic_snapshot(750, revision="REVISED")
    first = build_aligned_return_history(original)
    second = build_aligned_return_history(revised)

    assert first.return_snapshot_id != second.return_snapshot_id
    assert first.aligned_rows[0].log_returns == second.aligned_rows[0].log_returns
    assert first.aligned_rows[0].return_ids != second.aligned_rows[0].return_ids


def test_stale_raw_close_warning_and_current_mark_error_are_session_based() -> None:
    dates = _sessions(20)
    historical_overrides = {("SECURITY-A", dates[index]): Decimal("777") for index in (5, 6, 7)}
    historical, _ = _synthetic_snapshot(20, raw_overrides=historical_overrides)
    observations = construct_security_returns(historical)
    flagged = next(
        row for row in observations if row.security_id == "SECURITY-A" and row.end_date == dates[7]
    )
    assert FindingCode("STALE_PRICE_WARNING") in flagged.quality_flags

    current_overrides = {
        ("SECURITY-A", dates[index]): Decimal("888") for index in range(len(dates) - 5, len(dates))
    }
    current, _ = _synthetic_snapshot(20, raw_overrides=current_overrides)
    _assert_code("STALE_PRICE_ERROR", lambda: construct_security_returns(current))


def test_extreme_trigger_is_strict_and_fit_requires_typed_disposition() -> None:
    assert FindingCode("EXTREME_RETURN_REVIEW") not in classify_return_quality(
        0.25,
        stale_run_length=1,
    )
    assert FindingCode("EXTREME_RETURN_REVIEW") in classify_return_quality(
        math.nextafter(0.25, math.inf),
        stale_run_length=1,
    )

    dates = _sessions(750)
    jump_date = dates[100]
    snapshot, _ = _synthetic_snapshot(
        750,
        adjusted_scale_from=(jump_date, Decimal(2)),
    )
    observations = construct_security_returns(snapshot)
    extreme = next(
        row for row in observations if row.security_id == "SECURITY-A" and row.end_date == jump_date
    )
    assert FindingCode("EXTREME_RETURN_REVIEW") in extreme.quality_flags
    _assert_code(
        "EXTREME_RETURN_DISPOSITION_REQUIRED",
        lambda: build_aligned_return_history(snapshot),
    )
    dispositions = {
        (security_id, jump_date): ReturnQualityDisposition.CONFIRMED_MARKET_MOVE
        for security_id in ("SECURITY-A", "SECURITY-B")
    }
    accepted = build_aligned_return_history(
        snapshot,
        extreme_return_dispositions=dispositions,
    )
    accepted_extreme = next(row for row in accepted.aligned_rows if row.end_date == jump_date)
    assert accepted_extreme.quality_flags == (
        FindingCode("EXTREME_RETURN_REVIEW"),
        FindingCode("EXTREME_RETURN_REVIEW"),
    )
    _assert_code(
        "RETURN_DISPOSITION_INVALID",
        lambda: build_aligned_return_history(
            snapshot,
            extreme_return_dispositions={
                key: ReturnQualityDisposition.DATA_ERROR_REPLACED_BY_NEW_VINTAGE
                for key in dispositions
            },
        ),
    )

    longer_dates = _sessions(1251)
    old_extreme, _ = _synthetic_snapshot(
        1251,
        adjusted_scale_from=(longer_dates[1], Decimal(2)),
    )
    latest_window = build_aligned_return_history(old_extreme)
    assert latest_window.selected_observation_count == 1250
    assert all(
        FindingCode("EXTREME_RETURN_REVIEW") not in row.quality_flags
        for row in latest_window.aligned_rows
    )


def test_future_session_and_snapshot_identity_tampering_fail_closed() -> None:
    snapshot, _ = _synthetic_snapshot(750)
    future_price = replace(
        snapshot.price_observations[-1],
        trading_date=USEquitiesCalendar().next_session(_CUTOFF_DATE).session_date,
    )
    object.__setattr__(
        snapshot,
        "price_observations",
        (*snapshot.price_observations[:-1], future_price),
    )
    object.__setattr__(
        snapshot,
        "market_snapshot_id",
        canonical_sha256_id(snapshot.canonical_payload()),
    )
    _assert_code(
        "RETURN_FUTURE_SESSION",
        lambda: build_aligned_return_history(snapshot),
    )

    clean, _ = _synthetic_snapshot(750)
    object.__setattr__(clean, "market_snapshot_id", "sha256-" + ("0" * 64))
    _assert_code(
        "RETURN_SNAPSHOT_ID_MISMATCH",
        lambda: build_aligned_return_history(clean),
    )


def test_conflicting_selected_price_revisions_fail_instead_of_latest_wins() -> None:
    snapshot, _ = _synthetic_snapshot(750)
    source = snapshot.price_observations[100]
    duplicate = replace(source, source_revision_id=f"{source.source_revision_id}-DUPLICATE")
    conflicting = MarketSnapshot(
        market_data_cutoff=snapshot.market_data_cutoff,
        provenance=snapshot.provenance,
        calendar_id=snapshot.calendar_id,
        calendar_version=snapshot.calendar_version,
        selection_policy_version=snapshot.selection_policy_version,
        price_observations=(*snapshot.price_observations, duplicate),
        corporate_actions=snapshot.corporate_actions,
        source_vintages=snapshot.source_vintages,
    )
    _assert_code(
        "RETURN_DUPLICATE_PRICE_REVISION",
        lambda: build_aligned_return_history(conflicting),
    )


def test_price_source_must_match_its_referenced_vintage_before_return_construction() -> None:
    snapshot, _ = _synthetic_snapshot(2)
    mismatched = MarketSnapshot(
        market_data_cutoff=snapshot.market_data_cutoff,
        provenance=snapshot.provenance,
        calendar_id=snapshot.calendar_id,
        calendar_version=snapshot.calendar_version,
        selection_policy_version=snapshot.selection_policy_version,
        price_observations=snapshot.price_observations,
        corporate_actions=snapshot.corporate_actions,
        source_vintages=(replace(snapshot.source_vintages[0], source="OTHER-EOD"),),
    )

    _assert_code(
        "RETURN_VINTAGE_INVALID",
        lambda: construct_security_returns(mismatched),
    )
