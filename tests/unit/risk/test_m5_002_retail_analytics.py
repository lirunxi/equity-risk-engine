import math
from collections.abc import Callable
from datetime import date

import pytest

from equity_risk_engine.acquisition.contracts import ProviderResolutionRecord
from equity_risk_engine.data.returns import (
    AlignedReturnHistory,
    AlignedReturnRow,
    DerivedReturnObservation,
)
from equity_risk_engine.data.snapshots import (
    MarketPriceObservation,
    MarketSnapshot,
    RetailPortfolioSnapshot,
    SourceVintage,
)
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    parse_aware_instant,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode
from equity_risk_engine.risk.retail_analytics import (
    RETAIL_ANALYTICS_METRIC_IDS,
    RetailAnalyticsError,
    RetailAvailability,
    RetailContributionInput,
    RetailReturnPanel,
    RetailRiskCellInput,
    calculate_retail_analytics,
)

_CUTOFF = date(2026, 7, 10)
_AVAILABLE = parse_aware_instant("2026-07-11T00:15:00Z")
_ISSUED = parse_aware_instant("2026-07-11T00:30:00Z")
_SHA_1 = "sha256-" + "1" * 64
_SHA_2 = "sha256-" + "2" * 64
_SPY_ID = "OPENFIGI:BBG000BDTBL9"


def _sessions(count: int, *, final: date = _CUTOFF) -> tuple[date, ...]:
    calendar = USEquitiesCalendar()
    values = [calendar.session(final).session_date]
    for _ in range(count - 1):
        values.append(calendar.previous_session(values[-1]).session_date)
    return tuple(reversed(values))


def _resolution(
    intent: RetailPortfolioIntent, ticker: str, security_id: str
) -> ProviderResolutionRecord:
    return ProviderResolutionRecord(
        provider="SYNTHETIC",
        provider_policy_id="SYNTHETIC-POLICY-V1",
        resolution_policy_version="SYNTHETIC-RESOLUTION-V1",
        user_ticker=ticker,
        lookup_ticker=ticker,
        provider_symbol=ticker,
        stable_provider_identifier=None,
        exchange="XNYS",
        currency="USD",
        instrument_type=QuantityInstrumentType.EQUITY,
        active=True,
        security_name=f"Synthetic {ticker}",
        effective_from=date(2000, 1, 1),
        effective_to=date(2100, 1, 1),
        retrieval_instant=_AVAILABLE,
        response_digest=_SHA_1,
        security_id=security_id,
        provider_resolution_id=f"RESOLUTION-{ticker}",
        source_intent_id=intent.source_intent_id,
        finding_codes=(),
    )


def _portfolio() -> RetailPortfolioSnapshot:
    intent = RetailPortfolioIntent(
        "1000",
        (RetailWeightRow("A", "0.6"), RetailWeightRow("B", "0.4")),
    )
    records = (
        _resolution(intent, "A", "SECURITY-A"),
        _resolution(intent, "B", "SECURITY-B"),
    )
    return RetailPortfolioSnapshot(
        intent,
        records,
        {"SECURITY-A": "100", "SECURITY-B": "50"},
    )


def _market_snapshot(security_ids: tuple[str, ...]) -> MarketSnapshot:
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=_AVAILABLE,
        forecast_issued_at=_ISSUED,
    )
    vintage = SourceVintage(
        data_vintage_id="SYNTHETIC-VINTAGE",
        source="SYNTHETIC-EOD",
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        available_at=_AVAILABLE,
        canonical_table_digest=_SHA_2,
    )
    prices = tuple(
        MarketPriceObservation(
            security_id=security_id,
            trading_date=_CUTOFF,
            close="100",
            adjusted_close="100",
            currency="USD",
            source="SYNTHETIC-EOD",
            ingestion_timestamp=_AVAILABLE,
            available_at=_AVAILABLE,
            data_vintage_id=vintage.data_vintage_id,
            source_revision_id=f"REVISION-{index}",
        )
        for index, security_id in enumerate(security_ids)
    )
    return MarketSnapshot(
        market_data_cutoff=USEquitiesCalendar().session(_CUTOFF).close_at,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="SYNTHETIC-SELECTION-V1",
        price_observations=prices,
        corporate_actions=(),
        source_vintages=(vintage,),
    )


