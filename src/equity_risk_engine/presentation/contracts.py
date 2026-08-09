"""Static presentation, reconciliation, claim, and accessibility contracts."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Self, TypeAlias

from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    FindingCode,
    HistoricalMode,
    PortfolioMode,
)
from equity_risk_engine.persistence.contracts import (
    SourceCellLocator,
    read_source_cell,
    validate_sealed_package,
)


class PresentationSection(StrEnum):
    """Closed six-section retail information architecture in display order."""

    PORTFOLIO_BUILDER = "PORTFOLIO_BUILDER"
    ANALYSIS_OVERVIEW = "ANALYSIS_OVERVIEW"
    RISK_AND_MODEL_COMPARISON = "RISK_AND_MODEL_COMPARISON"
    RISK_DRIVERS = "RISK_DRIVERS"
    BACKTESTING = "BACKTESTING"
    DATA_METHODOLOGY_AND_LINEAGE = "DATA_METHODOLOGY_AND_LINEAGE"


class CalibrationInterpretation(StrEnum):
    """Only permitted user-facing calibration interpretations."""

    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"
    NO_EVIDENCE_OF_MISCALIBRATION = "NO_EVIDENCE_OF_MISCALIBRATION"
    WATCH = "WATCH"
    CONCERN = "CONCERN"


class DisplayAvailability(StrEnum):
    """Explicit presentation availability; missing values are never filled."""

    AVAILABLE = "AVAILABLE"
    NOT_AVAILABLE = "NOT_AVAILABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    FAILED = "FAILED"


class DisclosureLayer(StrEnum):
    """Accepted progressive-disclosure layers for every dashboard section."""

    PLAIN_LANGUAGE = "PLAIN_LANGUAGE"
    REVIEWER_DETAIL = "REVIEWER_DETAIL"


_PUBLIC_RESULT_STATUSES: Final = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
    }
)
_ALL_DISCLOSURE_LAYERS: Final = tuple(DisclosureLayer)
_SAFE_DISCLAIMERS: Final = (
    "not a maximum loss",
    "not maximum loss",
    "not investment advice",
    "not actual historical holdings or performance",
    "not a regulatory capital result",
)
_PROHIBITED_CLAIM_PATTERNS: Final = tuple(
    re.compile(pattern, flags=re.IGNORECASE)
    for pattern in (
        r"\bpassed\b",
        r"\bsafe\b",
        r"\baccurate\b",
        r"\bproven\b",
        r"\bbest\s+model\b",
        r"\bconsensus\s+var\b",
        r"\brecommend(?:ation|ed|s|ing)?\b",
        r"\byou\s+should\b",
        r"\b(?:buy|sell|trade)\b",
        r"\bactual\s+(?:historical\s+)?holdings\b",
        r"\bactual\s+(?:historical\s+)?performance\b",
        r"\bregulatory\s+capital\b",
        r"\bmaximum\s+loss\b",
    )
)
PresentationWarning: TypeAlias = FindingCode | FailureCode


class PresentationContractError(ValueError):
    """Stable presentation-contract failure without unsafe runtime context."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> PresentationContractError:
    return PresentationContractError(FailureCode(code), field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("PRESENTATION_FIELD_INVALID", field) from None


def require_permitted_claim(value: object) -> str:
    """Reject prohibited retail claims while retaining explicit limitation wording."""

    checked = _identifier(value, field="claim")
    masked = checked.lower()
    for disclaimer in _SAFE_DISCLAIMERS:
        masked = masked.replace(disclaimer, "[explicit limitation]")
    if any(pattern.search(masked) is not None for pattern in _PROHIBITED_CLAIM_PATTERNS):
        raise _error("PRESENTATION_CLAIM_PROHIBITED", "claim")
    return checked


@dataclass(frozen=True, slots=True, init=False)
class SourceCellReconciliation:
    """One displayed value's exact sealed source and formatting evidence."""

    element_id: str
    source_locator: SourceCellLocator
    raw_value: object
    display_value: str
    format_policy_id: str
    consumed_fields_understood: bool

    def __init__(
        self,
        *,
        element_id: object,
        source_locator: object,
        raw_value: object,
        display_value: object,
        format_policy_id: object,
        consumed_fields_understood: object,
    ) -> None:
        if (
            type(source_locator) is not SourceCellLocator
            or type(consumed_fields_understood) is not bool
        ):
            raise _error("PRESENTATION_SOURCE_INVALID", "source_locator")
        object.__setattr__(self, "element_id", _identifier(element_id, field="element_id"))
        object.__setattr__(self, "source_locator", source_locator)
        object.__setattr__(self, "raw_value", raw_value)
        object.__setattr__(
            self,
            "display_value",
            _identifier(display_value, field="display_value"),
        )
        object.__setattr__(
            self,
            "format_policy_id",
            _identifier(format_policy_id, field="format_policy_id"),
        )
        object.__setattr__(
            self,
            "consumed_fields_understood",
            consumed_fields_understood,
        )

    def reconcile(self, package: object, expected_attempt_id: object) -> object:
        try:
            observed = read_source_cell(
                package,
                self.source_locator,
                expected_attempt_id=expected_attempt_id,
                consumed_fields_understood=self.consumed_fields_understood,
            )
        except ValueError:
            raise _error("PRESENTATION_RECONCILIATION_FAILED", "source") from None
        if type(observed) is not type(self.raw_value) or observed != self.raw_value:
            raise _error("PRESENTATION_RECONCILIATION_FAILED", "raw_value")
        return observed


@dataclass(frozen=True, slots=True, init=False)
class PresentationMetric:
    """One immutable stored-value presentation row with full visible context."""

    metric_id: str
    label: str
    availability: DisplayAvailability
    raw_value: object | None
    display_value: str | None
    unit: str
    provider_id: str
    provider_vintage_id: str
    evidence_mode: HistoricalMode
    portfolio_mode: PortfolioMode
    model_method_version: str | None
    horizon_sessions: int | None
    source: SourceCellReconciliation | None
    warnings: tuple[FindingCode, ...]
    fallback_code: FailureCode | None
    limitation: str

    def __init__(
        self,
        *,
        metric_id: object,
        label: object,
        availability: object,
        raw_value: object,
        display_value: object,
        unit: object,
        provider_id: object,
        provider_vintage_id: object,
        evidence_mode: object,
        portfolio_mode: object,
        model_method_version: object,
        horizon_sessions: object,
        source: object,
        warnings: object,
        fallback_code: object,
        limitation: object,
    ) -> None:
        checked_metric_id = _identifier(metric_id, field="metric_id")
        checked_provider = _identifier(provider_id, field="provider_id")
        if type(availability) is not DisplayAvailability:
            raise _error("PRESENTATION_AVAILABILITY_INVALID", "availability")
        if (
            checked_metric_id == "sector_concentration"
            and checked_provider == "TIINGO_EOD_V1"
            and availability is not DisplayAvailability.NOT_AVAILABLE
        ):
            raise _error("SECTOR_TAXONOMY_UNAVAILABLE", "availability")
        if (
            checked_metric_id == "scenario_var_contribution"
            and availability is not DisplayAvailability.NOT_APPLICABLE
        ):
            raise _error("SCENARIO_VAR_CONTRIBUTION_UNAVAILABLE", "availability")

        if availability is DisplayAvailability.AVAILABLE:
            if (
                type(source) is not SourceCellReconciliation
                or raw_value is None
                or type(display_value) is not str
                or display_value != source.display_value
                or type(raw_value) is not type(source.raw_value)
                or raw_value != source.raw_value
            ):
                raise _error("PRESENTATION_SOURCE_REQUIRED", "source")
        elif source is not None or raw_value is not None or display_value is not None:
            raise _error("PRESENTATION_UNAVAILABLE_VALUE_PRESENT", "value")

        if type(evidence_mode) is not HistoricalMode:
            raise _error("PRESENTATION_FIELD_INVALID", "evidence_mode")
        if type(portfolio_mode) is not PortfolioMode:
            raise _error("PRESENTATION_FIELD_INVALID", "portfolio_mode")

        if isinstance(warnings, (str, bytes, bytearray)) or not isinstance(warnings, Iterable):
            raise _error("PRESENTATION_WARNING_INVALID", "warnings")
        checked_warnings = tuple(warnings)
        if any(type(warning) is not FindingCode for warning in checked_warnings) or len(
            set(checked_warnings)
        ) != len(checked_warnings):
            raise _error("PRESENTATION_WARNING_INVALID", "warnings")
        if fallback_code is not None and type(fallback_code) is not FailureCode:
            raise _error("PRESENTATION_FALLBACK_INVALID", "fallback_code")
        if model_method_version is not None and type(model_method_version) is not str:
            raise _error("PRESENTATION_FIELD_INVALID", "model_method_version")
        if horizon_sessions is not None and (
            type(horizon_sessions) is not int or horizon_sessions not in {1, 10}
        ):
            raise _error("PRESENTATION_FIELD_INVALID", "horizon_sessions")

        object.__setattr__(self, "metric_id", checked_metric_id)
        object.__setattr__(self, "label", require_permitted_claim(label))
        object.__setattr__(self, "availability", availability)
        object.__setattr__(self, "raw_value", raw_value)
        object.__setattr__(self, "display_value", display_value)
        object.__setattr__(self, "unit", _identifier(unit, field="unit"))
        object.__setattr__(self, "provider_id", checked_provider)
        object.__setattr__(
            self,
            "provider_vintage_id",
            _identifier(provider_vintage_id, field="provider_vintage_id"),
        )
        object.__setattr__(self, "evidence_mode", evidence_mode)
        object.__setattr__(self, "portfolio_mode", portfolio_mode)
        object.__setattr__(
            self,
            "model_method_version",
            None
            if model_method_version is None
            else _identifier(model_method_version, field="model_method_version"),
        )
        object.__setattr__(self, "horizon_sessions", horizon_sessions)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "warnings", checked_warnings)
        object.__setattr__(self, "fallback_code", fallback_code)
        object.__setattr__(self, "limitation", require_permitted_claim(limitation))

    @classmethod
    def unavailable_sector_concentration(cls, provider_id: object) -> Self:
        return cls(
            metric_id="sector_concentration",
            label="Sector concentration",
            availability=DisplayAvailability.NOT_AVAILABLE,
            raw_value=None,
            display_value=None,
            unit="NOT_APPLICABLE",
            provider_id=provider_id,
            provider_vintage_id="NOT_APPLICABLE",
            evidence_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
            portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
            model_method_version=None,
            horizon_sessions=None,
            source=None,
            warnings=(FindingCode("GOVERNED_TAXONOMY_UNAVAILABLE"),),
            fallback_code=None,
            limitation="A governed point-in-time sector taxonomy is not available.",
        )

    @classmethod
    def unavailable_scenario_var_contribution(cls) -> Self:
        return cls(
            metric_id="scenario_var_contribution",
            label="Scenario VaR contribution",
            availability=DisplayAvailability.NOT_APPLICABLE,
            raw_value=None,
            display_value=None,
            unit="NOT_APPLICABLE",
            provider_id="TIINGO_EOD_V1",
            provider_vintage_id="NOT_APPLICABLE",
            evidence_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
            portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
            model_method_version=None,
            horizon_sessions=None,
            source=None,
            warnings=(FindingCode("SCENARIO_VAR_CONTRIBUTION_UNAVAILABLE"),),
            fallback_code=None,
            limitation="Scenario ES contribution must not be labeled as VaR contribution.",
        )


