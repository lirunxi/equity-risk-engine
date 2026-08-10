import math
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from equity_risk_engine.acquisition.contracts import (
    ProviderResolutionRecord,
    provider_finalization_instant,
)
from equity_risk_engine.data.snapshots import (
    CorporateActionObservation,
    CorporateActionType,
    MarketPriceObservation,
    MarketSnapshot,
    SourceVintage,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode, PortfolioMode
from equity_risk_engine.valuation.retail import (
    HPL_1D_LEDGER_ID,
    TOTAL_RETURN_10D_LEDGER_ID,
    ExactRational,
    RetailScenarioVector,
    RetailValuationError,
    build_retail_valuation_origin,
    realize_static_target_weight_hpl_1d,
    realize_static_target_weight_total_return_10d,
    value_retail_scenario,
)


def _intent(fixture: dict[str, Any]) -> RetailPortfolioIntent:
    return RetailPortfolioIntent(
        fixture["portfolio_amount"],
        tuple(RetailWeightRow(row["ticker"], row["weight"]) for row in fixture["holdings"]),
    )


def _resolutions(
    fixture: dict[str, Any],
    intent: RetailPortfolioIntent,
) -> tuple[ProviderResolutionRecord, ...]:
    rows = []
    for ordinal, holding in enumerate(fixture["holdings"]):
        rows.append(
            ProviderResolutionRecord(
                provider="TIINGO_EOD_V1",
                provider_policy_id="TIINGO_EOD_V1",
                resolution_policy_version="SYNTHETIC_M2_006_RESOLUTION_V1",
                user_ticker=holding["ticker"],
                lookup_ticker=holding["ticker"].upper(),
                provider_symbol=holding["ticker"].upper(),
                stable_provider_identifier=f"BBG000SYN{ordinal:03d}",
                exchange="NASDAQ",
                currency="USD",
                instrument_type=QuantityInstrumentType.EQUITY,
                active=True,
                security_name=f"Synthetic {holding['ticker'].upper()}",
                effective_from=date(2020, 1, 2),
                effective_to=date(2030, 12, 31),
                retrieval_instant=provider_finalization_instant(
                    date.fromisoformat(fixture["origin_date"]),
                    "TIINGO_EOD_FINALIZED_SESSION_V1",
                ),
                response_digest="sha256-" + str(ordinal + 1) * 64,
                security_id=holding["security_id"],
                provider_resolution_id=f"RESOLUTION-{holding['security_id']}",
                source_intent_id=intent.source_intent_id,
                finding_codes=(),
            )
        )
    return tuple(rows)


def _session_dates(start: date, end: date) -> tuple[date, ...]:
    return tuple(
        session.session_date for session in USEquitiesCalendar().sessions_in_range(start, end)
    )


def _snapshot(
    fixture: dict[str, Any],
    *,
    cutoff_date: date,
    include_from: date,
    one_session_actions: bool = False,
    ten_session_action: bool = False,
    reverse_input: bool = False,
    corrected_origin_raw: Decimal | None = None,
    extra_actions: tuple[CorporateActionObservation, ...] = (),
) -> MarketSnapshot:
    origin_date = date.fromisoformat(fixture["origin_date"])
    one_terminal = date.fromisoformat(fixture["one_session_terminal_date"])
    ten_terminal = date.fromisoformat(fixture["ten_session_terminal_date"])
    sessions = _session_dates(include_from, cutoff_date)
    finalization = provider_finalization_instant(
        cutoff_date,
        "TIINGO_EOD_FINALIZED_SESSION_V1",
    )
    issued = finalization + timedelta(minutes=5)
    vintage_id = f"VINTAGE-{cutoff_date.isoformat()}"
    holding_map = {row["security_id"]: row for row in fixture["holdings"]}
    prices: list[MarketPriceObservation] = []
    for security_id in sorted(holding_map):
        holding = holding_map[security_id]
        origin_raw = Decimal(holding["raw_origin"])
        origin_adjusted = Decimal(holding["adjusted_origin"])
        for ordinal, trading_date in enumerate(sessions):
            raw = origin_raw + Decimal(ordinal)
            adjusted = origin_adjusted + Decimal(ordinal)
            if trading_date == origin_date:
                raw = (
                    corrected_origin_raw
                    if corrected_origin_raw is not None and security_id == "SECURITY-AAA"
                    else origin_raw
                )
                adjusted = origin_adjusted
            if trading_date == one_terminal:
                raw = Decimal(fixture["one_session"]["terminal_raw"][security_id])
            if trading_date == ten_terminal:
                adjusted = Decimal(fixture["ten_session"]["terminal_adjusted"][security_id])
                raw = Decimal("55") if security_id == "SECURITY-AAA" else Decimal("45")
            source_revision = canonical_sha256_id(
                {
                    "adjusted": adjusted,
                    "raw": raw,
                    "security_id": security_id,
                    "trading_date": trading_date,
                }
            )
            prices.append(
                MarketPriceObservation(
                    security_id=security_id,
                    trading_date=trading_date,
                    close=raw,
                    adjusted_close=adjusted,
                    currency="USD",
                    source="TIINGO_EOD_V1",
                    ingestion_timestamp=finalization,
                    available_at=finalization,
                    data_vintage_id=vintage_id,
                    source_revision_id=source_revision,
                )
            )
    actions: list[CorporateActionObservation] = []
    if one_session_actions:
        effective = USEquitiesCalendar().session(one_terminal).open_at
        actions.extend(
            (
                CorporateActionObservation(
                    corporate_action_id="ACTION-AAA-SPLIT",
                    security_id="SECURITY-AAA",
                    effective_timestamp=effective,
                    sequence_number=0,
                    action_type=CorporateActionType.SPLIT,
                    split_ratio=fixture["one_session"]["split_ratio"],
                    cash_dividend_per_post_action_share=None,
                    available_at=finalization,
                    data_vintage_id=vintage_id,
                    source_revision_id="REV-ACTION-AAA-SPLIT",
                ),
                CorporateActionObservation(
                    corporate_action_id="ACTION-AAA-DIVIDEND",
                    security_id="SECURITY-AAA",
                    effective_timestamp=effective,
                    sequence_number=1,
                    action_type=CorporateActionType.CASH_DIVIDEND,
                    split_ratio=None,
                    cash_dividend_per_post_action_share=fixture["one_session"][
                        "cash_dividend_per_post_action_share"
                    ],
                    available_at=finalization,
                    data_vintage_id=vintage_id,
                    source_revision_id="REV-ACTION-AAA-DIVIDEND",
                ),
            )
        )
    if ten_session_action:
        action_date = sessions[5]
        actions.append(
            CorporateActionObservation(
                corporate_action_id="ACTION-AAA-TEN-DAY-DIVIDEND",
                security_id="SECURITY-AAA",
                effective_timestamp=USEquitiesCalendar().session(action_date).open_at,
                sequence_number=1,
                action_type=CorporateActionType.CASH_DIVIDEND,
                split_ratio=None,
                cash_dividend_per_post_action_share="0.5",
                available_at=finalization,
                data_vintage_id=vintage_id,
                source_revision_id="REV-ACTION-AAA-TEN-DAY-DIVIDEND",
            )
        )
    actions.extend(extra_actions)
    table_digest = canonical_sha256_id(
        {
            "actions": [row.source_revision_id for row in actions],
            "cutoff": cutoff_date,
            "prices": [row.source_revision_id for row in prices],
        }
    )
    if reverse_input:
        prices.reverse()
        actions.reverse()
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=finalization,
        forecast_issued_at=issued,
    )
    return MarketSnapshot(
        market_data_cutoff=USEquitiesCalendar().session(cutoff_date).close_at,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="TIINGO_EOD_SELECTED_MARKET_DATA_V1",
        price_observations=tuple(prices),
        corporate_actions=tuple(actions),
        source_vintages=(
            SourceVintage(
                data_vintage_id=vintage_id,
                source="TIINGO_EOD_V1",
                history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
                available_at=finalization,
                canonical_table_digest=table_digest,
            ),
        ),
    )