def _history(
    security_ids: tuple[str, ...],
    simple_rows: tuple[tuple[float, ...], ...],
    *,
    sessions: tuple[date, ...] | None = None,
) -> AlignedReturnHistory:
    snapshot = _market_snapshot(security_ids)
    selected_sessions = _sessions(len(simple_rows)) if sessions is None else sessions
    assert len(selected_sessions) == len(simple_rows)
    rows: list[AlignedReturnRow] = []
    calendar = USEquitiesCalendar()
    for row_index, (session, values) in enumerate(zip(selected_sessions, simple_rows, strict=True)):
        start = calendar.previous_session(session).session_date
        observations = tuple(
            DerivedReturnObservation(
                security_id=security_id,
                start_date=start,
                end_date=session,
                log_return=math.log1p(value),
                data_snapshot_id=snapshot.market_snapshot_id,
                start_data_vintage_id="SYNTHETIC-VINTAGE",
                end_data_vintage_id="SYNTHETIC-VINTAGE",
                start_source_revision_id=f"START-{row_index:04d}-{column_index}",
                end_source_revision_id=f"END-{row_index:04d}-{column_index}",
                start_available_at=_AVAILABLE,
                end_available_at=_AVAILABLE,
                quality_flags=(),
            )
            for column_index, (security_id, value) in enumerate(
                zip(security_ids, values, strict=True)
            )
        )
        rows.append(AlignedReturnRow(observations, security_ids))
    return AlignedReturnHistory(
        snapshot=snapshot,
        source_vintage_ids=("SYNTHETIC-VINTAGE",),
        ordered_security_ids=security_ids,
        aligned_rows=tuple(rows),
        exclusions=(),
        candidate_session_count=len(rows),
        eligible_aligned_count=len(rows),
        gap_count=0,
        longest_contiguous_segment=len(rows),
    )


def _panel(
    holding_rows: tuple[tuple[float, float], ...],
    benchmark_rows: tuple[tuple[float], ...],
    *,
    holding_sessions: tuple[date, ...] | None = None,
    benchmark_sessions: tuple[date, ...] | None = None,
) -> RetailReturnPanel:
    return RetailReturnPanel(
        _history(("SECURITY-A", "SECURITY-B"), holding_rows, sessions=holding_sessions),
        _history((_SPY_ID,), benchmark_rows, sessions=benchmark_sessions),
    )


