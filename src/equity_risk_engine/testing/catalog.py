"""Closed, content-addressed, shareable Milestone 1 fixture catalog."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Final, Self, cast

from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode

SYNTHETIC_CATALOG_SCHEMA_VERSION: Final = "m1-010-synthetic-catalog.v1"


class FixtureCategory(StrEnum):
    """The 16 accepted Milestone 1 synthetic evidence categories."""

    RETAIL_AMOUNT_AND_WEIGHTS = "RETAIL_AMOUNT_AND_WEIGHTS"
    INVALID_RETAIL_INTENT = "INVALID_RETAIL_INTENT"
    RESOLUTION_EXACT_MATCH = "RESOLUTION_EXACT_MATCH"
    RESOLUTION_AMBIGUITY = "RESOLUTION_AMBIGUITY"
    PROVIDER_RESPONSE_PERMUTATIONS = "PROVIDER_RESPONSE_PERMUTATIONS"
    SESSION_CUTOFF = "SESSION_CUTOFF"
    HISTORICAL_PROVENANCE = "HISTORICAL_PROVENANCE"
    FORECAST_TIMING = "FORECAST_TIMING"
    ATTEMPT_LINEAGE = "ATTEMPT_LINEAGE"
    PARTIAL_MODEL_STATE = "PARTIAL_MODEL_STATE"
    SEALED_SOURCE_CELL = "SEALED_SOURCE_CELL"
    WORKFLOW_STATE_MACHINE = "WORKFLOW_STATE_MACHINE"
    PRESENTATION_STATE = "PRESENTATION_STATE"
    ACCESSIBILITY_STATE = "ACCESSIBILITY_STATE"
    SECRET_LICENSED_DATA_EXCLUSION = "SECRET_LICENSED_DATA_EXCLUSION"
    NETWORK_BOUNDARY = "NETWORK_BOUNDARY"


_CASE_FIELDS: Final = frozenset(
    {
        "fixture_id",
        "category",
        "source_paths",
        "expected_codes",
        "evidence_statement",
        "network_allowed",
        "synthetic_shareable",
    }
)
_UNSAFE_EVIDENCE_PATTERNS: Final = tuple(
    re.compile(pattern, flags=re.IGNORECASE)
    for pattern in (
        r"authorization\s*:\s*bearer\s+\S+",
        r"[\"']authorization[\"']\s*:\s*[\"']\s*bearer\s+[^\"']+[\"']",
        r"api[_-]?(?:token|key)\s*[:=]\s*[\"']?[^\s\"']+",
        r"[\"'](?:api[_-]?(?:token|key)|token|secret|password)[\"']\s*:\s*[\"'][^\"']+[\"']",
        r"-----begin\s+(?:rsa\s+|ec\s+|openssh\s+)?private\s+key-----",
        r"(?:^|[\s\"'])/users/[^\s\"']+",
        r"(?:^|[\s\"'])/home/[^\s\"']+",
        r"[a-z]:\\users\\[^\s\"']+",
        r"raw_licensed_provider_payload",
    )
)


class SyntheticCatalogError(ValueError):
    """Stable catalog, shareability, or fake-evidence failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> SyntheticCatalogError:
    return SyntheticCatalogError(FailureCode(code), field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("SYNTHETIC_FIXTURE_INVALID", field) from None


def _fixture_path(value: object) -> str:
    if type(value) is not str or "\\" in value or "\x00" in value:
        raise _error("SYNTHETIC_FIXTURE_PATH_INVALID", "source_path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
        or len(path.parts) < 3
        or path.parts[:2] != ("tests", "fixtures")
        or path.suffix != ".json"
    ):
        raise _error("SYNTHETIC_FIXTURE_PATH_INVALID", "source_path")
    return value


@dataclass(frozen=True, slots=True, init=False)
class SyntheticFixtureCase:
    """One safe, inspectable category entry in the closed catalog."""

    fixture_id: str
    category: FixtureCategory
    source_paths: tuple[str, ...]
    expected_codes: tuple[FailureCode, ...]
    evidence_statement: str
    network_allowed: bool
    synthetic_shareable: bool

    def __init__(
        self,
        *,
        fixture_id: object,
        category: object,
        source_paths: object,
        expected_codes: object,
        evidence_statement: object,
        network_allowed: object,
        synthetic_shareable: object,
    ) -> None:
        if type(category) is not FixtureCategory:
            raise _error("SYNTHETIC_FIXTURE_INVALID", "category")
        if isinstance(source_paths, (str, bytes, bytearray)) or not isinstance(
            source_paths, Iterable
        ):
            raise _error("SYNTHETIC_FIXTURE_PATH_INVALID", "source_paths")
        checked_paths = tuple(_fixture_path(path) for path in source_paths)
        if not checked_paths or len(set(checked_paths)) != len(checked_paths):
            raise _error("SYNTHETIC_FIXTURE_PATH_INVALID", "source_paths")
        if isinstance(expected_codes, (str, bytes, bytearray)) or not isinstance(
            expected_codes, Iterable
        ):
            raise _error("SYNTHETIC_FIXTURE_INVALID", "expected_codes")
        try:
            checked_codes = tuple(FailureCode(code) for code in expected_codes)
        except (TypeError, ValueError):
            raise _error("SYNTHETIC_FIXTURE_INVALID", "expected_codes") from None
        if len(set(checked_codes)) != len(checked_codes):
            raise _error("SYNTHETIC_FIXTURE_INVALID", "expected_codes")
        if type(network_allowed) is not bool or type(synthetic_shareable) is not bool:
            raise _error("SYNTHETIC_FIXTURE_INVALID", "controls")
        object.__setattr__(self, "fixture_id", _identifier(fixture_id, field="fixture_id"))
        object.__setattr__(self, "category", category)
        object.__setattr__(self, "source_paths", checked_paths)
        object.__setattr__(self, "expected_codes", checked_codes)
        object.__setattr__(
            self,
            "evidence_statement",
            _identifier(evidence_statement, field="evidence_statement"),
        )
        object.__setattr__(self, "network_allowed", network_allowed)
        object.__setattr__(self, "synthetic_shareable", synthetic_shareable)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "category": self.category.value,
            "evidence_statement": self.evidence_statement,
            "expected_codes": [str(code) for code in self.expected_codes],
            "fixture_id": self.fixture_id,
            "network_allowed": self.network_allowed,
            "source_paths": list(self.source_paths),
            "synthetic_shareable": self.synthetic_shareable,
        }