@dataclass(frozen=True, slots=True, init=False)
class PresentationSectionBlock:
    """One section with both required progressive-disclosure layers."""

    section: PresentationSection
    metrics: tuple[PresentationMetric, ...]
    disclosure_layers: tuple[DisclosureLayer, ...]

    def __init__(self, section: object, metrics: object) -> None:
        if type(section) is not PresentationSection:
            raise _error("PRESENTATION_SECTION_INVALID", "section")
        if isinstance(metrics, (str, bytes, bytearray)) or not isinstance(metrics, Iterable):
            raise _error("PRESENTATION_SECTION_INVALID", "metrics")
        checked_metrics = tuple(metrics)
        if any(type(metric) is not PresentationMetric for metric in checked_metrics) or len(
            {metric.metric_id for metric in checked_metrics}
        ) != len(checked_metrics):
            raise _error("PRESENTATION_SECTION_INVALID", "metrics")
        object.__setattr__(self, "section", section)
        object.__setattr__(self, "metrics", checked_metrics)
        object.__setattr__(self, "disclosure_layers", _ALL_DISCLOSURE_LAYERS)


@dataclass(frozen=True, slots=True, init=False)
class DashboardReadModel:
    """A read-only projection from one exact compatible sealed financial attempt."""

    source_calculation_id: str
    source_attempt_id: str
    status: AttemptStatus
    sections: tuple[PresentationSectionBlock, ...]
    persistent_warnings: tuple[PresentationWarning, ...]
    success_headline_allowed: bool

    def __init__(
        self,
        *,
        source_calculation_id: object,
        source_attempt_id: object,
        status: object,
        sections: object,
        persistent_warnings: object,
    ) -> None:
        if type(status) is not AttemptStatus or status not in _PUBLIC_RESULT_STATUSES:
            raise _error("PRESENTATION_ATTEMPT_UNAVAILABLE", "status")
        if isinstance(sections, (str, bytes, bytearray)) or not isinstance(sections, Iterable):
            raise _error("PRESENTATION_SECTION_ORDER_INVALID", "sections")
        checked_sections = tuple(sections)
        if any(
            type(section) is not PresentationSectionBlock for section in checked_sections
        ) or tuple(section.section for section in checked_sections) != tuple(PresentationSection):
            raise _error("PRESENTATION_SECTION_ORDER_INVALID", "sections")
        element_ids = tuple(
            metric.source.element_id
            for section in checked_sections
            for metric in section.metrics
            if metric.source is not None
        )
        if len(set(element_ids)) != len(element_ids):
            raise _error("PRESENTATION_SOURCE_DUPLICATE", "element_id")
        if isinstance(persistent_warnings, (str, bytes, bytearray)) or not isinstance(
            persistent_warnings, Iterable
        ):
            raise _error("PRESENTATION_WARNING_INVALID", "persistent_warnings")
        checked_warnings = tuple(persistent_warnings)
        if any(
            type(warning) not in {FindingCode, FailureCode} for warning in checked_warnings
        ) or len(set(checked_warnings)) != len(checked_warnings):
            raise _error("PRESENTATION_WARNING_INVALID", "persistent_warnings")
        if status is AttemptStatus.PARTIAL and not checked_warnings:
            raise _error("PRESENTATION_PARTIAL_WARNING_REQUIRED", "persistent_warnings")
        object.__setattr__(
            self,
            "source_calculation_id",
            _identifier(source_calculation_id, field="source_calculation_id"),
        )
        object.__setattr__(
            self,
            "source_attempt_id",
            _identifier(source_attempt_id, field="source_attempt_id"),
        )
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "sections", checked_sections)
        object.__setattr__(self, "persistent_warnings", checked_warnings)
        object.__setattr__(
            self,
            "success_headline_allowed",
            status in {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS},
        )

    @classmethod
    def from_sealed_attempt(cls, package: object, sections: object) -> Self:
        try:
            checked_package = validate_sealed_package(package)
        except ValueError:
            raise _error("PRESENTATION_ATTEMPT_UNAVAILABLE", "package") from None
        if isinstance(sections, (str, bytes, bytearray)) or not isinstance(sections, Iterable):
            raise _error("PRESENTATION_SECTION_ORDER_INVALID", "sections")
        checked_sections = tuple(sections)
        if any(
            type(section) is not PresentationSectionBlock for section in checked_sections
        ) or tuple(section.section for section in checked_sections) != tuple(PresentationSection):
            raise _error("PRESENTATION_SECTION_ORDER_INVALID", "sections")
        metric_warnings: list[PresentationWarning] = []
        for section in checked_sections:
            for metric in section.metrics:
                if metric.availability is DisplayAvailability.AVAILABLE:
                    if metric.source is None:  # pragma: no cover - constructor invariant
                        raise _error("PRESENTATION_SOURCE_REQUIRED", "source")
                    metric.source.reconcile(checked_package, checked_package.attempt_id)
                metric_warnings.extend(metric.warnings)
        result_failure = checked_package.result_envelope.failure_code
        if result_failure is not None:
            metric_warnings.insert(0, result_failure)
        unique_warnings = tuple(dict.fromkeys(metric_warnings))
        return cls(
            source_calculation_id=checked_package.calculation_id,
            source_attempt_id=checked_package.attempt_id,
            status=checked_package.attempt_status,
            sections=checked_sections,
            persistent_warnings=unique_warnings,
        )


