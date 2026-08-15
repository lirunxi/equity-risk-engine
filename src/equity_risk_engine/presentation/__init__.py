"""Sealed-result presentation contracts for the Equity Risk Engine."""

from equity_risk_engine.presentation.joined_dashboard import (
    PersistenceJoinedBacktestReader,
    SealedJoinedDashboardProjector,
    project_joined_dashboard,
)

__all__ = [
    "PersistenceJoinedBacktestReader",
    "SealedJoinedDashboardProjector",
    "project_joined_dashboard",
]
