"""Immutable provider policy, attribution, endpoint, and quota metadata."""

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from equity_risk_engine.domain.vocabulary import FailureCode

CONNECTION_POLICY_VERSION: Final = "PROVIDER_HTTPS_CONNECTION_V1"
RETRY_POLICY_VERSION: Final = "PROVIDER_RETRY_POLICY_V1"
RESOLUTION_POLICY_VERSION: Final = "OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1"

CONNECT_TIMEOUT_SECONDS: Final = 5.0
READ_TIMEOUT_SECONDS: Final = 20.0
RESPONSE_READ_DEADLINE_SECONDS: Final = 30.0
MAX_PHYSICAL_CALLS: Final = 3
RETRY_DELAYS_SECONDS: Final = (1.0, 3.0)
MAX_RETRY_AFTER_SECONDS: Final = 30

MAX_PORTFOLIO_SYMBOLS: Final = 100
MAX_OPENFIGI_JOBS_PER_CALL: Final = 5
MAX_OPENFIGI_BODY_BYTES: Final = 2 * 1024 * 1024
MAX_OPENFIGI_ROWS: Final = 100
MAX_TIINGO_CATALOG_COMPRESSED_BYTES: Final = 16 * 1024 * 1024
MAX_TIINGO_CATALOG_UNCOMPRESSED_BYTES: Final = 32 * 1024 * 1024
MAX_TIINGO_CATALOG_ROWS: Final = 150_000
MAX_TIINGO_METADATA_BYTES: Final = 256 * 1024
MAX_TIINGO_EOD_BYTES: Final = 16 * 1024 * 1024
MAX_TIINGO_EOD_ROWS: Final = 20_000


class ProviderEndpoint(StrEnum):
    """Closed static endpoint inventory; callers cannot supply a host."""

    OPENFIGI_MAPPING = "OPENFIGI_V3_MAPPING"
    TIINGO_CATALOG = "TIINGO_EOD_V1_CATALOG"
    TIINGO_METADATA = "TIINGO_EOD_V1_METADATA"
    TIINGO_PRICES = "TIINGO_EOD_V1_PRICES"


@dataclass(frozen=True, slots=True)
class EndpointDefinition:
    endpoint_id: ProviderEndpoint
    method: str
    url_template: str
    maximum_body_bytes: int


ENDPOINTS: Final = MappingProxyType(
    {
        ProviderEndpoint.OPENFIGI_MAPPING: EndpointDefinition(
            ProviderEndpoint.OPENFIGI_MAPPING,
            "POST",
            "https://api.openfigi.com/v3/mapping",
            MAX_OPENFIGI_BODY_BYTES,
        ),
        ProviderEndpoint.TIINGO_CATALOG: EndpointDefinition(
            ProviderEndpoint.TIINGO_CATALOG,
            "GET",
            "https://apimedia.tiingo.com/docs/tiingo/daily/supported_tickers.zip",
            MAX_TIINGO_CATALOG_COMPRESSED_BYTES,
        ),
        ProviderEndpoint.TIINGO_METADATA: EndpointDefinition(
            ProviderEndpoint.TIINGO_METADATA,
            "GET",
            "https://api.tiingo.com/tiingo/daily/{ticker}",
            MAX_TIINGO_METADATA_BYTES,
        ),
        ProviderEndpoint.TIINGO_PRICES: EndpointDefinition(
            ProviderEndpoint.TIINGO_PRICES,
            "GET",
            "https://api.tiingo.com/tiingo/daily/{ticker}/prices",
            MAX_TIINGO_EOD_BYTES,
        ),
    }
)


@dataclass(frozen=True, slots=True)
class ProviderAttribution:
    provider: str
    display_text: str
    homepage_url: str
    attribution_version: str
    licensing_policy_version: str


TIINGO_ATTRIBUTION: Final = ProviderAttribution(
    provider="TIINGO_EOD_V1",
    display_text="Data sourced by Tiingo",
    homepage_url="https://www.tiingo.com",
    attribution_version="TIINGO_ATTRIBUTION_V1",
    licensing_policy_version="TIINGO_PERSONAL_INTERNAL_USE_V1",
)

OPENFIGI_ATTRIBUTION: Final = ProviderAttribution(
    provider="OPENFIGI_V3",
    display_text="Instrument identifiers and metadata from OpenFIGI",
    homepage_url="https://www.openfigi.com",
    attribution_version="OPENFIGI_ATTRIBUTION_V1",
    licensing_policy_version="OPENFIGI_PUBLIC_IDENTIFIER_TERMS_V1",
)


@dataclass(frozen=True, slots=True)
class ProviderQuotaAllowance:
    symbol_count: int
    openfigi_calls: int
    tiingo_calls: int


_QUOTA_FAILURE = FailureCode("PROVIDER_QUOTA_INSUFFICIENT")
_QUOTA_REMEDIATION = FailureCode("WAIT_OR_UPGRADE_PROVIDER_PLAN")


def required_provider_calls(symbol_count: int) -> ProviderQuotaAllowance:
    """Return complete-workflow calls: mapping batches, catalog, metadata, and EOD."""

    if type(symbol_count) is not int or not 1 <= symbol_count <= MAX_PORTFOLIO_SYMBOLS:
        raise ValueError("symbol_count must be an integer from 1 through 100")
    openfigi_calls = (symbol_count + MAX_OPENFIGI_JOBS_PER_CALL - 1) // MAX_OPENFIGI_JOBS_PER_CALL
    return ProviderQuotaAllowance(
        symbol_count=symbol_count,
        openfigi_calls=openfigi_calls,
        tiingo_calls=1 + (2 * symbol_count),
    )


def quota_failure_codes() -> tuple[FailureCode, FailureCode]:
    """Return the accepted quota failure/remediation pair without constructing an error."""

    return _QUOTA_FAILURE, _QUOTA_REMEDIATION
