import math
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from typing import NoReturn, cast

import numpy as np
import pytest

from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.risk.covariance import (
    CONDITION_NUMBER_FAILURE_THRESHOLD,
    CONDITION_NUMBER_WARNING_THRESHOLD,
    COVARIANCE_CONDITION_WARNING,
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
    MAX_RELATIVE_SYMMETRY_RESIDUAL,
    CholeskyStatus,
    CovarianceError,
    assess_covariance_health,
    estimate_ledoit_wolf_covariance,
)


def _assert_code(expected: str, call: Callable[[], object]) -> CovarianceError:
    with pytest.raises(CovarianceError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def _direct_formula(
    returns: tuple[tuple[float, ...], ...],
) -> tuple[list[list[float]], dict[str, float]]:
    """Independent scalar-loop transcription of the accepted D118 formula."""

    n = len(returns)
    p = len(returns[0])
    means = [math.fsum(row[column] for row in returns) / n for column in range(p)]
    centered = [[row[column] - means[column] for column in range(p)] for row in returns]
    sample = [
        [math.fsum(centered[row][i] * centered[row][j] for row in range(n)) / n for j in range(p)]
        for i in range(p)
    ]
    mu = math.fsum(sample[index][index] for index in range(p)) / p
    target = [[mu if i == j else 0.0 for j in range(p)] for i in range(p)]
    d2 = math.fsum((sample[i][j] - target[i][j]) ** 2 for i in range(p) for j in range(p))
    bbar2 = math.fsum(
        math.fsum(
            (centered[row][i] * centered[row][j] - sample[i][j]) ** 2
            for i in range(p)
            for j in range(p)
        )
        for row in range(n)
    ) / (n * n)
    b2 = min(max(bbar2, 0.0), d2)
    shrinkage = 0.0 if d2 == 0.0 else b2 / d2
    covariance = [
        [(1.0 - shrinkage) * sample[i][j] + shrinkage * target[i][j] for j in range(p)]
        for i in range(p)
    ]
    return covariance, {
        "b2": b2,
        "bbar2": bbar2,
        "d2": d2,
        "lambda": shrinkage,
        "mu": mu,
    }


def test_estimator_matches_independent_direct_formula_and_denominator_n() -> None:
    returns = (
        (1.0, 2.0),
        (2.0, 1.0),
        (3.0, 4.0),
    )
    expected, diagnostic = _direct_formula(returns)

    result = estimate_ledoit_wolf_covariance(returns, require_cholesky=True)

    np.testing.assert_allclose(result.covariance, expected, rtol=1e-15, atol=1e-15)
    assert result.estimation.estimator_id == LEDOIT_WOLF_SCALED_IDENTITY_ID
    assert result.estimation.observation_count == 3
    assert result.estimation.factor_count == 2
    assert math.isclose(result.estimation.target_scale, diagnostic["mu"], abs_tol=1e-15)
    assert math.isclose(result.estimation.target_distance, diagnostic["d2"], abs_tol=1e-15)
    assert math.isclose(
        result.estimation.raw_shrinkage_numerator,
        diagnostic["bbar2"],
        abs_tol=1e-15,
    )
    assert math.isclose(
        result.estimation.capped_shrinkage_numerator,
        diagnostic["b2"],
        abs_tol=1e-15,
    )
    assert math.isclose(
        result.estimation.shrinkage_intensity,
        diagnostic["lambda"],
        abs_tol=1e-15,
    )
    assert result.health.cholesky_status is CholeskyStatus.SUCCEEDED

    centered = np.asarray(returns) - np.mean(np.asarray(returns), axis=0)
    denominator_n_sample = centered.T @ centered / len(returns)
    denominator_n_minus_one_sample = centered.T @ centered / (len(returns) - 1)
    assert not np.allclose(result.covariance, denominator_n_minus_one_sample)
    assert not np.array_equal(denominator_n_sample, denominator_n_minus_one_sample)


def test_shrinkage_is_explicitly_capped_and_all_diagnostics_are_retained() -> None:
    returns = (
        (0.0, 0.0),
        (1.0, 0.0),
        (0.0, 1.0),
    )
    expected, diagnostic = _direct_formula(returns)

    result = estimate_ledoit_wolf_covariance(returns)

    assert diagnostic["bbar2"] > diagnostic["d2"]
    assert result.estimation.raw_shrinkage_numerator > result.estimation.target_distance
    assert result.estimation.capped_shrinkage_numerator == result.estimation.target_distance
    assert result.estimation.shrinkage_intensity == 1.0
    np.testing.assert_allclose(result.covariance, expected, rtol=0.0, atol=1e-16)
    assert result.covariance == (
        (result.estimation.target_scale, 0.0),
        (0.0, result.estimation.target_scale),
    )
    payload = result.canonical_payload()
    estimation = cast(dict[str, object], payload["estimation"])
    assert estimation == {
        "capped_shrinkage_numerator": result.estimation.capped_shrinkage_numerator,
        "estimator_id": LEDOIT_WOLF_SCALED_IDENTITY_ID,
        "factor_count": 2,
        "observation_count": 3,
        "raw_shrinkage_numerator": result.estimation.raw_shrinkage_numerator,
        "shrinkage_intensity": 1.0,
        "target_distance": result.estimation.target_distance,
        "target_scale": result.estimation.target_scale,
    }
    assert payload["covariance"] == [list(row) for row in result.covariance]


def test_bounded_workspace_preserves_the_original_vectorized_reduction_bitwise() -> None:
    returns = np.asarray(
        [[math.sin((row + 1) * (column + 2)) / 100.0 for column in range(7)] for row in range(17)],
        dtype=np.float64,
    )
    original = returns.copy()
    n = float(returns.shape[0])
    means = np.sum(returns, axis=0, dtype=np.float64) / n
    centered = returns - means
    sample = (centered.T @ centered) / n
    outer_products = centered[:, :, np.newaxis] * centered[:, np.newaxis, :]
    deviations = outer_products - sample
    expected_numerator = float(np.sum(deviations * deviations, dtype=np.float64) / (n * n))

    result = estimate_ledoit_wolf_covariance(returns)

    assert result.estimation.raw_shrinkage_numerator == expected_numerator
    np.testing.assert_array_equal(returns, original)


def test_d2_zero_uses_canonical_zero_shrinkage_without_changing_covariance() -> None:
    returns = ((-1.0,), (0.0,), (2.0,), (5.0,))
    expected, diagnostic = _direct_formula(returns)

    result = estimate_ledoit_wolf_covariance(returns)

    assert diagnostic["d2"] == 0.0
    assert result.estimation.target_distance == 0.0
    assert result.estimation.shrinkage_intensity == 0.0
    np.testing.assert_allclose(result.covariance, expected, rtol=0.0, atol=0.0)


def test_replay_row_permutation_and_factor_permutation_are_deterministic() -> None:
    returns = np.asarray(
        [
            [-0.08, 0.03, 0.01],
            [0.04, -0.02, 0.07],
            [0.01, 0.09, -0.04],
            [-0.03, 0.02, 0.05],
            [0.06, -0.01, -0.02],
        ],
        dtype=np.float64,
    )
    original_copy = returns.copy()

    first = estimate_ledoit_wolf_covariance(returns)
    replay = estimate_ledoit_wolf_covariance(returns)
    reordered_rows = estimate_ledoit_wolf_covariance(returns[[4, 1, 3, 0, 2], :])
    permutation = (2, 0, 1)
    reordered_factors = estimate_ledoit_wolf_covariance(returns[:, permutation])

    assert first == replay
    np.testing.assert_array_equal(returns, original_copy)
    np.testing.assert_allclose(reordered_rows.covariance, first.covariance, rtol=2e-15, atol=1e-18)
    expected_permutation = np.asarray(first.covariance)[np.ix_(permutation, permutation)]
    np.testing.assert_allclose(
        reordered_factors.covariance,
        expected_permutation,
        rtol=2e-15,
        atol=1e-18,
    )
    assert reordered_factors.estimation.shrinkage_intensity == pytest.approx(
        first.estimation.shrinkage_intensity,
        rel=2e-15,
        abs=1e-18,
    )


@pytest.mark.parametrize(
    ("expected", "value", "field"),
    (
        ("RISK_RETURN_OBSERVATION_COUNT_INVALID", ((1.0, 2.0),), "observation_count"),
        (
            "RISK_RETURN_FACTOR_COUNT_INVALID",
            np.empty((2, 0), dtype=np.float64),
            "factor_count",
        ),
        ("RISK_MATRIX_INVALID", (1.0, 2.0), "returns"),
        ("RISK_MATRIX_INVALID", ((1.0,), (1.0, 2.0)), "returns"),
        ("RISK_MATRIX_NONFINITE", ((1.0,), (math.nan,)), "returns"),
        ("RISK_MATRIX_NONFINITE", ((1.0,), (math.inf,)), "returns"),
    ),
)
def test_return_matrix_validation_fails_closed(
    expected: str,
    value: object,
    field: str,
) -> None:
    error = _assert_code(expected, lambda: estimate_ledoit_wolf_covariance(value))
    assert error.field == field


def test_finite_input_that_overflows_an_intermediate_fails_without_fallback() -> None:
    huge = np.finfo(np.float64).max
    error = _assert_code(
        "RISK_COVARIANCE_NUMERICAL_INVALID",
        lambda: estimate_ledoit_wolf_covariance(((huge, 0.0), (-huge, 1.0))),
    )
    assert error.field in {
        "centered_returns",
        "sample_covariance",
        "shrinkage_target",
        "target_scale",
        "target_distance",
        "raw_shrinkage_numerator",
    }


@pytest.mark.parametrize(
    ("expected", "value"),
    (
        ("RISK_COVARIANCE_NOT_SQUARE", ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))),
        ("RISK_COVARIANCE_NOT_SQUARE", np.empty((0, 0), dtype=np.float64)),
        ("RISK_MATRIX_INVALID", (1.0, 2.0)),
        ("RISK_MATRIX_NONFINITE", ((1.0, 0.0), (0.0, math.nan))),
        ("RISK_COVARIANCE_DIAGONAL_NONPOSITIVE", ((0.0, 9.0), (-9.0, 1.0))),
        ("RISK_COVARIANCE_DIAGONAL_NONPOSITIVE", ((-1.0, 0.0), (0.0, 1.0))),
    ),
)
def test_matrix_shape_finite_and_diagonal_gates_precede_later_checks(
    expected: str,
    value: object,
) -> None:
    _assert_code(expected, lambda: assess_covariance_health(value))


