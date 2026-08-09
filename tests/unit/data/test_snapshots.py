from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal
from typing import Any, cast

import pytest

from equity_risk_engine.acquisition.contracts import (
    ProviderInstrumentClass,
    ProviderPolicyRef,
    ProviderResolutionCandidate,
    ResolutionRequest,
    resolve_candidate,
)
from equity_risk_engine.data.snapshots import (
    CorporateActionObservation,
    CorporateActionType,
    MarketPriceObservation,
    MarketSnapshot,
    QuantityPortfolioSnapshot,
    RetailPortfolioSnapshot,
    SnapshotContractError,
    SourceVintage,
)
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    parse_aware_instant,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.provenance import (
    ForecastEvidenceState,
    ForecastTiming,
    HistoryDisplayLabel,
    HistoryOrigin,
    HistoryProvenance,
    ProvenanceContractError,
)
from equity_risk_engine.domain.quantity_portfolio import (
    QuantityInstrumentType,
    QuantityPortfolioSource,
    QuantityPosition,
)
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode


def _assert_snapshot_code(expected: str, call: Any) -> SnapshotContractError:
    with pytest.raises(SnapshotContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def _assert_provenance_code(expected: str, call: Any) -> ProvenanceContractError:
    with pytest.raises(ProvenanceContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def _quantity_source(fixture: dict[str, Any]) -> QuantityPortfolioSource:
    as_of = parse_aware_instant("2026-11-27T18:00:00Z")
    rows = (
        QuantityPosition(
            portfolio_id="QUANTITY-BOOK",
            as_of_timestamp=as_of,
            security_id="SECURITY-LEV",
            ticker="lev",
            instrument_type=QuantityInstrumentType.ETF,
            quantity="-2",
            currency="USD",
            price="50",
            sector="UNKNOWN",
            country="US",
        ),
        QuantityPosition(
            portfolio_id="QUANTITY-BOOK",
            as_of_timestamp=as_of,
            security_id="SECURITY-AAA",
            ticker="aaa",
            instrument_type=QuantityInstrumentType.EQUITY,
            quantity="10",
            currency="USD",
            price="100",
            sector="TECHNOLOGY",
            country="US",
        ),
    )
    return QuantityPortfolioSource(
        portfolio_id="QUANTITY-BOOK",
        as_of_timestamp=as_of,
        base_currency="USD",
        cash_balance="25",
        snapshot_source=fixture["schema_version"],
        positions=rows,
    )


def _policy(fixture: dict[str, Any]) -> ProviderPolicyRef:
    return ProviderPolicyRef(**fixture["provider_policy"])


def _resolved_records(fixture: dict[str, Any]) -> tuple[Any, ...]:
    policy = _policy(fixture)
    outputs = []
    for ticker, key in (("AAA", "exact_candidate"), ("LEV", "complex_etf_candidate")):
        values = dict(fixture[key])
        values["provider"] = policy.provider
        values["instrument_class"] = ProviderInstrumentClass(values["instrument_class"])
        values["effective_from"] = date.fromisoformat(values["effective_from"])
        values["effective_to"] = date.fromisoformat(values["effective_to"])
        values["retrieval_instant"] = parse_aware_instant(values["retrieval_instant"])
        candidate = ProviderResolutionCandidate(**values)
        request = ResolutionRequest(
            source_intent_id="sha256-" + "1" * 64,
            entered_ticker=ticker.lower(),
            lookup_ticker=ticker,
            provider_policy=policy,
        )
        outputs.append(resolve_candidate(request, (candidate,)))
    return tuple(outputs)


def _prices(fixture: dict[str, Any]) -> tuple[MarketPriceObservation, ...]:
    return tuple(
        MarketPriceObservation(
            security_id=row["security_id"],
            trading_date=date.fromisoformat(row["trading_date"]),
            close=row["close"],
            adjusted_close=row["adjusted_close"],
            currency=row["currency"],
            source=row["source"],
            ingestion_timestamp=parse_aware_instant(row["ingestion_timestamp"]),
            available_at=parse_aware_instant(row["available_at"]),
            data_vintage_id=row["data_vintage_id"],
            source_revision_id=row["source_revision_id"],
        )
        for row in fixture["prices"]
    )


def _action(fixture: dict[str, Any]) -> CorporateActionObservation:
    row = fixture["corporate_action"]
    return CorporateActionObservation(
        corporate_action_id=row["corporate_action_id"],
        security_id=row["security_id"],
        effective_timestamp=parse_aware_instant(row["effective_timestamp"]),
        sequence_number=row["sequence_number"],
        action_type=CorporateActionType(row["action_type"]),
        split_ratio=row["split_ratio"],
        cash_dividend_per_post_action_share=row["cash_dividend_per_post_action_share"],
        available_at=parse_aware_instant(row["available_at"]),
        data_vintage_id=row["data_vintage_id"],
        source_revision_id=row["source_revision_id"],
    )


def _vintage(fixture: dict[str, Any], origin: HistoryOrigin) -> SourceVintage:
    row = fixture["source_vintage"]
    return SourceVintage(
        data_vintage_id=row["data_vintage_id"],
        source=row["source"],
        history_origin=origin,
        available_at=parse_aware_instant(row["available_at"]),
        canonical_table_digest=row["canonical_table_digest"],
    )


def _market_snapshot(fixture: dict[str, Any], prices: tuple[Any, ...]) -> MarketSnapshot:
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=parse_aware_instant("2026-11-27T18:05:00Z"),
        forecast_issued_at=parse_aware_instant("2026-11-27T18:10:00Z"),
    )
    return MarketSnapshot(
        market_data_cutoff=parse_aware_instant("2026-11-27T18:00:00Z"),
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version=fixture["selection_policy_version"],
        price_observations=prices,
        corporate_actions=(_action(fixture),),
        source_vintages=(_vintage(fixture, provenance.history_origin),),
    )


def test_quantity_snapshot_identity_is_order_invariant_and_sensitive(
    m1_006_fixture: dict[str, Any],
) -> None:
    source = _quantity_source(m1_006_fixture)
    snapshot = QuantityPortfolioSnapshot(source)
    reordered_source = QuantityPortfolioSource(
        portfolio_id=source.portfolio_id,
        as_of_timestamp=source.as_of_timestamp,
        base_currency=source.base_currency,
        cash_balance=source.cash_balance,
        snapshot_source=source.snapshot_source,
        positions=tuple(reversed(source.positions)),
    )
    reordered = QuantityPortfolioSnapshot(reordered_source)

    assert snapshot.portfolio_snapshot_id == reordered.portfolio_snapshot_id
    positions = cast(list[dict[str, object]], snapshot.canonical_payload()["positions"])
    assert [row["security_id"] for row in positions] == [
        "SECURITY-AAA",
        "SECURITY-LEV",
    ]
    mutated_position = replace(source.positions[0], price=Decimal("51"))
    mutated_source = QuantityPortfolioSource(
        portfolio_id=source.portfolio_id,
        as_of_timestamp=source.as_of_timestamp,
        base_currency=source.base_currency,
        cash_balance=source.cash_balance,
        snapshot_source=source.snapshot_source,
        positions=(mutated_position, source.positions[1]),
    )
    assert (
        QuantityPortfolioSnapshot(mutated_source).portfolio_snapshot_id
        != snapshot.portfolio_snapshot_id
    )


def test_retail_snapshot_commits_to_resolution_marks_and_canonical_order(
    m1_005_fixture: dict[str, Any],
    m1_006_fixture: dict[str, Any],
) -> None:
    intent = RetailPortfolioIntent(
        "1000",
        (RetailWeightRow("aaa", "0.6"), RetailWeightRow("lev", "0.4")),
    )
    records = list(_resolved_records(m1_005_fixture))
    records[0] = replace(records[0], source_intent_id=intent.source_intent_id)
    records[1] = replace(records[1], source_intent_id=intent.source_intent_id)
    snapshot = RetailPortfolioSnapshot(
        intent,
        tuple(records),
        {"SECURITY-AAA": "100", "SECURITY-LEV": "50"},
    )

    assert snapshot.portfolio_snapshot_id == m1_006_fixture["expected_retail_snapshot_id"]
    holdings = cast(list[dict[str, object]], snapshot.canonical_payload()["holdings"])
    assert [holding["security_id"] for holding in holdings] == [
        "SECURITY-AAA",
        "SECURITY-LEV",
    ]
    assert not hasattr(snapshot, "cash_balance")
    _assert_snapshot_code(
        "RETAIL_SNAPSHOT_MARK_MISMATCH",
        lambda: RetailPortfolioSnapshot(intent, tuple(records), {"SECURITY-AAA": "100"}),
    )


def test_retail_snapshot_nested_state_is_immutable_and_payload_is_defensive(
    m1_005_fixture: dict[str, Any],
) -> None:
    intent = RetailPortfolioIntent(
        "1000",
        (RetailWeightRow("aaa", "0.6"), RetailWeightRow("lev", "0.4")),
    )
    records = [
        replace(record, source_intent_id=intent.source_intent_id)
        for record in _resolved_records(m1_005_fixture)
    ]
    snapshot = RetailPortfolioSnapshot(
        intent,
        tuple(records),
        {"SECURITY-AAA": "100", "SECURITY-LEV": "50"},
    )
    original_id = snapshot.portfolio_snapshot_id
    holding: Any = snapshot.holdings[0]

    with pytest.raises(FrozenInstanceError):
        holding.approved_current_mark = Decimal("101")
    payload = snapshot.canonical_payload()
    payload_holdings = cast(list[dict[str, object]], payload["holdings"])
    payload_holdings[0]["approved_current_mark"] = Decimal("999")
    resolution = cast(dict[str, object], payload_holdings[0]["provider_resolution"])
    resolution["active"] = False

    assert snapshot.portfolio_snapshot_id == original_id
    assert snapshot.canonical_payload()["holdings"] != payload_holdings


def test_market_snapshot_is_order_invariant_and_correction_sensitive(
    m1_006_fixture: dict[str, Any],
) -> None:
    prices = _prices(m1_006_fixture)
    snapshot = _market_snapshot(m1_006_fixture, prices)
    reordered = _market_snapshot(m1_006_fixture, tuple(reversed(prices)))

    assert snapshot.market_snapshot_id == reordered.market_snapshot_id
    assert snapshot.market_snapshot_id == m1_006_fixture["expected_market_snapshot_id"]
    corrected = replace(prices[0], close=Decimal("100.01"), source_revision_id="PRICE-AAA-REV-2")
    changed = _market_snapshot(m1_006_fixture, (corrected, prices[1]))
    assert changed.market_snapshot_id != snapshot.market_snapshot_id
    with pytest.raises(FrozenInstanceError):
        snapshot.market_snapshot_id = "changed"  # type: ignore[misc]


def test_market_snapshot_identity_excludes_ingestion_timestamp(
    m1_006_fixture: dict[str, Any],
) -> None:
    prices = _prices(m1_006_fixture)
    replayed = replace(
        prices[0],
        ingestion_timestamp=parse_aware_instant("2026-11-27T18:09:00Z"),
    )

    original = _market_snapshot(m1_006_fixture, prices)
    reingested = _market_snapshot(m1_006_fixture, (replayed, prices[1]))
    assert original.market_snapshot_id == reingested.market_snapshot_id
    assert "ingestion_timestamp" not in prices[0].canonical_payload()


def test_market_snapshot_rejects_future_rows_and_origin_mismatch(
    m1_006_fixture: dict[str, Any],
) -> None:
    prices = _prices(m1_006_fixture)
    future = replace(prices[0], trading_date=date(2026, 11, 30))
    _assert_snapshot_code(
        "MARKET_SNAPSHOT_FUTURE_DATA",
        lambda: _market_snapshot(m1_006_fixture, (future, prices[1])),
    )
    wrong_origin = replace(
        _vintage(m1_006_fixture, HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION),
        history_origin=HistoryOrigin.ENGINE_ARCHIVED_VINTAGE,
    )
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=parse_aware_instant("2026-11-27T18:05:00Z"),
        forecast_issued_at=parse_aware_instant("2026-11-27T18:10:00Z"),
    )
    _assert_snapshot_code(
        "MARKET_SNAPSHOT_ORIGIN_MISMATCH",
        lambda: MarketSnapshot(
            market_data_cutoff=parse_aware_instant("2026-11-27T18:00:00Z"),
            provenance=provenance,
            calendar_id=US_EQUITIES_CALENDAR_ID,
            calendar_version=US_EQUITIES_CALENDAR_VERSION,
            selection_policy_version=m1_006_fixture["selection_policy_version"],
            price_observations=prices,
            corporate_actions=(_action(m1_006_fixture),),
            source_vintages=(wrong_origin,),
        ),
    )


