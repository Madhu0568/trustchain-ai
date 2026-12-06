"""Audit service package for TrustChain AI."""

from audit.service import (
    DecisionNotFoundError,
    DuplicateTicketError,
    ValidationError,
    analyze_ticket,
    batch_audit,
    get_decision_detail,
    get_decision_graph,
    get_system_metrics,
    list_decisions,
    record_outcome,
)

__all__ = [
    "DecisionNotFoundError",
    "DuplicateTicketError",
    "ValidationError",
    "analyze_ticket",
    "batch_audit",
    "get_decision_detail",
    "get_decision_graph",
    "get_system_metrics",
    "list_decisions",
    "record_outcome",
]