def _assert_code(expected: str, call: Callable[[], object]) -> RetailAnalyticsError:
    with pytest.raises(RetailAnalyticsError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_hand_252_volatility_beta_correlation_and_diversification() -> None:
    prefix = ((0.0, 0.0),) * (750 - 252)
    latest = tuple(
        (0.01 if index % 2 == 0 else -0.01, -0.005 if index % 2 == 0 else 0.005)
        for index in range(252)
    )
    spy = tuple((0.02 if index % 2 == 0 else -0.02,) for index in range(252))
    result = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=_panel(prefix + latest, ((0.0,),) * len(prefix) + spy),
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    by_id = {row.metric_id: row for row in result.metrics}
    sample_sd = math.sqrt(252 * 0.01**2 / 251)
    annualized_sd = sample_sd * math.sqrt(252)

    assert by_id["annualized_portfolio_volatility"].raw_value == pytest.approx(0.4 * annualized_sd)
    assert by_id["spy_beta"].raw_value == pytest.approx(0.2)
    assert by_id["spy_correlation"].raw_value == pytest.approx(1.0)
    assert by_id["diversification_benefit_absolute"].raw_value == pytest.approx(0.4 * annualized_sd)
    assert by_id["diversification_benefit_relative"].raw_value == pytest.approx(0.5)
    assert result.correlation_matrix == ((1.0, -1.0), (-1.0, 1.0))


def test_registry_concentration_and_governed_capabilities_are_exact_and_deterministic() -> None:
    rows = tuple(
        (0.002 if index % 2 == 0 else -0.001, -0.001 if index % 2 == 0 else 0.002)
        for index in range(750)
    )
    benchmark = tuple((0.003 if index % 2 == 0 else -0.002,) for index in range(750))
    portfolio = _portfolio()
    panel = _panel(rows, benchmark)
    first = calculate_retail_analytics(
        portfolio=portfolio,
        returns=panel,
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    second = calculate_retail_analytics(
        portfolio=portfolio,
        returns=panel,
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    by_id = {row.metric_id: row for row in first.metrics}

    assert first == second
    assert tuple(row.metric_id for row in first.metrics) == RETAIL_ANALYTICS_METRIC_IDS
    assert len(first.metrics) == 89
    assert by_id["hhi"].raw_value == pytest.approx(0.52)
    assert by_id["effective_holdings"].raw_value == pytest.approx(1.0 / 0.52)
    sector = by_id["sector_concentration"]
    scenario = by_id["scenario_var_contribution"]
    assert (sector.availability, sector.raw_value, str(sector.reason_code)) == (
        RetailAvailability.NOT_AVAILABLE,
        None,
        "GOVERNED_TAXONOMY_UNAVAILABLE",
    )
    assert (scenario.availability, scenario.raw_value, str(scenario.reason_code)) == (
        RetailAvailability.NOT_APPLICABLE,
        None,
        "SCENARIO_VAR_CONTRIBUTION_UNAVAILABLE",
    )


def test_zero_benchmark_and_portfolio_variance_states_and_zero_holding_failure() -> None:
    variable = tuple(
        (0.01 if index % 2 == 0 else -0.01, -0.015 if index % 2 == 0 else 0.015)
        for index in range(750)
    )
    benchmark_zero = _panel(variable, ((0.0,),) * 750)
    result = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=benchmark_zero,
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    by_id = {row.metric_id: row for row in result.metrics}
    assert by_id["spy_beta"].availability is RetailAvailability.NOT_AVAILABLE
    assert str(by_id["spy_beta"].reason_code) == "BENCHMARK_ZERO_VARIANCE"
    assert str(by_id["spy_correlation"].reason_code) == "BENCHMARK_ZERO_VARIANCE"

    cancelling = tuple(
        (0.01 if index % 2 == 0 else -0.01, -0.015 if index % 2 == 0 else 0.015)
        for index in range(750)
    )
    portfolio_zero = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=_panel(
            cancelling,
            tuple((0.02 if index % 2 == 0 else -0.02,) for index in range(750)),
        ),
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    zero_by_id = {row.metric_id: row for row in portfolio_zero.metrics}
    assert zero_by_id["spy_correlation"].availability is RetailAvailability.NOT_AVAILABLE
    assert str(zero_by_id["spy_correlation"].reason_code) == "PORTFOLIO_ZERO_VARIANCE"

    one_constant = tuple((0.0, 0.01 if index % 2 == 0 else -0.01) for index in range(750))
    _assert_code(
        "HOLDING_CORRELATION_ZERO_VARIANCE",
        lambda: calculate_retail_analytics(
            portfolio=_portfolio(),
            returns=_panel(one_constant, ((0.01,),) * 750),
            ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
        ),
    )


@pytest.mark.parametrize("count", (750, 1249, 1250))
def test_drawdown_uses_exact_750_1249_1250_window(count: int) -> None:
    values = [((1e-9, 1e-9) if index % 2 == 0 else (-1e-9, -1e-9)) for index in range(count)]
    values[0] = (0.10, 0.10)
    values[1] = (-0.25, -0.25)
    values[2] = (0.01, 0.01)
    benchmark = tuple((0.01 if index % 2 == 0 else -0.01,) for index in range(count))
    result = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=_panel(tuple(values), benchmark),
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    drawdown = next(row for row in result.metrics if row.metric_id == "maximum_drawdown")
    assert drawdown.raw_value == pytest.approx(0.25)
    assert drawdown.observation_count == count
    assert drawdown.window_start_session == _sessions(count)[0]
    assert drawdown.window_end_session == _CUTOFF


def test_risk_fractions_and_ranges_exclude_normal_mc_validation() -> None:
    cells = tuple(
        RetailRiskCellInput(
            method=method,
            horizon="ONE_US_SESSION",
            measure="VAR",
            confidence=0.95,
            public_value=value,
            source_id=f"sha256-{index + 3:064x}",
        )
        for index, (method, value) in enumerate(
            (
                ("ANALYTICAL", 100.0),
                ("EMPIRICAL_HISTORICAL", 120.0),
                ("NORMAL_MONTE_CARLO_VALIDATION", 999.0),
            )
        )
    )
    rows = tuple((0.01, -0.005) if index % 2 == 0 else (-0.01, 0.005) for index in range(750))
    result = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=_panel(rows, tuple((0.02 if i % 2 == 0 else -0.02,) for i in range(750))),
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
        risk_cells=cells,
    )
    by_id = {row.metric_id: row for row in result.metrics}

    assert by_id["risk_fraction.analytical.one_session.var_95"].raw_value == 0.1
    assert by_id["risk_fraction.empirical_historical.one_session.var_95"].raw_value == 0.12
    assert by_id["risk_fraction.normal_monte_carlo_validation.one_session.var_95"].raw_value == (
        0.999
    )
    assert by_id["model_range.one_session.var_95.minimum.usd"].raw_value == 100.0
    assert by_id["model_range.one_session.var_95.maximum.usd"].raw_value == 120.0
    assert by_id["model_range.one_session.var_95.dispersion.usd"].raw_value == 20.0
    assert by_id["model_range.one_session.var_95.dispersion.portfolio_fraction"].raw_value == (0.02)
    assert by_id["model_range.one_session.es_975.minimum.usd"].availability is (
        RetailAvailability.NOT_AVAILABLE
    )
    assert str(by_id["model_range.one_session.es_975.minimum.usd"].reason_code) == (
        "MODEL_RANGE_INSUFFICIENT"
    )


def test_explicit_factor_mapping_driver_fractions_tie_ranks_and_zero_es() -> None:
    rows = tuple((0.01, -0.005) if index % 2 == 0 else (-0.01, 0.005) for index in range(750))
    panel = _panel(rows, tuple((0.02 if i % 2 == 0 else -0.02,) for i in range(750)))
    headline = RetailRiskCellInput(
        method="DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        horizon="TEN_US_SESSIONS",
        measure="ES",
        confidence=0.975,
        public_value=100.0,
        source_id="sha256-" + "6" * 64,
    )
    tied = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=panel,
        ordered_risk_factor_ids=("FACTOR-B", "FACTOR-A"),
        risk_cells=(headline,),
        headline_contributions=(
            RetailContributionInput("FACTOR-A", 50.0, "sha256-" + "7" * 64),
            RetailContributionInput("FACTOR-B", 50.0, "sha256-" + "8" * 64),
        ),
    )
    drivers = {row.risk_factor_id: row for row in tied.holding_drivers}
    assert drivers["FACTOR-B"].contribution_fraction == 0.5
    assert drivers["FACTOR-A"].contribution_fraction == 0.5
    assert drivers["FACTOR-B"].rank == 1
    assert drivers["FACTOR-A"].rank == 2

    zero = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=panel,
        ordered_risk_factor_ids=("FACTOR-B", "FACTOR-A"),
        risk_cells=(
            RetailRiskCellInput(
                method="DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                horizon="TEN_US_SESSIONS",
                measure="ES",
                confidence=0.975,
                public_value=0.0,
                source_id="sha256-" + "9" * 64,
            ),
        ),
        headline_contributions=(
            RetailContributionInput("FACTOR-A", -10.0, "sha256-" + "a" * 64),
            RetailContributionInput("FACTOR-B", 10.0, "sha256-" + "b" * 64),
        ),
    )
    assert all(row.availability is RetailAvailability.NOT_AVAILABLE for row in zero.holding_drivers)
    assert all(
        str(row.reason_code) == "HEADLINE_DRIVER_ZERO_PORTFOLIO_ES" for row in zero.holding_drivers
    )
    assert all(
        row.contribution_fraction is None and row.rank is None for row in zero.holding_drivers
    )