def test_symmetry_threshold_records_only_the_permitted_average_and_original_residual() -> None:
    within_delta = 0.5e-12
    candidate = np.asarray(((1.0, within_delta), (0.0, 1.0)), dtype=np.float64)
    original = candidate.copy()

    result = assess_covariance_health(candidate)

    expected_residual = np.linalg.norm(candidate - candidate.T, ord="fro") / np.linalg.norm(
        candidate, ord="fro"
    )
    assert 0.0 < expected_residual < MAX_RELATIVE_SYMMETRY_RESIDUAL
    assert result.evidence.original_relative_symmetry_residual == expected_residual
    assert result.evidence.symmetrized is True
    assert result.covariance == ((1.0, within_delta / 2.0), (within_delta / 2.0, 1.0))
    np.testing.assert_array_equal(candidate, original)

    outside = ((1.0, 2.0e-12), (0.0, 1.0))
    error = _assert_code(
        "RISK_COVARIANCE_ASYMMETRIC",
        lambda: assess_covariance_health(outside),
    )
    assert error.field == "relative_symmetry_residual"


def test_exactly_symmetric_matrix_is_not_reported_as_symmetrized() -> None:
    result = assess_covariance_health(((2.0, 0.5), (0.5, 1.0)))

    assert result.evidence.original_relative_symmetry_residual == 0.0
    assert result.evidence.symmetrized is False
    assert result.evidence.policy_id == COVARIANCE_HEALTH_POLICY_ID


