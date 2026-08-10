"""Governed OpenFIGI identity and Tiingo EOD provider implementation."""

from .metadata import (
    OPENFIGI_ATTRIBUTION,
    TIINGO_ATTRIBUTION,
    ProviderAttribution,
    ProviderEndpoint,
    ProviderQuotaAllowance,
    required_provider_calls,
)
from .parsing import (
    OpenFigiMappingRow,
    TiingoCatalogRow,
    TiingoEodRow,
    TiingoMetadataRow,
    parse_openfigi_mapping,
    parse_openfigi_mappings,
    parse_tiingo_catalog,
    parse_tiingo_catalog_rows,
    parse_tiingo_eod_rows,
    validate_tiingo_eod,
    validate_tiingo_metadata,
)
from .resolver import (
    OpenFigiTiingoResolver,
    ResolutionDecisionFailure,
    ResolutionSourceFailure,
    openfigi_symbol,
    tiingo_symbol,
)
from .transport import (
    ProviderTransportError,
    ProviderWireClient,
    WireCallResult,
)


def preflight_provider_quota(
    symbol_count: int,
    *,
    openfigi_remaining: int | None,
    tiingo_remaining: int | None,
) -> ProviderQuotaAllowance:
    """Fail before calls unless declared allowances cover the complete provider workflow."""

    from equity_risk_engine.acquisition.contracts import ProviderRequestFailure
    from equity_risk_engine.domain.vocabulary import FailureCode

    try:
        required = required_provider_calls(symbol_count)
    except ValueError:
        raise ProviderRequestFailure(
            code=FailureCode("PROVIDER_REQUEST_INVALID"),
            remediation_code=FailureCode("CONTACT_APPLICATION_SUPPORT"),
            attempts=(),
        ) from None
    if (
        type(openfigi_remaining) is not int
        or openfigi_remaining < required.openfigi_calls
        or type(tiingo_remaining) is not int
        or tiingo_remaining < required.tiingo_calls
    ):
        raise ProviderRequestFailure(
            code=FailureCode("PROVIDER_QUOTA_INSUFFICIENT"),
            remediation_code=FailureCode("WAIT_OR_UPGRADE_PROVIDER_PLAN"),
            attempts=(),
        )
    return required


__all__ = [
    "OPENFIGI_ATTRIBUTION",
    "TIINGO_ATTRIBUTION",
    "OpenFigiMappingRow",
    "OpenFigiTiingoResolver",
    "ProviderAttribution",
    "ProviderEndpoint",
    "ProviderQuotaAllowance",
    "ProviderTransportError",
    "ProviderWireClient",
    "ResolutionSourceFailure",
    "ResolutionDecisionFailure",
    "TiingoCatalogRow",
    "TiingoEodRow",
    "TiingoMetadataRow",
    "WireCallResult",
    "openfigi_symbol",
    "parse_openfigi_mapping",
    "parse_openfigi_mappings",
    "parse_tiingo_catalog",
    "parse_tiingo_catalog_rows",
    "parse_tiingo_eod_rows",
    "preflight_provider_quota",
    "required_provider_calls",
    "tiingo_symbol",
    "validate_tiingo_eod",
    "validate_tiingo_metadata",
]