def test_no_fill_window_mismatch_and_future_session_fail_before_calculation() -> None:
    holding = tuple((0.01, -0.005) if index % 2 == 0 else (-0.01, 0.005) for index in range(750))
    benchmark = tuple((0.02 if index % 2 == 0 else -0.02,) for index in range(750))
    holding_sessions = _sessions(750)
    shifted_sessions = _sessions(
        750, final=USEquitiesCalendar().previous_session(_CUTOFF).session_date
    )
    no_fill = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=_panel(
            holding,
            benchmark,
            holding_sessions=holding_sessions,
            benchmark_sessions=shifted_sessions,
        ),
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    by_id = {row.metric_id: row for row in no_fill.metrics}
    assert by_id["spy_beta"].availability is RetailAvailability.AVAILABLE
    assert by_id["spy_beta"].raw_value == pytest.approx(-0.2)
    assert by_id["spy_beta"].observation_count == 252
    assert by_id["spy_beta"].window_end_session == shifted_sessions[-1]

    insufficient = calculate_retail_analytics(
        portfolio=_portfolio(),
        returns=_panel(holding, benchmark[-251:]),
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
    )
    insufficient_by_id = {row.metric_id: row for row in insufficient.metrics}
    assert insufficient_by_id["spy_beta"].availability is RetailAvailability.NOT_AVAILABLE
    assert str(insufficient_by_id["spy_beta"].reason_code) == (
        "BENCHMARK_OBSERVATIONS_INSUFFICIENT"
    )
    assert insufficient_by_id["spy_beta"].observation_count == 251

    future = USEquitiesCalendar().next_session(_CUTOFF).session_date
    future_sessions = (*holding_sessions[1:], future)
    _assert_code(
        "RETAIL_ANALYTICS_HISTORY_MISMATCH",
        lambda: _panel(
            holding,
            benchmark,
            holding_sessions=future_sessions,
            benchmark_sessions=future_sessions,
        ),
    )