def test_positive_diagonal_does_not_hide_nonpositive_eigenvalue_or_repair_it() -> None:
    candidate = ((1.0, 2.0), (2.0, 1.0))

    error = _assert_code(
        "RISK_COVARIANCE_EIGENVALUE_NONPOSITIVE",
        lambda: assess_covariance_health(candidate),
    )

    assert error.field == "minimum_eigenvalue"


def test_condition_warning_and_failure_use_strict_thresholds_on_both_sides() -> None:
    at_warning = assess_covariance_health(((1.0, 0.0), (0.0, CONDITION_NUMBER_WARNING_THRESHOLD)))
    above_warning_value = math.nextafter(CONDITION_NUMBER_WARNING_THRESHOLD, math.inf)
    above_warning = assess_covariance_health(((1.0, 0.0), (0.0, above_warning_value)))
    at_failure = assess_covariance_health(((1.0, 0.0), (0.0, CONDITION_NUMBER_FAILURE_THRESHOLD)))
    above_failure_value = math.nextafter(CONDITION_NUMBER_FAILURE_THRESHOLD, math.inf)

    assert at_warning.evidence.condition_number == CONDITION_NUMBER_WARNING_THRESHOLD
    assert at_warning.evidence.finding_codes == ()
    assert above_warning.evidence.condition_number == above_warning_value
    assert above_warning.evidence.finding_codes == (COVARIANCE_CONDITION_WARNING,)
    assert at_failure.evidence.condition_number == CONDITION_NUMBER_FAILURE_THRESHOLD
    assert at_failure.evidence.finding_codes == (COVARIANCE_CONDITION_WARNING,)
    _assert_code(
        "RISK_COVARIANCE_CONDITION_EXCEEDED",
        lambda: assess_covariance_health(((1.0, 0.0), (0.0, above_failure_value))),
    )


