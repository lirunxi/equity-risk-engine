"""M3-008 explicit risk-artifact, capability, and seal evidence."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import date, timedelta
from hashlib import sha256
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    ModelResultStatus,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import EvaluationMethod, ModelFamily
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    ArtifactFile,
    SealedPackage,
)
from equity_risk_engine.persistence.risk_artifacts import (
    PARQUET_COMPRESSION,
    PARQUET_COMPRESSION_LEVEL,
    PARQUET_DATA_PAGE_VERSION,
    PARQUET_FORMAT_VERSION,
    PARQUET_MAX_PART_ROWS,
    PARQUET_MAX_ROW_GROUP_ROWS,
    ContributionRow,
    RiskArtifactBundle,
    RiskArtifactError,
    RiskSummaryRow,
    ScenarioPnlRow,
    TailScenarioPositionRow,
    TailScenarioRow,
    build_model_result_artifact,
    build_risk_sealed_package,
    validate_risk_artifact_package,
)
from equity_risk_engine.risk.contributions import (
    SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID,
)
from equity_risk_engine.risk.tails import (
    EXPLICIT_WEIGHT_NORMALIZATION_ID,
    WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
    WEIGHTED_EXACT_TAIL_MASS_ES_ID,
)

MODEL_ID = "model-sha256-" + "a" * 64
FITTED_MODEL_ID = "fitted-model-sha256-" + "b" * 64
RETURN_SNAPSHOT_ID = "sha256-" + "3" * 64
PORTFOLIO_SNAPSHOT_ID = "sha256-" + "4" * 64
MARKET_SNAPSHOT_ID = "sha256-" + "5" * 64
VALUATION_ORIGIN_ID = "sha256-" + "6" * 64
SCENARIO_SET_ID = "sha256-" + "7" * 64
VALUED_SCENARIO_SET_ID = "sha256-" + "8" * 64
SCENARIO_COUNT = 750


def _calculation(fixture: dict[str, Any]) -> CalculationIdentity:
    values = fixture["calculation"]
    return CalculationIdentity(
        run_type=RunType(values["run_type"]),
        as_of_timestamp=parse_aware_instant(values["as_of_timestamp"]),
        calculation_parameters=values["calculation_parameters"],
        code_source_id=values["code_source_id"],
        configuration_id=values["configuration_id"],
        market_snapshot_id=values["market_snapshot_id"],
        portfolio_snapshot_id=values["portfolio_snapshot_id"],
    )


def _attempt(fixture: dict[str, Any], calculation_id: str) -> AttemptRecord:
    events = fixture["events"]
    record = AttemptRecord.create(
        calculation_id,
        fixture["attempt_id"],
        parse_aware_instant(events["created"]),
    )
    record = record.transition(AttemptStatus.RUNNING, parse_aware_instant(events["running"]))
    return record.transition(AttemptStatus.COMPLETED, parse_aware_instant(events["terminal"]))


def _tail_spec(confidence: float) -> tuple[tuple[int, float], ...]:
    alpha_count = (1.0 - confidence) * SCENARIO_COUNT
    full_count = math.floor(alpha_count)
    boundary_fraction = alpha_count - full_count
    rows = [(SCENARIO_COUNT - 1 - rank, 1.0) for rank in range(full_count)]
    if boundary_fraction > 0.0:
        rows.append((SCENARIO_COUNT - 1 - full_count, boundary_fraction))
    return tuple(rows)


def _raw_es(confidence: float) -> float:
    spec = _tail_spec(confidence)
    return math.fsum(loss * fraction for loss, fraction in spec) / math.fsum(
        fraction for _, fraction in spec
    )


def _summary_rows(calculation_id: str, attempt_id: str) -> tuple[RiskSummaryRow, ...]:
    weight = 1.0 / SCENARIO_COUNT
    rows: list[RiskSummaryRow] = []
    for confidence in (0.95, 0.975, 0.99):
        boundary_loss = float(math.ceil(confidence * SCENARIO_COUNT) - 1)
        boundary_index = int(boundary_loss)
        has_es = confidence in {0.975, 0.99}
        es = _raw_es(confidence) if has_es else None
        tail = _tail_spec(confidence) if has_es else ()
        rows.append(
            RiskSummaryRow(
                calculation_id=calculation_id,
                attempt_id=attempt_id,
                model_id=MODEL_ID,
                evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL.value,
                confidence_level=confidence,
                horizon="ONE_US_SESSION",
                current_portfolio_value=1000.0,
                gross_market_exposure=1000.0,
                net_market_exposure=1000.0,
                currency="USD",
                amount_unit="USD_ABSOLUTE",
                analytical=False,
                validation_only=False,
                requested_scenario_count=None,
                observed_scenario_count=SCENARIO_COUNT,
                total_scenario_count=SCENARIO_COUNT,
                var_available=True,
                var_algorithm_id=WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
                raw_var=boundary_loss,
                public_var=boundary_loss,
                var_boundary_loss=boundary_loss,
                var_boundary_group_weight=weight,
                var_cumulative_mass_before=boundary_index * weight,
                var_cumulative_mass_after=(boundary_index + 1) * weight,
                es_available=has_es,
                es_algorithm_id=WEIGHTED_EXACT_TAIL_MASS_ES_ID if has_es else None,
                raw_es=es,
                public_es=es,
                es_consumed_tail_mass=(1.0 - confidence) if has_es else None,
                es_effective_tail_count=(
                    math.fsum(fraction for _, fraction in tail) if has_es else None
                ),
                es_boundary_loss=float(tail[-1][0]) if has_es else None,
                es_boundary_consumed_fraction=tail[-1][1] if has_es else None,
                weight_normalization_id=EXPLICIT_WEIGHT_NORMALIZATION_ID,
                original_weight_total=1.0,
                weight_normalization_factor=1.0,
                var_replication_mean=None,
                var_estimated_standard_error=None,
                var_interval_half_width=None,
                var_precision_tolerance=None,
                var_precision_status=None,
                es_replication_mean=None,
                es_estimated_standard_error=None,
                es_interval_half_width=None,
                es_precision_tolerance=None,
                es_precision_status=None,
                var_contribution_availability=ResultAvailability.NOT_APPLICABLE.value,
                es_contribution_availability=(
                    ResultAvailability.AVAILABLE.value
                    if has_es
                    else ResultAvailability.NOT_APPLICABLE.value
                ),
                tail_availability=ResultAvailability.AVAILABLE.value,
                model_result_status=ModelResultStatus.COMPLETED_WITH_WARNINGS.value,
                fitted_model_id=FITTED_MODEL_ID,
                return_snapshot_id=RETURN_SNAPSHOT_ID,
                portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
                market_snapshot_id=MARKET_SNAPSHOT_ID,
                valuation_origin_id=VALUATION_ORIGIN_ID,
                scenario_set_id=SCENARIO_SET_ID,
                valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
            )
        )
    return tuple(rows)


def _contribution_rows(calculation_id: str, attempt_id: str) -> tuple[ContributionRow, ...]:
    rows: list[ContributionRow] = []
    for confidence in (0.975, 0.99):
        raw_es = _raw_es(confidence)
        for dimension, member, group, value in (
            ("POSITION", "risk-a", "CORE", raw_es),
            ("CASH", "USD_CASH", "CASH", 0.0),
            ("SECTOR", "CORE", "CORE", raw_es),
        ):
            rows.append(
                ContributionRow(
                    calculation_id=calculation_id,
                    attempt_id=attempt_id,
                    model_id=MODEL_ID,
                    evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL.value,
                    confidence_level=confidence,
                    risk_measure="ES",
                    aggregation_dimension=dimension,
                    member_id=member,
                    group_id=group,
                    contribution_method="SCENARIO_EXACT_TAIL_MASS",
                    contribution_algorithm_id=SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID,
                    signed_loss_contribution=value,
                    raw_portfolio_risk=raw_es,
                    reconciliation_tolerance=1e-10,
                    currency="USD",
                    amount_unit="USD_ABSOLUTE",
                    fitted_model_id=FITTED_MODEL_ID,
                    portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
                    valuation_origin_id=VALUATION_ORIGIN_ID,
                )
            )
    return tuple(rows)


def _scenario_rows(calculation_id: str, attempt_id: str) -> tuple[ScenarioPnlRow, ...]:
    start = date(2020, 1, 1)
    weight = 1.0 / SCENARIO_COUNT
    return tuple(
        ScenarioPnlRow(
            calculation_id=calculation_id,
            attempt_id=attempt_id,
            model_id=MODEL_ID,
            evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL.value,
            scenario_id=f"historical/date-{(start + timedelta(days=index)).isoformat()}",
            source_date=start + timedelta(days=index),
            scenario_weight=weight,
            current_portfolio_value=1000.0,
            scenario_portfolio_value=1000.0 - float(index),
            signed_portfolio_pnl=-float(index),
            loss=float(index),
            currency="USD",
            amount_unit="USD_ABSOLUTE",
            fitted_model_id=FITTED_MODEL_ID,
            portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
            market_snapshot_id=MARKET_SNAPSHOT_ID,
            valuation_origin_id=VALUATION_ORIGIN_ID,
            scenario_set_id=SCENARIO_SET_ID,
            valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
            scenario_vector_id=f"sha256-{index + 1:064x}",
            scenario_valuation_id=f"sha256-{index + 1001:064x}",
        )
        for index in range(SCENARIO_COUNT)
    )


def _tail_rows(
    calculation_id: str,
    attempt_id: str,
) -> tuple[tuple[TailScenarioRow, ...], tuple[TailScenarioPositionRow, ...]]:
    start = date(2020, 1, 1)
    weight = 1.0 / SCENARIO_COUNT
    tails: list[TailScenarioRow] = []
    positions: list[TailScenarioPositionRow] = []
    for confidence in (0.975, 0.99):
        tail_set_id = f"historical-es-tail-{int(round(confidence * 10_000)):05d}"
        for rank, (index, fraction) in enumerate(_tail_spec(confidence), start=1):
            source_date = start + timedelta(days=index)
            scenario_id = f"historical/date-{source_date.isoformat()}"
            consumed = weight * fraction
            selection = "FULL_TAIL_MASS" if fraction == 1.0 else "PROPORTIONAL_BOUNDARY_MASS"
            tails.append(
                TailScenarioRow(
                    calculation_id=calculation_id,
                    attempt_id=attempt_id,
                    model_id=MODEL_ID,
                    evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL.value,
                    confidence_level=confidence,
                    tail_set_id=tail_set_id,
                    tail_rank=rank,
                    scenario_id=scenario_id,
                    source_date=source_date,
                    loss=float(index),
                    signed_portfolio_pnl=-float(index),
                    original_scenario_weight=weight,
                    es_consumed_weight=consumed,
                    es_consumed_fraction=fraction,
                    selection_reason=selection,
                    scenario_set_id=SCENARIO_SET_ID,
                    valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
                    scenario_vector_id=f"sha256-{index + 1:064x}",
                    scenario_valuation_id=f"sha256-{index + 1001:064x}",
                )
            )
            positions.extend(
                (
                    TailScenarioPositionRow(
                        calculation_id=calculation_id,
                        attempt_id=attempt_id,
                        model_id=MODEL_ID,
                        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL.value,
                        confidence_level=confidence,
                        tail_set_id=tail_set_id,
                        scenario_id=scenario_id,
                        component_type="POSITION",
                        component_id="risk-a",
                        group_id="CORE",
                        source_date=source_date,
                        signed_pnl=-float(index),
                        loss=float(index),
                        original_scenario_weight=weight,
                        es_consumed_weight=consumed,
                        es_consumed_fraction=fraction,
                        scenario_set_id=SCENARIO_SET_ID,
                        valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
                        scenario_valuation_id=f"sha256-{index + 1001:064x}",
                    ),
                    TailScenarioPositionRow(
                        calculation_id=calculation_id,
                        attempt_id=attempt_id,
                        model_id=MODEL_ID,
                        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL.value,
                        confidence_level=confidence,
                        tail_set_id=tail_set_id,
                        scenario_id=scenario_id,
                        component_type="CASH",
                        component_id="USD_CASH",
                        group_id="CASH",
                        source_date=source_date,
                        signed_pnl=0.0,
                        loss=0.0,
                        original_scenario_weight=weight,
                        es_consumed_weight=consumed,
                        es_consumed_fraction=fraction,
                        scenario_set_id=SCENARIO_SET_ID,
                        valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
                        scenario_valuation_id=f"sha256-{index + 1001:064x}",
                    ),
                )
            )
    return tuple(tails), tuple(positions)


def _bundle(calculation_id: str, attempt_id: str) -> RiskArtifactBundle:
    tails, positions = _tail_rows(calculation_id, attempt_id)
    result = build_model_result_artifact(
        calculation_id=calculation_id,
        attempt_id=attempt_id,
        model_family=ModelFamily.HISTORICAL_SIMULATION,
        model_id=MODEL_ID,
        fitted_model_id=FITTED_MODEL_ID,
        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        model_result_status=ModelResultStatus.COMPLETED_WITH_WARNINGS,
        observed_scenario_count=SCENARIO_COUNT,
    )
    return RiskArtifactBundle(
        model_result=result,
        risk_summary_rows=_summary_rows(calculation_id, attempt_id),
        contribution_rows=_contribution_rows(calculation_id, attempt_id),
        scenario_pnl_rows=_scenario_rows(calculation_id, attempt_id),
        tail_scenario_rows=tails,
        tail_scenario_position_rows=positions,
    )


def _package(fixture: dict[str, Any]) -> SealedPackage:
    calculation = _calculation(fixture)
    attempt = _attempt(fixture, calculation.calculation_id)
    envelope = FinancialResultEnvelope(attempt, {"risk_artifacts": "AVAILABLE"})
    return build_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        bundles=(_bundle(calculation.calculation_id, attempt.attempt_id),),
    )


def _sha256_id(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _resign(package: SealedPackage, overrides: dict[str, bytes]) -> SealedPackage:
    files = {artifact.relative_path: artifact.content for artifact in package.files}
    files.update(overrides)
    hashed = {
        path: content
        for path, content in files.items()
        if path not in {CHECKSUM_MANIFEST_PATH, SEAL_PATH}
    }
    lines = tuple(
        f"{sha256(content).hexdigest()}  {path}" for path, content in sorted(hashed.items())
    )
    checksum_content = ("\n".join(lines) + "\n").encode()
    calculation_hash = _sha256_id(files[CALCULATION_MANIFEST_PATH])
    attempt_hash = _sha256_id(files[ATTEMPT_MANIFEST_PATH])
    checksum_hash = _sha256_id(checksum_content)
    seal_content = canonical_json_bytes(
        {
            "attempt_id": package.attempt_id,
            "attempt_manifest_hash": attempt_hash,
            "attempt_status": package.attempt_status.value,
            "calculation_id": package.calculation_id,
            "calculation_manifest_hash": calculation_hash,
            "checksum_manifest_hash": checksum_hash,
            "schema_catalog": [
                {"schema_name": name, "schema_version": version}
                for name, version in package.schema_catalog
            ],
            "seal_version": package.seal_version,
        }
    )
    files[CHECKSUM_MANIFEST_PATH] = checksum_content
    files[SEAL_PATH] = seal_content
    return replace(
        package,
        files=tuple(ArtifactFile(path, content) for path, content in sorted(files.items())),
        checksum_lines=lines,
        checksum_manifest_hash=checksum_hash,
        calculation_manifest_hash=calculation_hash,
        attempt_manifest_hash=attempt_hash,
    )


def test_three_baseline_methods_have_exact_capability_shapes() -> None:
    common = {
        "calculation_id": "sha256-" + "1" * 64,
        "attempt_id": "123e4567-e89b-42d3-a456-426614174000",
        "model_id": MODEL_ID,
        "fitted_model_id": FITTED_MODEL_ID,
        "model_result_status": ModelResultStatus.COMPLETED,
    }
    analytical = build_model_result_artifact(
        **common,
        model_family=ModelFamily.DELTA_NORMAL,
        evaluation_method=EvaluationMethod.ANALYTICAL,
    )
    normal_mc = build_model_result_artifact(
        **common,
        model_family=ModelFamily.DELTA_NORMAL,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        requested_scenario_count=10_000,
    )
    historical = build_model_result_artifact(
        **common,
        model_family=ModelFamily.HISTORICAL_SIMULATION,
        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        observed_scenario_count=750,
    )

    assert analytical.scenario_pnl.state is ResultAvailability.NOT_APPLICABLE
    assert analytical.empirical_tail.state is ResultAvailability.NOT_APPLICABLE
    assert analytical.var_contributions.state is ResultAvailability.AVAILABLE
    assert analytical.es_contributions.state is ResultAvailability.AVAILABLE
    assert analytical.random_stream.state is ResultAvailability.NOT_APPLICABLE
    assert analytical.monte_carlo_precision.state is ResultAvailability.NOT_APPLICABLE
    assert normal_mc.validation_only is True
    assert normal_mc.requested_scenario_count == 10_000
    assert normal_mc.observed_scenario_count is None
    assert normal_mc.scenario_pnl.state is ResultAvailability.AVAILABLE
    assert normal_mc.empirical_tail.state is ResultAvailability.AVAILABLE
    assert normal_mc.random_stream.state is ResultAvailability.AVAILABLE
    assert normal_mc.monte_carlo_precision.state is ResultAvailability.AVAILABLE
    assert normal_mc.var_contributions.state is ResultAvailability.NOT_APPLICABLE
    assert normal_mc.es_contributions.state is ResultAvailability.NOT_APPLICABLE
    assert historical.requested_scenario_count is None
    assert historical.observed_scenario_count == 750
    assert historical.scenario_pnl.state is ResultAvailability.AVAILABLE
    assert historical.empirical_tail.state is ResultAvailability.AVAILABLE
    assert historical.var_contributions.state is ResultAvailability.NOT_APPLICABLE
    assert historical.es_contributions.state is ResultAvailability.AVAILABLE
    assert historical.random_stream.state is ResultAvailability.NOT_APPLICABLE
    assert historical.monte_carlo_precision.state is ResultAvailability.NOT_APPLICABLE


def test_historical_artifacts_roundtrip_deterministically_with_exact_parquet_schema(
    m1_007_fixture: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import equity_risk_engine.risk.historical as risk_module
    import equity_risk_engine.valuation.historical as valuation_module

    def forbidden(*args: object, **kwargs: object) -> object:
        del args, kwargs
        raise AssertionError("persistence must not recalculate financial results")

    monkeypatch.setattr(risk_module, "calculate_historical_risk", forbidden)
    monkeypatch.setattr(valuation_module, "value_historical_scenarios", forbidden)
    first = _package(m1_007_fixture)
    second = _package(m1_007_fixture)
    validated = validate_risk_artifact_package(first)

    assert first.files == second.files
    assert len(validated.bundles) == 1
    assert (
        validated.bundles[0].scenario_pnl_rows
        == _bundle(
            validated.package.calculation_id,
            validated.package.attempt_id,
        ).scenario_pnl_rows
    )
    assert dict(validated.package.schema_catalog) == {
        "contribution": "1.0",
        "model-result": "1.0",
        "risk-summary": "1.0",
        "scenario-pnl": "1.0",
        "tail-scenario": "1.0",
        "tail-scenario-position": "1.0",
    }
    parquet_artifacts = [
        artifact
        for artifact in validated.package.files
        if artifact.relative_path.endswith(".parquet")
    ]
    assert len(parquet_artifacts) == 5
    for artifact in parquet_artifacts:
        parquet = pq.ParquetFile(pa.BufferReader(artifact.content))
        metadata = parquet.schema_arrow.metadata
        assert metadata is not None
        assert metadata[b"engine.schema_version"] == b"1.0"
        assert metadata[b"calculation_id"] == validated.package.calculation_id.encode()
        assert metadata[b"attempt_id"] == validated.package.attempt_id.encode()
        assert json.loads(metadata[b"engine.primary_key_fields"]) != []
        assert metadata[b"engine.parquet.format_version"] == PARQUET_FORMAT_VERSION.encode()
        assert metadata[b"engine.parquet.data_page_version"] == (PARQUET_DATA_PAGE_VERSION.encode())
        assert metadata[b"engine.parquet.compression"] == PARQUET_COMPRESSION.encode()
        assert (
            metadata[b"engine.parquet.compression_level"] == str(PARQUET_COMPRESSION_LEVEL).encode()
        )
        assert (
            metadata[b"engine.parquet.max_row_group_rows"]
            == str(PARQUET_MAX_ROW_GROUP_ROWS).encode()
        )
        assert metadata[b"engine.parquet.max_part_rows"] == str(PARQUET_MAX_PART_ROWS).encode()
        assert parquet.metadata.format_version == PARQUET_FORMAT_VERSION
        assert all(
            parquet.metadata.row_group(group).column(column).compression
            == PARQUET_COMPRESSION.upper()
            for group in range(parquet.metadata.num_row_groups)
            for column in range(parquet.metadata.num_columns)
        )


def test_wrong_algorithms_false_sector_and_cross_table_lineage_fail_closed(
    m1_007_fixture: dict[str, Any],
) -> None:
    calculation = _calculation(m1_007_fixture)
    attempt = _attempt(m1_007_fixture, calculation.calculation_id)
    bundle = _bundle(calculation.calculation_id, attempt.attempt_id)

    wrong_algorithm = replace(bundle.risk_summary_rows[0], var_algorithm_id="OTHER_VAR_V1")
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_VALUE_INVALID"):
        RiskArtifactBundle(
            model_result=bundle.model_result,
            risk_summary_rows=(wrong_algorithm, *bundle.risk_summary_rows[1:]),
            contribution_rows=bundle.contribution_rows,
            scenario_pnl_rows=bundle.scenario_pnl_rows,
            tail_scenario_rows=bundle.tail_scenario_rows,
            tail_scenario_position_rows=bundle.tail_scenario_position_rows,
        )

    wrong_contribution_algorithm = replace(
        bundle.contribution_rows[0],
        contribution_algorithm_id="OTHER_CONTRIBUTION_V1",
    )
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_CONTRIBUTION_INVALID"):
        RiskArtifactBundle(
            model_result=bundle.model_result,
            risk_summary_rows=bundle.risk_summary_rows,
            contribution_rows=(
                wrong_contribution_algorithm,
                *bundle.contribution_rows[1:],
            ),
            scenario_pnl_rows=bundle.scenario_pnl_rows,
            tail_scenario_rows=bundle.tail_scenario_rows,
            tail_scenario_position_rows=bundle.tail_scenario_position_rows,
        )

    wrong_contribution_lineage = replace(
        bundle.contribution_rows[0],
        valuation_origin_id="sha256-" + "9" * 64,
    )
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_LINEAGE_MISMATCH"):
        RiskArtifactBundle(
            model_result=bundle.model_result,
            risk_summary_rows=bundle.risk_summary_rows,
            contribution_rows=(
                wrong_contribution_lineage,
                *bundle.contribution_rows[1:],
            ),
            scenario_pnl_rows=bundle.scenario_pnl_rows,
            tail_scenario_rows=bundle.tail_scenario_rows,
            tail_scenario_position_rows=bundle.tail_scenario_position_rows,
        )

    sector_index = next(
        index
        for index, row in enumerate(bundle.contribution_rows)
        if row.aggregation_dimension == "SECTOR"
    )
    false_sector = replace(
        bundle.contribution_rows[sector_index],
        signed_loss_contribution=(
            bundle.contribution_rows[sector_index].signed_loss_contribution + 1.0
        ),
    )
    false_sector_rows = list(bundle.contribution_rows)
    false_sector_rows[sector_index] = false_sector
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED"):
        RiskArtifactBundle(
            model_result=bundle.model_result,
            risk_summary_rows=bundle.risk_summary_rows,
            contribution_rows=tuple(false_sector_rows),
            scenario_pnl_rows=bundle.scenario_pnl_rows,
            tail_scenario_rows=bundle.tail_scenario_rows,
            tail_scenario_position_rows=bundle.tail_scenario_position_rows,
        )

    invented_group = replace(
        bundle.contribution_rows[sector_index],
        aggregation_dimension="GROUP",
    )
    invented_group_rows = list(bundle.contribution_rows)
    invented_group_rows[sector_index] = invented_group
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_CONTRIBUTION_INVALID"):
        RiskArtifactBundle(
            model_result=bundle.model_result,
            risk_summary_rows=bundle.risk_summary_rows,
            contribution_rows=tuple(invented_group_rows),
            scenario_pnl_rows=bundle.scenario_pnl_rows,
            tail_scenario_rows=bundle.tail_scenario_rows,
            tail_scenario_position_rows=bundle.tail_scenario_position_rows,
        )

    wrong_lineage = replace(
        bundle.scenario_pnl_rows[0],
        portfolio_snapshot_id="sha256-" + "9" * 64,
    )
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_LINEAGE_MISMATCH"):
        RiskArtifactBundle(
            model_result=bundle.model_result,
            risk_summary_rows=bundle.risk_summary_rows,
            contribution_rows=bundle.contribution_rows,
            scenario_pnl_rows=(wrong_lineage, *bundle.scenario_pnl_rows[1:]),
            tail_scenario_rows=bundle.tail_scenario_rows,
            tail_scenario_position_rows=bundle.tail_scenario_position_rows,
        )


def test_resigned_wrong_parquet_codec_is_rejected(m1_007_fixture: dict[str, Any]) -> None:
    package = _package(m1_007_fixture)
    target = next(
        artifact
        for artifact in package.files
        if "/tables/risk-summary.v1/" in artifact.relative_path
    )
    table = pq.read_table(pa.BufferReader(target.content))
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        version=PARQUET_FORMAT_VERSION,
        data_page_version=PARQUET_DATA_PAGE_VERSION,
        compression=None,
        row_group_size=PARQUET_MAX_ROW_GROUP_ROWS,
        use_dictionary=False,
        write_statistics=True,
    )
    resigned = _resign(package, {target.relative_path: sink.getvalue().to_pybytes()})

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_PARQUET_POLICY_MISMATCH"):
        validate_risk_artifact_package(resigned)


def test_input_checksum_and_seal_tampering_fail_closed(
    m1_007_fixture: dict[str, Any],
) -> None:
    calculation = _calculation(m1_007_fixture)
    attempt = _attempt(m1_007_fixture, calculation.calculation_id)
    bundle = _bundle(calculation.calculation_id, attempt.attempt_id)
    broken_summary = replace(bundle.risk_summary_rows[1], public_es=0.0)
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED"):
        RiskArtifactBundle(
            model_result=bundle.model_result,
            risk_summary_rows=(
                bundle.risk_summary_rows[0],
                broken_summary,
                bundle.risk_summary_rows[2],
            ),
            contribution_rows=bundle.contribution_rows,
            scenario_pnl_rows=bundle.scenario_pnl_rows,
            tail_scenario_rows=bundle.tail_scenario_rows,
            tail_scenario_position_rows=bundle.tail_scenario_position_rows,
        )

    package = _package(m1_007_fixture)
    result_path = next(
        artifact.relative_path
        for artifact in package.files
        if artifact.relative_path.endswith("model-result.v1.json")
    )
    result_payload = json.loads(
        next(row.content for row in package.files if row.relative_path == result_path)
    )
    result_payload["requested_scenario_count"] = 1
    false_result = _resign(package, {result_path: canonical_json_bytes(result_payload)})
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_SCENARIO_COUNT_INVALID"):
        validate_risk_artifact_package(false_result)

    files = list(package.files)
    target = next(
        index for index, row in enumerate(files) if row.relative_path.endswith(".parquet")
    )
    files[target] = ArtifactFile(files[target].relative_path, files[target].content + b"tampered")
    with pytest.raises(RiskArtifactError, match="SEALED_PACKAGE_CHECKSUM_MISMATCH"):
        validate_risk_artifact_package(replace(package, files=tuple(files)))
    with pytest.raises(RiskArtifactError, match="SEALED_PACKAGE_SEAL_MISMATCH"):
        validate_risk_artifact_package(replace(package, seal_version="2.0"))