@dataclass(frozen=True, slots=True, init=False)
class SyntheticFixtureCatalog:
    """Complete canonical Milestone 1 fixture catalog."""

    cases: tuple[SyntheticFixtureCase, ...]
    catalog_id: str

    def __init__(self, cases: object) -> None:
        if isinstance(cases, (str, bytes, bytearray)) or not isinstance(cases, Iterable):
            raise _error("SYNTHETIC_CATALOG_INVALID", "cases")
        checked_cases = tuple(cases)
        if any(type(case) is not SyntheticFixtureCase for case in checked_cases):
            raise _error("SYNTHETIC_CATALOG_INVALID", "cases")
        by_category = {case.category: case for case in checked_cases}
        if (
            len(by_category) != len(checked_cases)
            or set(by_category) != set(FixtureCategory)
            or len({case.fixture_id for case in checked_cases}) != len(checked_cases)
        ):
            raise _error("SYNTHETIC_CATALOG_INCOMPLETE", "cases")
        ordered = tuple(by_category[category] for category in FixtureCategory)
        if any(case.network_allowed or not case.synthetic_shareable for case in ordered):
            raise _error("SYNTHETIC_CATALOG_UNSAFE", "controls")
        object.__setattr__(self, "cases", ordered)
        object.__setattr__(self, "catalog_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cases": [case.canonical_payload() for case in self.cases],
            "schema_version": SYNTHETIC_CATALOG_SCHEMA_VERSION,
        }

    @classmethod
    def from_mapping(cls, value: object) -> Self:
        if not isinstance(value, Mapping):
            raise _error("SYNTHETIC_CATALOG_INVALID", "catalog")
        raw = cast(Mapping[object, object], value)
        if raw.get("schema_version") != SYNTHETIC_CATALOG_SCHEMA_VERSION:
            raise _error("SYNTHETIC_CATALOG_INVALID", "schema_version")
        raw_cases = raw.get("cases")
        if isinstance(raw_cases, (str, bytes, bytearray)) or not isinstance(raw_cases, Iterable):
            raise _error("SYNTHETIC_CATALOG_INVALID", "cases")
        cases: list[SyntheticFixtureCase] = []
        for raw_case in raw_cases:
            if not isinstance(raw_case, Mapping) or set(raw_case) != _CASE_FIELDS:
                raise _error("SYNTHETIC_CATALOG_INVALID", "case")
            case = cast(Mapping[str, object], raw_case)
            raw_category = case["category"]
            if type(raw_category) is not str:
                raise _error("SYNTHETIC_FIXTURE_INVALID", "category")
            try:
                category = FixtureCategory(raw_category)
            except ValueError:
                raise _error("SYNTHETIC_FIXTURE_INVALID", "category") from None
            cases.append(
                SyntheticFixtureCase(
                    fixture_id=case["fixture_id"],
                    category=category,
                    source_paths=case["source_paths"],
                    expected_codes=case["expected_codes"],
                    evidence_statement=case["evidence_statement"],
                    network_allowed=case["network_allowed"],
                    synthetic_shareable=case["synthetic_shareable"],
                )
            )
        return cls(cases)


def require_shareable_evidence(evidence: object) -> str:
    """Validate bounded UTF-8 fixture content and return its canonical digest."""

    if not isinstance(evidence, Mapping) or not evidence:
        raise _error("SYNTHETIC_EVIDENCE_UNSAFE", "evidence")
    digests: dict[str, str] = {}
    for raw_path, raw_content in cast(Mapping[object, object], evidence).items():
        path = _fixture_path(raw_path)
        if type(raw_content) is not bytes or len(raw_content) > 2_000_000:
            raise _error("SYNTHETIC_EVIDENCE_UNSAFE", "content")
        try:
            text = raw_content.decode("utf-8")
        except UnicodeDecodeError:
            raise _error("SYNTHETIC_EVIDENCE_UNSAFE", "encoding") from None
        if any(pattern.search(text) is not None for pattern in _UNSAFE_EVIDENCE_PATTERNS):
            raise _error("SYNTHETIC_EVIDENCE_UNSAFE", "content")
        digests[path] = f"sha256-{sha256(raw_content).hexdigest()}"
    return canonical_sha256_id(
        [{"content_digest": digests[path], "source_path": path} for path in sorted(digests)]
    )
