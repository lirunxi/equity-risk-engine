"""Offline-only Main-Agent governance tooling.

This package deliberately lives outside ``src/equity_risk_engine`` and is not part of
the installed product wheel.  Product runtime code must never import it.
"""

from .main_agent_model_decision import (
    D065_GATE_CODES,
    GovernanceRecordError,
    ModelGovernanceRecord,
    create_model_governance_record,
    validate_model_governance_record,
    validate_model_governance_record_bytes,
)

__all__ = [
    "D065_GATE_CODES",
    "GovernanceRecordError",
    "ModelGovernanceRecord",
    "create_model_governance_record",
    "validate_model_governance_record",
    "validate_model_governance_record_bytes",
]