def test_strict_snapshot_future_availability_fails_at_consumption(
    m1_006_fixture: dict[str, Any],
) -> None:
    prices = _prices(m1_006_fixture)
    issue = parse_aware_instant("2026-11-27T18:10:00Z")
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        history_origin=HistoryOrigin.ENGINE_ARCHIVED_VINTAGE,
        vintage_available_at=parse_aware_instant("2026-11-27T18:05:00Z"),
        forecast_issued_at=issue,
    )
    future_available = replace(prices[0], available_at=parse_aware_instant("2026-11-27T18:11:00Z"))
    snapshot = MarketSnapshot(
        market_data_cutoff=parse_aware_instant("2026-11-27T18:00:00Z"),
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version=m1_006_fixture["selection_policy_version"],
        price_observations=(future_available, prices[1]),
        corporate_actions=(_action(m1_006_fixture),),
        source_vintages=(_vintage(m1_006_fixture, provenance.history_origin),),
    )
    _assert_snapshot_code(
        "MARKET_SNAPSHOT_FUTURE_AVAILABILITY",
        lambda: snapshot.require_available_by(issue),
    )
    _assert_snapshot_code(
        "MARKET_SNAPSHOT_FORECAST_ISSUE_MISMATCH",
        lambda: snapshot.require_available_by(parse_aware_instant("2026-11-27T18:12:00Z")),
    )


