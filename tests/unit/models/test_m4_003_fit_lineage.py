"""Focused D124 fit-source lineage assembly and fail-closed validation tests."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

import pytest

from equity_risk_engine.data.returns import (
    ESTIMATION_WINDOW_POLICY_ID,
    RETURN_QUALITY_POLICY_ID,
    AlignedReturnHistory,
    ReturnHistoryError,
    build_aligned_return_history,
)
from equity_risk_engine.data.snapshots import (
    MarketPriceObservation,
    MarketSnapshot,
    SourceVintage,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_SUPPORT_START,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode
from equity_risk_engine.models.contracts import (
    ModelContractError,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
    validate_fit_request,
)
from equity_risk_engine.models.fit_lineage import assemble_model_fit_request

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64


def _sessions(return_count: int) -> tuple[date, ...]:
    calendar = USEquitiesCalendar()
    current = calendar.session(date(2026, 7, 10))
    output = [current.session_date]
    for _ in range(return_count):
        current = calendar.previous_session(current.session_date)
        output.append(current.session_date)
    return tuple(reversed(output))


def _history(
    *,
    revision: str = "A",
    missing: frozenset[tuple[str, date]] = frozenset(),
    late_price: tuple[str, date] | None = None,
) -> AlignedReturnHistory:
    dates = _sessions(754 if missing else 750)
    calendar = USEquitiesCalendar()
    cutoff = calendar.session(dates[-1]).close_at
    available = cutoff - timedelta(minutes=30)
    issued = cutoff + timedelta(minutes=30)
    origin = HistoryOrigin.ENGINE_ARCHIVED_VINTAGE
    vintage_id = f"VINTAGE-{revision}"
    prices: list[MarketPriceObservation] = []
    for factor_index, security_id in enumerate(("SECURITY-A", "SECURITY-B")):
        base = Decimal(100 + factor_index * 100)
        for row_index, trading_date in enumerate(dates):
            if (security_id, trading_date) in missing:
                continue
            adjusted = base + Decimal(row_index * row_index + 1) / Decimal(10000)
            prices.append(
                MarketPriceObservation(
                    security_id=security_id,
                    trading_date=trading_date,
                    close=adjusted,
                    adjusted_close=adjusted,
                    currency="USD",
                    source="SYNTHETIC-EOD",
                    ingestion_timestamp=available,
                    available_at=(
                        issued + timedelta(minutes=1)
                        if late_price == (security_id, trading_date)
                        else available
                    ),
                    data_vintage_id=vintage_id,
                    source_revision_id=(f"REV-{revision}-{security_id}-{row_index:04d}"),
                )
            )
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        history_origin=origin,
        vintage_available_at=available,
        forecast_issued_at=issued,
    )
    table_digest = canonical_sha256_id(
        {"fixture": "M4-003", "revision": revision, "row_count": len(prices)}
    )
    snapshot = MarketSnapshot(
        market_data_cutoff=cutoff,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="SYNTHETIC-M4-003-SELECTION-V1",
        price_observations=tuple(prices),
        corporate_actions=(),
        source_vintages=(
            SourceVintage(
                data_vintage_id=vintage_id,
                source="SYNTHETIC-EOD",
                history_origin=origin,
                available_at=available,
                canonical_table_digest=table_digest,
            ),
        ),
    )
    return build_aligned_return_history(snapshot)


def _descriptor(*, v2: bool = True) -> ModelDescriptor:
    return ModelDescriptor(
        model_family=(
            ModelFamily.FILTERED_HISTORICAL_SIMULATION if v2 else ModelFamily.DELTA_NORMAL
        ),
        code_source_id="code-source-v1",
    )


def _assemble(history: AlignedReturnHistory, descriptor: ModelDescriptor) -> ModelFitRequest:
    return assemble_model_fit_request(
        history,
        descriptor,
        child_calculation_id=SHA_1,
        numerical_execution_profile_id="numerical-v1",
        source_hashes=(SHA_2,),
        forecast_as_of=history.market_data_cutoff,
        forecast_session=history.market_data_cutoff.date(),
        estimation_window_policy_id=ESTIMATION_WINDOW_POLICY_ID,
        data_quality_policy_id=RETURN_QUALITY_POLICY_ID,
    )


def _assert_code(expected: str, call: Callable[[], object]) -> ModelContractError:
    with pytest.raises(ModelContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_real_aligned_history_is_copied_atomically_and_revision_sensitive() -> None:
    descriptor = _descriptor()
    first_history = _history(revision="A")
    second_history = _history(revision="B")
    first = _assemble(first_history, descriptor)
    second = _assemble(second_history, descriptor)

    assert first.return_matrix == second.return_matrix
    assert first.source_return_id_matrix != second.source_return_id_matrix
    assert first.return_snapshot_id != second.return_snapshot_id
    assert first.selected_return_dates == tuple(row.end_date for row in first_history.aligned_rows)
    assert first.source_return_id_matrix == tuple(
        row.return_ids for row in first_history.aligned_rows
    )
    assert first.ordered_risk_factor_ids == first_history.ordered_security_ids
    validate_fit_request(descriptor, first)


def test_absolute_indices_start_at_zero_and_real_history_gaps_are_not_compressed() -> None:
    descriptor = _descriptor()
    first_session = (
        USEquitiesCalendar()
        .sessions_in_range(
            US_EQUITIES_CALENDAR_SUPPORT_START,
            date(1970, 1, 5),
        )[0]
        .session_date
    )
    direct = ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=USEquitiesCalendar().session(first_session).close_at,
        forecast_session=first_session,
        return_snapshot_id=SHA_1,
        source_market_snapshot_id=SHA_2,
        selected_return_dates=(first_session,),
        ordered_source_schedule_indices=(0,),
        ordered_risk_factor_ids=("risk-a",),
        return_matrix=((0.01,),),
        source_return_id_matrix=(("sha256-" + "3" * 64,),),
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_2,),
        estimation_window_policy_id=ESTIMATION_WINDOW_POLICY_ID,
        data_quality_policy_id=RETURN_QUALITY_POLICY_ID,
        model_configuration_id=descriptor.model_configuration_id,
    )
    assert direct.ordered_source_schedule_indices == (0,)

    candidate_dates = _sessions(754)
    history = _history(missing=frozenset({("SECURITY-B", candidate_dates[300])}))
    request = _assemble(history, descriptor)
    indices = request.ordered_source_schedule_indices
    assert indices is not None
    assert any(right > left + 1 for left, right in zip(indices, indices[1:], strict=False))


def test_paired_lineage_dimensions_types_ids_order_and_calendar_fail_closed() -> None:
    descriptor = _descriptor()
    history = _history()
    base = _assemble(history, descriptor)
    values = {
        field: getattr(base, field)
        for field in (
            "child_calculation_id",
            "code_source_id",
            "numerical_execution_profile_id",
            "forecast_as_of",
            "forecast_session",
            "return_snapshot_id",
            "source_market_snapshot_id",
            "selected_return_dates",
            "ordered_source_schedule_indices",
            "ordered_risk_factor_ids",
            "return_matrix",
            "source_return_id_matrix",
            "historical_mode",
            "source_hashes",
            "estimation_window_policy_id",
            "data_quality_policy_id",
            "model_configuration_id",
        )
    }

    def changed(**updates: object) -> ModelFitRequest:
        return ModelFitRequest(**{**values, **updates})

    schedule_indices = base.ordered_source_schedule_indices
    return_id_matrix = base.source_return_id_matrix
    assert schedule_indices is not None
    assert return_id_matrix is not None

    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: changed(source_return_id_matrix=None),
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: changed(ordered_source_schedule_indices=(True, *schedule_indices[1:])),
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: changed(source_return_id_matrix=return_id_matrix[:-1]),
    )
    transposed = tuple(zip(*return_id_matrix, strict=True))
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: changed(source_return_id_matrix=transposed),
    )
    first_row = return_id_matrix[0]
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: changed(source_return_id_matrix=((first_row[0],), *return_id_matrix[1:])),
    )
    duplicate = tuple(
        (first_row[0], *row[1:]) if index == 1 else row
        for index, row in enumerate(return_id_matrix)
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: changed(source_return_id_matrix=duplicate),
    )
    malformed = (("sha256-ABC", *first_row[1:]), *return_id_matrix[1:])
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: changed(source_return_id_matrix=malformed),
    )
    wrong_indices = (
        *schedule_indices[:-1],
        schedule_indices[-1] + 1,
    )
    _assert_code(
        "MODEL_FIT_SOURCE_SCHEDULE_MISMATCH",
        lambda: changed(ordered_source_schedule_indices=wrong_indices),
    )


def test_history_row_factor_reorder_and_strict_future_availability_fail_before_fit() -> None:
    descriptor = _descriptor()
    factor_reordered = _history(revision="FACTOR-ORDER")
    object.__setattr__(
        factor_reordered,
        "ordered_security_ids",
        tuple(reversed(factor_reordered.ordered_security_ids)),
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_MISMATCH",
        lambda: _assemble(factor_reordered, descriptor),
    )

    row_reordered = _history(revision="ROW-ORDER")
    object.__setattr__(
        row_reordered,
        "aligned_rows",
        (
            row_reordered.aligned_rows[1],
            row_reordered.aligned_rows[0],
            *row_reordered.aligned_rows[2:],
        ),
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_MISMATCH",
        lambda: _assemble(row_reordered, descriptor),
    )

    late_date = _sessions(750)[100]
    with pytest.raises(ReturnHistoryError) as captured:
        _history(revision="FUTURE", late_price=("SECURITY-A", late_date))
    assert captured.value.code == FailureCode("RETURN_FUTURE_AVAILABILITY")


def test_v2_requires_lineage_v1_remains_source_compatible_and_future_fails_first() -> None:
    v2 = _descriptor()
    history = _history()
    request = _assemble(history, v2)
    without_lineage = ModelFitRequest(
        child_calculation_id=request.child_calculation_id,
        code_source_id=request.code_source_id,
        numerical_execution_profile_id=request.numerical_execution_profile_id,
        forecast_as_of=request.forecast_as_of,
        forecast_session=request.forecast_session,
        return_snapshot_id=request.return_snapshot_id,
        source_market_snapshot_id=request.source_market_snapshot_id,
        selected_return_dates=request.selected_return_dates,
        ordered_risk_factor_ids=request.ordered_risk_factor_ids,
        return_matrix=request.return_matrix,
        historical_mode=request.historical_mode,
        source_hashes=request.source_hashes,
        estimation_window_policy_id=request.estimation_window_policy_id,
        data_quality_policy_id=request.data_quality_policy_id,
        model_configuration_id=request.model_configuration_id,
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_INVALID",
        lambda: validate_fit_request(v2, without_lineage),
    )

    v1 = _descriptor(v2=False)
    v1_request = ModelFitRequest(
        child_calculation_id=without_lineage.child_calculation_id,
        code_source_id=v1.code_source_id,
        numerical_execution_profile_id=without_lineage.numerical_execution_profile_id,
        forecast_as_of=without_lineage.forecast_as_of,
        forecast_session=without_lineage.forecast_session,
        return_snapshot_id=without_lineage.return_snapshot_id,
        source_market_snapshot_id=without_lineage.source_market_snapshot_id,
        selected_return_dates=without_lineage.selected_return_dates,
        ordered_risk_factor_ids=without_lineage.ordered_risk_factor_ids,
        return_matrix=without_lineage.return_matrix,
        historical_mode=without_lineage.historical_mode,
        source_hashes=without_lineage.source_hashes,
        estimation_window_policy_id=without_lineage.estimation_window_policy_id,
        data_quality_policy_id=without_lineage.data_quality_policy_id,
        model_configuration_id=v1.model_configuration_id,
    )
    validate_fit_request(v1, v1_request)

    future_session = USEquitiesCalendar().next_session(request.forecast_session).session_date
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_MISMATCH",
        lambda: assemble_model_fit_request(
            history,
            v2,
            child_calculation_id=SHA_1,
            numerical_execution_profile_id="numerical-v1",
            source_hashes=(SHA_2,),
            forecast_as_of=request.forecast_as_of,
            forecast_session=future_session,
            estimation_window_policy_id=ESTIMATION_WINDOW_POLICY_ID,
            data_quality_policy_id=RETURN_QUALITY_POLICY_ID,
        ),
    )
