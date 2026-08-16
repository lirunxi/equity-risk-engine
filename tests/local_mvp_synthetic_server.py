"""Loopback-only synthetic-provider server used by the complete browser journey."""

from pathlib import Path

import uvicorn

from equity_risk_engine.api.runtime import LOOPBACK_BIND_HOST
from equity_risk_engine.local_mvp import create_local_mvp_app
from tests.integration.local_mvp_support import synthetic_custody, synthetic_resolver

_PORT = 8766


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    custody = synthetic_custody()
    resolver, _wire = synthetic_resolver(custody)
    app = create_local_mvp_app(
        root / "web" / "dist",
        custody=custody,
        provider_resolver=resolver,
    )
    uvicorn.run(app, host=LOOPBACK_BIND_HOST, port=_PORT, log_level="warning")


if __name__ == "__main__":
    main()