def test_contribution_reconciliation_and_factor_set_fail_closed() -> None:
    rows = tuple((0.01, -0.005) if index % 2 == 0 else (-0.01, 0.005) for index in range(750))
    panel = _panel(rows, tuple((0.02 if i % 2 == 0 else -0.02,) for i in range(750)))
    headline = RetailRiskCellInput(
        method="DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        horizon="TEN_US_SESSIONS",
        measure="ES",
        confidence=0.975,
        public_value=100.0,
        source_id="sha256-" + "c" * 64,
    )
    _assert_code(
        "RETAIL_ANALYTICS_CONTRIBUTION_RECONCILIATION",
        lambda: calculate_retail_analytics(
            portfolio=_portfolio(),
            returns=panel,
            ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
            risk_cells=(headline,),
            headline_contributions=(
                RetailContributionInput("FACTOR-A", 40.0, "sha256-" + "d" * 64),
                RetailContributionInput("FACTOR-B", 40.0, "sha256-" + "e" * 64),
            ),
        ),
    )
    _assert_code(
        "RETAIL_ANALYTICS_CONTRIBUTION_MISMATCH",
        lambda: calculate_retail_analytics(
            portfolio=_portfolio(),
            returns=panel,
            ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
            risk_cells=(headline,),
            headline_contributions=(
                RetailContributionInput("FACTOR-A", 100.0, "sha256-" + "f" * 64),
            ),
        ),
    )