def _origin_context(fixture: dict[str, Any], *, reverse: bool = False) -> Any:
    intent = _intent(fixture)
    resolutions = _resolutions(fixture, intent)
    if reverse:
        resolutions = tuple(reversed(resolutions))
    origin_date = date.fromisoformat(fixture["origin_date"])
    origin_snapshot = _snapshot(
        fixture,
        cutoff_date=origin_date,
        include_from=origin_date,
        reverse_input=reverse,
    )
    return build_retail_valuation_origin(intent, resolutions, origin_snapshot)


def _assert_code(expected: str, call: Any) -> RetailValuationError:
    with pytest.raises(RetailValuationError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_exact_origin_allocation_current_marks_and_order_invariant_identity(
    m2_006_fixture: dict[str, Any],
) -> None:
    origin = _origin_context(m2_006_fixture)
    assert origin.portfolio_mode is PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH
    assert origin.current_value == Decimal("1000")
    assert [row.allocation_amount for row in origin.holdings] == [
        Decimal("600"),
        Decimal("400"),
    ]
    assert [row.approved_current_mark for row in origin.holdings] == [
        Decimal("100"),
        Decimal("50"),
    ]
    assert [row.origin_adjusted_close for row in origin.holdings] == [
        Decimal("98"),
        Decimal("49"),
    ]
    assert origin.valuation_origin_id == m2_006_fixture["expected_ids"]["valuation_origin_id"]
    assert _origin_context(m2_006_fixture, reverse=True).valuation_origin_id == (
        origin.valuation_origin_id
    )


def test_hand_scenario_valuation_uses_frozen_allocations_and_positive_loss_bound(
    m2_006_fixture: dict[str, Any],
) -> None:
    origin = _origin_context(m2_006_fixture)
    values = m2_006_fixture["scenario"]
    vector = RetailScenarioVector(
        scenario_id=values["scenario_id"],
        horizon_sessions=values["horizon_sessions"],
        ordered_security_ids=tuple(row.security_id for row in origin.holdings),
        cumulative_log_returns=tuple(values["log_returns"]),
    )
    result = value_retail_scenario(origin, vector)
    assert math.isclose(
        result.scenario_value,
        values["expected_value"],
        rel_tol=0,
        abs_tol=values["absolute_tolerance"],
    )
    assert math.isclose(
        result.scenario_pnl,
        values["expected_pnl"],
        rel_tol=0,
        abs_tol=values["absolute_tolerance"],
    )
    assert math.isclose(
        result.scenario_loss,
        values["expected_loss"],
        rel_tol=0,
        abs_tol=values["absolute_tolerance"],
    )
    assert [row.allocation_amount for row in result.holdings] == [
        Decimal("600"),
        Decimal("400"),
    ]
    assert result.scenario_loss <= result.initial_value
    assert result.scenario_valuation_id == m2_006_fixture["expected_ids"]["scenario_valuation_id"]

    for invalid_return in (-1000.0, 1000.0):
        _assert_code(
            "SCENARIO_PRICE_RELATIVE_INVALID",
            lambda invalid_return=invalid_return: value_retail_scenario(
                origin,
                RetailScenarioVector(
                    scenario_id="SCENARIO-INVALID",
                    horizon_sessions=1,
                    ordered_security_ids=tuple(row.security_id for row in origin.holdings),
                    cumulative_log_returns=(invalid_return, 0.0),
                ),
            ),
        )
    _assert_code(
        "SCENARIO_RETURN_INVALID",
        lambda: RetailScenarioVector(
            scenario_id="SCENARIO-NONFINITE",
            horizon_sessions=1,
            ordered_security_ids=tuple(row.security_id for row in origin.holdings),
            cumulative_log_returns=(math.inf, 0.0),
        ),
    )


def test_one_session_exact_rational_split_then_dividend_hpl(
    m2_006_fixture: dict[str, Any],
) -> None:
    origin = _origin_context(m2_006_fixture)
    origin_date = date.fromisoformat(m2_006_fixture["origin_date"])
    terminal_date = date.fromisoformat(m2_006_fixture["one_session_terminal_date"])
    realization_snapshot = _snapshot(
        m2_006_fixture,
        cutoff_date=terminal_date,
        include_from=origin_date,
        one_session_actions=True,
    )
    result = realize_static_target_weight_hpl_1d(origin, realization_snapshot)

    assert result.horizon_sessions == 1
    assert result.ledger_id == HPL_1D_LEDGER_ID
    assert result.total_pnl == ExactRational(10, 1)
    assert result.scoring_pnl == 10.0
    aaa = next(row for row in result.holdings if row.security_id == "SECURITY-AAA")
    bbb = next(row for row in result.holdings if row.security_id == "SECURITY-BBB")
    assert aaa.synthetic_units == ExactRational(6, 1)
    assert aaa.terminal_units == ExactRational(12, 1)
    assert aaa.dividend_cash == ExactRational(6, 1)
    assert aaa.pnl == ExactRational(18, 1)
    assert bbb.pnl == ExactRational(-8, 1)
    assert aaa.action_ids == ("ACTION-AAA-SPLIT", "ACTION-AAA-DIVIDEND")
    assert result.realization_id == m2_006_fixture["expected_ids"]["one_session_realization_id"]


def test_ten_session_adjusted_realization_is_separate_and_not_rebalanced(
    m2_006_fixture: dict[str, Any],
) -> None:
    origin = _origin_context(m2_006_fixture)
    origin_date = date.fromisoformat(m2_006_fixture["origin_date"])
    terminal_date = date.fromisoformat(m2_006_fixture["ten_session_terminal_date"])
    realization_snapshot = _snapshot(
        m2_006_fixture,
        cutoff_date=terminal_date,
        include_from=origin_date,
        ten_session_action=True,
    )
    result = realize_static_target_weight_total_return_10d(
        origin,
        realization_snapshot,
    )

    assert result.horizon_sessions == 10
    assert result.ledger_id == TOTAL_RETURN_10D_LEDGER_ID
    assert result.total_pnl == ExactRational(20, 1)
    assert result.scoring_pnl == 20.0
    assert [row.allocation_amount for row in result.holdings] == [
        Decimal("600"),
        Decimal("400"),
    ]
    assert [row.gross_relative for row in result.holdings] == [
        ExactRational(11, 10),
        ExactRational(9, 10),
    ]
    assert [row.pnl for row in result.holdings] == [
        ExactRational(60, 1),
        ExactRational(-40, 1),
    ]
    assert result.realization_id == m2_006_fixture["expected_ids"]["ten_session_realization_id"]
    assert result.ledger_id != HPL_1D_LEDGER_ID
    assert result.realization_policy_id != "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D"
    assert result.total_pnl != ExactRational(
        int(m2_006_fixture["ten_session"]["hand_cash_accumulation_control_pnl"]),
        1,
    )


def test_horizon_origin_correction_and_incomplete_grid_fail_closed(
    m2_006_fixture: dict[str, Any],
) -> None:
    origin = _origin_context(m2_006_fixture)
    origin_date = date.fromisoformat(m2_006_fixture["origin_date"])
    one_terminal = date.fromisoformat(m2_006_fixture["one_session_terminal_date"])
    ten_terminal = date.fromisoformat(m2_006_fixture["ten_session_terminal_date"])

    wrong_horizon = _snapshot(
        m2_006_fixture,
        cutoff_date=ten_terminal,
        include_from=origin_date,
    )
    _assert_code(
        "REALIZATION_HORIZON_INVALID",
        lambda: realize_static_target_weight_hpl_1d(origin, wrong_horizon),
    )
    corrected = _snapshot(
        m2_006_fixture,
        cutoff_date=one_terminal,
        include_from=origin_date,
        corrected_origin_raw=Decimal("100.01"),
    )
    _assert_code(
        "ORIGIN_MARK_RECONCILIATION_FAILED",
        lambda: realize_static_target_weight_hpl_1d(origin, corrected),
    )

    complete = _snapshot(
        m2_006_fixture,
        cutoff_date=ten_terminal,
        include_from=origin_date,
    )
    removed_date = _session_dates(origin_date, ten_terminal)[5]
    filtered_prices = tuple(
        row
        for row in complete.price_observations
        if not (row.security_id == "SECURITY-BBB" and row.trading_date == removed_date)
    )
    incomplete = MarketSnapshot(
        market_data_cutoff=complete.market_data_cutoff,
        provenance=complete.provenance,
        calendar_id=complete.calendar_id,
        calendar_version=complete.calendar_version,
        selection_policy_version=complete.selection_policy_version,
        price_observations=filtered_prices,
        corporate_actions=complete.corporate_actions,
        source_vintages=complete.source_vintages,
    )
    _assert_code(
        "REALIZATION_PRICE_GRID_INCOMPLETE",
        lambda: realize_static_target_weight_total_return_10d(origin, incomplete),
    )


def test_ambiguous_action_slot_and_conflicting_revision_fail_closed(
    m2_006_fixture: dict[str, Any],
) -> None:
    origin = _origin_context(m2_006_fixture)
    origin_date = date.fromisoformat(m2_006_fixture["origin_date"])
    terminal_date = date.fromisoformat(m2_006_fixture["one_session_terminal_date"])
    base = _snapshot(
        m2_006_fixture,
        cutoff_date=terminal_date,
        include_from=origin_date,
        one_session_actions=True,
    )
    dividend = next(
        row
        for row in base.corporate_actions
        if row.action_type is CorporateActionType.CASH_DIVIDEND
    )
    duplicate_slot = replace(
        dividend,
        corporate_action_id="ACTION-AAA-DIVIDEND-DUPLICATE",
        source_revision_id="REV-ACTION-AAA-DIVIDEND-DUPLICATE",
    )
    ambiguous = MarketSnapshot(
        market_data_cutoff=base.market_data_cutoff,
        provenance=base.provenance,
        calendar_id=base.calendar_id,
        calendar_version=base.calendar_version,
        selection_policy_version=base.selection_policy_version,
        price_observations=base.price_observations,
        corporate_actions=(*base.corporate_actions, duplicate_slot),
        source_vintages=base.source_vintages,
    )
    _assert_code(
        "CORPORATE_ACTION_ORDER_AMBIGUOUS",
        lambda: realize_static_target_weight_hpl_1d(origin, ambiguous),
    )

    conflicting_revision = replace(
        dividend,
        source_revision_id="REV-ACTION-AAA-DIVIDEND-CORRECTED",
    )
    conflicting = MarketSnapshot(
        market_data_cutoff=base.market_data_cutoff,
        provenance=base.provenance,
        calendar_id=base.calendar_id,
        calendar_version=base.calendar_version,
        selection_policy_version=base.selection_policy_version,
        price_observations=base.price_observations,
        corporate_actions=(*base.corporate_actions, conflicting_revision),
        source_vintages=base.source_vintages,
    )
    _assert_code(
        "CORPORATE_ACTION_REVISION_CONFLICT",
        lambda: realize_static_target_weight_hpl_1d(origin, conflicting),
    )


def test_action_and_action_revision_ids_are_globally_unique_across_securities(
    m2_006_fixture: dict[str, Any],
) -> None:
    origin = _origin_context(m2_006_fixture)
    origin_date = date.fromisoformat(m2_006_fixture["origin_date"])
    terminal_date = date.fromisoformat(m2_006_fixture["one_session_terminal_date"])
    base = _snapshot(
        m2_006_fixture,
        cutoff_date=terminal_date,
        include_from=origin_date,
        one_session_actions=True,
    )
    dividend = next(
        row
        for row in base.corporate_actions
        if row.action_type is CorporateActionType.CASH_DIVIDEND
    )

    duplicate_action_id = replace(
        dividend,
        security_id="SECURITY-BBB",
        source_revision_id="REV-ACTION-BBB-UNIQUE",
    )
    duplicate_action_snapshot = MarketSnapshot(
        market_data_cutoff=base.market_data_cutoff,
        provenance=base.provenance,
        calendar_id=base.calendar_id,
        calendar_version=base.calendar_version,
        selection_policy_version=base.selection_policy_version,
        price_observations=base.price_observations,
        corporate_actions=(*base.corporate_actions, duplicate_action_id),
        source_vintages=base.source_vintages,
    )
    _assert_code(
        "CORPORATE_ACTION_REVISION_CONFLICT",
        lambda: realize_static_target_weight_hpl_1d(origin, duplicate_action_snapshot),
    )

    duplicate_source_revision_id = replace(
        dividend,
        corporate_action_id="ACTION-BBB-DIVIDEND-UNIQUE",
        security_id="SECURITY-BBB",
    )
    duplicate_revision_snapshot = MarketSnapshot(
        market_data_cutoff=base.market_data_cutoff,
        provenance=base.provenance,
        calendar_id=base.calendar_id,
        calendar_version=base.calendar_version,
        selection_policy_version=base.selection_policy_version,
        price_observations=base.price_observations,
        corporate_actions=(*base.corporate_actions, duplicate_source_revision_id),
        source_vintages=base.source_vintages,
    )
    _assert_code(
        "CORPORATE_ACTION_REVISION_CONFLICT",
        lambda: realize_static_target_weight_hpl_1d(origin, duplicate_revision_snapshot),
    )


def test_origin_and_realization_provider_policy_lineage_cannot_mix(
    m2_006_fixture: dict[str, Any],
) -> None:
    intent = _intent(m2_006_fixture)
    resolutions = _resolutions(m2_006_fixture, intent)
    origin_date = date.fromisoformat(m2_006_fixture["origin_date"])
    terminal_date = date.fromisoformat(m2_006_fixture["one_session_terminal_date"])
    origin_snapshot = _snapshot(
        m2_006_fixture,
        cutoff_date=origin_date,
        include_from=origin_date,
    )
    other_source_origin = MarketSnapshot(
        market_data_cutoff=origin_snapshot.market_data_cutoff,
        provenance=origin_snapshot.provenance,
        calendar_id=origin_snapshot.calendar_id,
        calendar_version=origin_snapshot.calendar_version,
        selection_policy_version=origin_snapshot.selection_policy_version,
        price_observations=tuple(
            replace(row, source="OTHER_EOD_V1") for row in origin_snapshot.price_observations
        ),
        corporate_actions=origin_snapshot.corporate_actions,
        source_vintages=tuple(
            replace(row, source="OTHER_EOD_V1") for row in origin_snapshot.source_vintages
        ),
    )
    _assert_code(
        "VALUATION_PROVIDER_MISMATCH",
        lambda: build_retail_valuation_origin(
            intent,
            resolutions,
            other_source_origin,
        ),
    )

    origin = build_retail_valuation_origin(intent, resolutions, origin_snapshot)
    realization = _snapshot(
        m2_006_fixture,
        cutoff_date=terminal_date,
        include_from=origin_date,
    )
    other_policy = MarketSnapshot(
        market_data_cutoff=realization.market_data_cutoff,
        provenance=realization.provenance,
        calendar_id=realization.calendar_id,
        calendar_version=realization.calendar_version,
        selection_policy_version="OTHER_SELECTION_POLICY_V1",
        price_observations=realization.price_observations,
        corporate_actions=realization.corporate_actions,
        source_vintages=realization.source_vintages,
    )
    _assert_code(
        "REALIZATION_SELECTION_POLICY_MISMATCH",
        lambda: realize_static_target_weight_hpl_1d(origin, other_policy),
    )
    other_source_realization = MarketSnapshot(
        market_data_cutoff=realization.market_data_cutoff,
        provenance=realization.provenance,
        calendar_id=realization.calendar_id,
        calendar_version=realization.calendar_version,
        selection_policy_version=realization.selection_policy_version,
        price_observations=tuple(
            replace(row, source="OTHER_EOD_V1") for row in realization.price_observations
        ),
        corporate_actions=realization.corporate_actions,
        source_vintages=tuple(
            replace(row, source="OTHER_EOD_V1") for row in realization.source_vintages
        ),
    )
    _assert_code(
        "REALIZATION_PROVIDER_MISMATCH",
        lambda: realize_static_target_weight_hpl_1d(
            origin,
            other_source_realization,
        ),
    )