def test_history_origin_mode_and_display_are_closed(m1_006_fixture: dict[str, Any]) -> None:
    issue = parse_aware_instant("2026-11-27T18:10:00Z")
    available = parse_aware_instant("2026-11-27T18:05:00Z")
    for origin_name, mode_name, label_name in m1_006_fixture["history_pairs"]:
        provenance = HistoryProvenance(
            historical_mode=HistoricalMode(mode_name),
            history_origin=HistoryOrigin(origin_name),
            vintage_available_at=available,
            forecast_issued_at=issue,
        )
        assert provenance.display_label is HistoryDisplayLabel(label_name)

    _assert_provenance_code(
        "HISTORY_MODE_ORIGIN_MISMATCH",
        lambda: HistoryProvenance(
            historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
            history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
            vintage_available_at=available,
            forecast_issued_at=issue,
        ),
    )
    _assert_provenance_code(
        "HISTORY_VINTAGE_NOT_AVAILABLE",
        lambda: HistoryProvenance(
            historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
            history_origin=HistoryOrigin.ENGINE_ARCHIVED_VINTAGE,
            vintage_available_at=parse_aware_instant("2026-11-27T18:10:00Z"),
            forecast_issued_at=issue,
        ),
    )


def test_forecast_timing_keeps_cutoff_issue_target_and_deadline_distinct(
    m1_006_fixture: dict[str, Any],
) -> None:
    values = m1_006_fixture["timing"]
    one = ForecastTiming(
        market_data_cutoff=parse_aware_instant(values["market_data_cutoff"]),
        forecast_issued_at=parse_aware_instant(values["forecast_issued_at"]),
        horizon_sessions=1,
    )
    ten = ForecastTiming(
        market_data_cutoff=parse_aware_instant(values["market_data_cutoff"]),
        forecast_issued_at=parse_aware_instant(values["forecast_issued_at"]),
        horizon_sessions=10,
    )

    assert one.target_session.isoformat() == values["next_session"]
    assert ten.target_session.isoformat() == values["tenth_session"]
    assert one.forward_deadline == ten.forward_deadline
    assert one.forward_deadline == parse_aware_instant(values["forward_deadline"])
    assert one.evidence_state is ForecastEvidenceState.STRICT_FORWARD


def test_late_forecast_is_research_only_and_invalid_timing_fails(
    m1_006_fixture: dict[str, Any],
) -> None:
    values = m1_006_fixture["timing"]
    late = ForecastTiming(
        market_data_cutoff=parse_aware_instant(values["market_data_cutoff"]),
        forecast_issued_at=parse_aware_instant(values["forward_deadline"]),
        horizon_sessions=1,
    )
    assert late.evidence_state is ForecastEvidenceState.RESEARCH_ONLY_LATE
    _assert_provenance_code(
        "FORECAST_TIMING_INVALID",
        lambda: ForecastTiming(
            market_data_cutoff=parse_aware_instant(values["market_data_cutoff"]),
            forecast_issued_at=parse_aware_instant(values["market_data_cutoff"]),
            horizon_sessions=1,
        ),
    )
