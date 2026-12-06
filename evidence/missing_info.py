"""Missing and invalid information analysis for TrustChain AI."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional

VALID_SEVERITIES = {"Critical", "High", "Medium", "Low"}
VALID_SYSTEM_STATUSES = {"Operational", "Degraded", "Outage", "Intermittent"}

MONITORED_FIELDS = (
    "reported_severity",
    "affected_users",
    "system_status",
    "transaction_failure_rate",
)


@dataclass
class MissingFieldInfo:
    """Represents a missing or invalid telemetry/ticket field."""

    missing_field: str
    importance: str  # "High", "Medium", "Low" (matches schema.sql CHECK constraint)
    reason: str
    status: str  # "missing" or "invalid"


def _is_present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, float) and math.isnan(value):
        return False
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return False
    return True


def _validate_field(field: str, value: Any) -> Optional[str]:
    """Return None if valid, 'missing' if absent, or 'invalid' if malformed."""
    if not _is_present(value):
        return "missing"

    if isinstance(value, bool):
        return "invalid"

    text = str(value).strip()
    if field == "reported_severity":
        return None if text.lower() in {s.lower() for s in VALID_SEVERITIES} else "invalid"

    if field == "system_status":
        return None if text.lower() in {s.lower() for s in VALID_SYSTEM_STATUSES} else "invalid"

    if field == "affected_users":
        try:
            num = float(value) if isinstance(value, (int, float)) else float(text)
            if math.isfinite(num) and num.is_integer() and num >= 0:
                return None
        except (TypeError, ValueError):
            pass
        return "invalid"

    if field == "transaction_failure_rate":
        try:
            num = float(value) if isinstance(value, (int, float)) else float(text)
            if math.isfinite(num) and 0.0 <= num <= 100.0:
                return None
        except (TypeError, ValueError):
            pass
        return "invalid"

    return None


def analyze_missing_information(ticket: Mapping[str, Any]) -> List[MissingFieldInfo]:
    """Detect missing or invalid fields and explain why each field matters."""
    category = str(ticket.get("category") or "").strip()
    findings: List[MissingFieldInfo] = []

    for field in MONITORED_FIELDS:
        issue = _validate_field(field, ticket.get(field))
        if issue is None:
            continue

        if field == "system_status":
            importance = "High"
            reason = (
                "Monitoring system status is required to verify whether the ticket "
                "reflects an active service outage or degradation."
            )
        elif field == "transaction_failure_rate":
            importance = (
                "High"
                if category in {"Payment Failure", "Server Outage", "Network Connectivity"}
                else "Medium"
            )
            reason = (
                "Transaction failure rate quantifies live operational impact and "
                "validates reported transaction or service failures."
            )
        elif field == "affected_users":
            importance = (
                "High"
                if category in {"Server Outage", "Payment Failure", "Login Problem"}
                else "Medium"
            )
            reason = (
                "Affected user count is needed to measure blast radius and separate "
                "isolated incidents from widespread outages."
            )
        else:  # reported_severity
            importance = "Low" if category == "Minor Complaint" else "Medium"
            reason = (
                "Customer-reported severity provides initial triage urgency context."
            )

        if issue == "invalid":
            reason = f"Provided value for '{field}' is invalid. {reason}"

        findings.append(
            MissingFieldInfo(
                missing_field=field,
                importance=importance,
                reason=reason,
                status=issue,
            )
        )

    return findings