def test_cholesky_is_capability_conditional_and_failure_is_not_repaired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate = ((2.0, 0.2), (0.2, 1.0))
    not_requested = assess_covariance_health(candidate)
    requested = assess_covariance_health(candidate, require_cholesky=True)

    assert not_requested.evidence.cholesky_status is CholeskyStatus.NOT_REQUESTED
    assert requested.evidence.cholesky_status is CholeskyStatus.SUCCEEDED

    def fail_cholesky(_: object) -> NoReturn:
        raise np.linalg.LinAlgError("synthetic failure")

    monkeypatch.setattr(np.linalg, "cholesky", fail_cholesky)
    still_not_requested = assess_covariance_health(candidate)
    assert still_not_requested.evidence.cholesky_status is CholeskyStatus.NOT_REQUESTED
    _assert_code(
        "RISK_COVARIANCE_CHOLESKY_FAILED",
        lambda: assess_covariance_health(candidate, require_cholesky=True),
    )


def test_no_clipping_jitter_substitution_reuse_or_asset_drop_occurs() -> None:
    constant_returns = ((1.0, 1.0), (1.0, 1.0), (1.0, 1.0))
    error = _assert_code(
        "RISK_COVARIANCE_DIAGONAL_NONPOSITIVE",
        lambda: estimate_ledoit_wolf_covariance(constant_returns),
    )
    assert error.field == "covariance_diagonal"

    rank_deficient = ((1.0, 1.0), (1.0, 1.0))
    _assert_code(
        "RISK_COVARIANCE_EIGENVALUE_NONPOSITIVE",
        lambda: assess_covariance_health(rank_deficient),
    )

    regular = estimate_ledoit_wolf_covariance(((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
    assert len(regular.covariance) == 2
    assert all(len(row) == 2 for row in regular.covariance)
    assert regular.estimation.shrinkage_intensity == 1.0


def test_error_order_is_diagonal_then_symmetry_then_eigenvalue_then_condition() -> None:
    diagonal_and_asymmetric = ((0.0, 100.0), (0.0, 1.0))
    asymmetric_and_indefinite = ((1.0, 3.0), (2.0, 1.0))
    indefinite = ((1.0, 2.0), (2.0, 1.0))
    ill_conditioned = (
        (1.0, 0.0),
        (0.0, math.nextafter(CONDITION_NUMBER_FAILURE_THRESHOLD, math.inf)),
    )

    _assert_code(
        "RISK_COVARIANCE_DIAGONAL_NONPOSITIVE",
        lambda: assess_covariance_health(diagonal_and_asymmetric),
    )
    _assert_code(
        "RISK_COVARIANCE_ASYMMETRIC",
        lambda: assess_covariance_health(asymmetric_and_indefinite),
    )
    _assert_code(
        "RISK_COVARIANCE_EIGENVALUE_NONPOSITIVE",
        lambda: assess_covariance_health(indefinite),
    )
    _assert_code(
        "RISK_COVARIANCE_CONDITION_EXCEEDED",
        lambda: assess_covariance_health(ill_conditioned),
    )


def test_canonical_evidence_is_complete_python_owned_and_records_warning() -> None:
    result = assess_covariance_health(
        ((1.0, 0.0), (0.0, CONDITION_NUMBER_FAILURE_THRESHOLD)),
        require_cholesky=True,
    )
    payload = result.canonical_payload()
    matrix_health = cast(dict[str, object], payload["matrix_health"])

    assert payload["covariance"] == [
        [1.0, 0.0],
        [0.0, CONDITION_NUMBER_FAILURE_THRESHOLD],
    ]
    assert matrix_health == {
        "cholesky_status": "SUCCEEDED",
        "condition_number": CONDITION_NUMBER_FAILURE_THRESHOLD,
        "finding_codes": ["COVARIANCE_CONDITION_WARNING"],
        "maximum_eigenvalue": CONDITION_NUMBER_FAILURE_THRESHOLD,
        "minimum_eigenvalue": 1.0,
        "original_relative_symmetry_residual": 0.0,
        "policy_id": COVARIANCE_HEALTH_POLICY_ID,
        "symmetrized": False,
    }
    assert isinstance(payload["covariance"], list)
    assert all(isinstance(row, list) for row in cast(list[object], payload["covariance"]))


def test_estimate_and_evidence_records_are_frozen() -> None:
    result = estimate_ledoit_wolf_covariance(((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))

    with pytest.raises(FrozenInstanceError):
        result.estimation.target_scale = 99.0  # type: ignore[misc]
    with pytest.raises(TypeError):
        result.covariance[0][0] = 99.0  # type: ignore[index]


@pytest.mark.parametrize("invalid", (1, 0, "yes", None))
def test_cholesky_request_requires_an_exact_boolean(invalid: object) -> None:
    error = _assert_code(
        "RISK_COVARIANCE_REQUEST_INVALID",
        lambda: assess_covariance_health(((1.0,),), require_cholesky=cast(bool, invalid)),
    )
    assert error.field == "require_cholesky"