@dataclass(frozen=True, slots=True, init=False)
class AccessibilityState:
    """Static accessibility evidence required by a future interactive component."""

    accessible_label: str
    chart_table_id: str | None
    chart_text_alternative: str | None
    error_summary: str | None
    focus_target_id: str | None
    keyboard_reachable: bool
    color_independent: bool
    reduced_motion_supported: bool

    def __init__(
        self,
        *,
        accessible_label: object,
        chart_table_id: object,
        chart_text_alternative: object,
        error_summary: object,
        focus_target_id: object,
        keyboard_reachable: object,
        color_independent: object,
        reduced_motion_supported: object,
    ) -> None:
        optional_text = (chart_table_id, chart_text_alternative, error_summary, focus_target_id)
        if (
            any(value is not None and type(value) is not str for value in optional_text)
            or type(keyboard_reachable) is not bool
            or type(color_independent) is not bool
            or type(reduced_motion_supported) is not bool
            or not keyboard_reachable
            or not color_independent
            or not reduced_motion_supported
            or (chart_table_id is None) != (chart_text_alternative is None)
            or (error_summary is None) != (focus_target_id is None)
        ):
            raise _error("PRESENTATION_ACCESSIBILITY_INVALID", "accessibility")
        object.__setattr__(
            self,
            "accessible_label",
            _identifier(accessible_label, field="accessible_label"),
        )
        object.__setattr__(
            self,
            "chart_table_id",
            None if chart_table_id is None else _identifier(chart_table_id, field="chart_table_id"),
        )
        object.__setattr__(
            self,
            "chart_text_alternative",
            None
            if chart_text_alternative is None
            else _identifier(chart_text_alternative, field="chart_text_alternative"),
        )
        object.__setattr__(
            self,
            "error_summary",
            None if error_summary is None else _identifier(error_summary, field="error_summary"),
        )
        object.__setattr__(
            self,
            "focus_target_id",
            None
            if focus_target_id is None
            else _identifier(focus_target_id, field="focus_target_id"),
        )
        object.__setattr__(self, "keyboard_reachable", keyboard_reachable)
        object.__setattr__(self, "color_independent", color_independent)
        object.__setattr__(self, "reduced_motion_supported", reduced_motion_supported)
