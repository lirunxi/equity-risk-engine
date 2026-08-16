"""One-command local MVP composition root and loopback server entry point."""

from __future__ import annotations

import argparse
from contextlib import suppress
from pathlib import Path
from typing import Final

import uvicorn
from fastapi import FastAPI

from equity_risk_engine.acquisition.credentials import TiingoCredentialCustody
from equity_risk_engine.acquisition.providers import OpenFigiTiingoResolver
from equity_risk_engine.api.dashboard import load_dashboard_asset_bundle
from equity_risk_engine.api.runtime import (
    LOOPBACK_BIND_HOST,
    create_loopback_app,
    create_loopback_server_config,
)
from equity_risk_engine.application.local_mvp_analysis import (
    LOCAL_MVP_DEPENDENCY_LOCK_ID,
    BatchRetailPortfolioResolver,
    build_production_provider_stack,
)
from equity_risk_engine.application.local_mvp_runtime import (
    LocalMvpWorkflowStarter,
    MutableExactAttemptStore,
)
from equity_risk_engine.application.vertical_slice import (
    ExactDashboardProjectorDispatcher,
    ExactReportRendererDispatcher,
    LocalApplicationService,
)
from equity_risk_engine.presentation.joined_dashboard import (
    PersistenceJoinedBacktestReader,
    SealedJoinedDashboardProjector,
)
from equity_risk_engine.presentation.retail_dashboard import SealedRetailDashboardProjector
from equity_risk_engine.reporting.joined_reviewer_report import (
    DeterministicJoinedReviewerReportRenderer,
)
from equity_risk_engine.reporting.retail_report import DeterministicRetailReportRenderer

DEFAULT_LOCAL_MVP_PORT: Final = 8765
LOCAL_MVP_NUMERICAL_PROFILE_ID: Final = "numpy-scipy-binary64-qualified-v1"
LOCAL_MVP_REPORT_CODE_SOURCE_ID: Final = "local-mvp-report-composition-v1"


def create_local_mvp_app(
    asset_directory: Path,
    *,
    custody: TiingoCredentialCustody | None = None,
    provider_resolver: OpenFigiTiingoResolver | None = None,
) -> FastAPI:
    """Compose the existing secure API, workflow, models, projectors, and reports."""

    checked_assets = asset_directory.resolve()
    credential_custody = custody or TiingoCredentialCustody()
    if provider_resolver is None:
        provider_resolver, portfolio_resolver = build_production_provider_stack(credential_custody)
    else:
        portfolio_resolver = BatchRetailPortfolioResolver(provider_resolver)
    attempts = MutableExactAttemptStore()
    backtest_reader = PersistenceJoinedBacktestReader(attempts)
    dashboard = ExactDashboardProjectorDispatcher(
        retail=SealedRetailDashboardProjector(),
        joined=SealedJoinedDashboardProjector(
            attempt_reader=attempts,
            backtest_reader=backtest_reader,
        ),
    )
    reports = ExactReportRendererDispatcher(
        retail=DeterministicRetailReportRenderer(
            reporting_code_source_id=LOCAL_MVP_REPORT_CODE_SOURCE_ID,
            dependency_lock_id=LOCAL_MVP_DEPENDENCY_LOCK_ID,
            numerical_execution_profile_id=LOCAL_MVP_NUMERICAL_PROFILE_ID,
        ),
        joined=DeterministicJoinedReviewerReportRenderer(
            attempt_reader=attempts,
            backtest_reader=backtest_reader,
            reporting_code_source_id=LOCAL_MVP_REPORT_CODE_SOURCE_ID,
            dependency_lock_id=LOCAL_MVP_DEPENDENCY_LOCK_ID,
            numerical_execution_profile_id=LOCAL_MVP_NUMERICAL_PROFILE_ID,
        ),
    )
    service = LocalApplicationService(
        credential_custody=credential_custody,
        resolver=portfolio_resolver,
        attempt_reader=attempts,
        workflow_starter=LocalMvpWorkflowStarter(
            resolver=provider_resolver,
            attempt_store=attempts,
        ),
        dashboard_projector=dashboard,
        report_renderer=reports,
    )
    return create_loopback_app(
        service,
        dashboard_assets=load_dashboard_asset_bundle(checked_assets),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="equity-risk-engine-local",
        description="Start the personal Equity Risk Engine MVP on loopback only.",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_LOCAL_MVP_PORT)
    parser.add_argument(
        "--assets",
        type=Path,
        default=Path.cwd() / "web" / "dist",
        help="Absolute or repository-relative built dashboard directory.",
    )
    return parser


def main() -> None:
    args = _parser().parse_args()
    asset_directory = args.assets.resolve()
    app = create_local_mvp_app(asset_directory)
    url = f"http://{LOOPBACK_BIND_HOST}:{args.port}/"
    print(f"Equity Risk Engine local MVP: {url}", flush=True)
    print(
        "Token handling: choose session-only unless you explicitly want qualified OS custody.",
        flush=True,
    )
    config = create_loopback_server_config(app, port=args.port)
    with suppress(KeyboardInterrupt):
        uvicorn.Server(config).run()


if __name__ == "__main__":
    main()


__all__ = ["DEFAULT_LOCAL_MVP_PORT", "create_local_mvp_app", "main"]
