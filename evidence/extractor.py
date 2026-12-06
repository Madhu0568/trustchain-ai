"""Evidence extraction and source provenance helpers for TrustChain AI."""

from __future__ import annotations

import math
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

OUTAGE_PATTERNS = re.compile(
    r"(?<!not\s)(?<!slowing\s)\bdown\b"
    r"|\b(outage|unreachable|503|502|cannot\s+complete|failing|crashes|crash|stopped\s+responding|rejecting\s+all)\b",
    re.IGNORECASE,
)
MULTI_USER_PATTERNS = re.compile(
    r"\b(multiple\s+(?:customers|users|buyers|accounts|offices)|entire\s+organization|all\s+(?:customers|users|api|enterprise)|everyone|widespread|globally)\b",
    re.IGNORECASE,
)
PAYMENT_FAILURE_PATTERNS = re.compile(
    r"\b(payment|payments|checkout|transaction|transactions|billing|card\s+authorization|invoice)\b",
    re.IGNORECASE,
)
PAYMENT_ERROR_PATTERNS = re.compile(
    r"\b(declin(?:ed|ing)|fail(?:ed|ing|ure|ures)?|error|errors|timeout|timed\s*out|cannot\s+complete|did\s+not\s+go\s+through|unable\s+to\s+(?:pay|complete|process)|stuck\s+in\s+pending)\b",
    re.IGNORECASE,
)


@dataclass
class ExtractedEvidence:
    """Structured evidence item extracted from a ticket or telemetry payload."""

    evidence_text: str
    evidence_type: str
    source_name: str
    source_type: str
    reliability_score: float
    origin: str  # "customer_reported" or "system_observed"
    signals: Dict[str, Any] = field(default_factory=dict)


def _clean_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    return text


def _parse_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        num = float(value)
        if math.isfinite(num) and num.is_integer() and num >= 0:
            return int(num)
    except (TypeError, ValueError):
        return None
    return None


def _parse_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        num = float(value)
        if math.isfinite(num) and 0.0 <= num <= 100.0:
            return round(num, 4)
    except (TypeError, ValueError):
        return None
    return None


def lookup_source(
    conn: sqlite3.Connection, source_name: Optional[str]
) -> Dict[str, Any]:
    """Fetch source provenance and reliability from the sources table."""
    resolved_name = _clean_text(source_name) or "Unknown Source"
    row = conn.execute(
        """
        SELECT source_id, source_name, source_type, reliability_score
        FROM sources
        WHERE source_name = ?;
        """,
        (resolved_name,),
    ).fetchone()

    if row is None:
        conn.execute(
            """
            INSERT OR IGNORE INTO sources (source_name, source_type, reliability_score)
            VALUES (?, 'custom', 0.50);
            """,
            (resolved_name,),
        )
        row = conn.execute(
            """
            SELECT source_id, source_name, source_type, reliability_score
            FROM sources
            WHERE source_name = ?;
            """,
            (resolved_name,),
        ).fetchone()

    return {
        "source_id": int(row["source_id"]),
        "source_name": str(row["source_name"]),
        "source_type": str(row["source_type"]),
        "reliability_score": float(row["reliability_score"]),
    }


def extract_evidence(
    ticket: Mapping[str, Any], conn: sqlite3.Connection
) -> List[ExtractedEvidence]:
    """Extract structured evidence items with source provenance from a ticket."""
    items: List[ExtractedEvidence] = []

    ticket_source = lookup_source(conn, ticket.get("source"))
    monitoring_source = lookup_source(conn, "Automated Monitoring Alert")
    webhook_source = lookup_source(conn, "API Webhook")

    ticket_origin = (
        "system_observed"
        if ticket_source["source_type"] == "telemetry"
        else "customer_reported"
    )

    customer_message = _clean_text(ticket.get("customer_message"))
    if customer_message is not None:
        claims_outage = bool(OUTAGE_PATTERNS.search(customer_message))
        claims_multi_user = bool(MULTI_USER_PATTERNS.search(customer_message))
        claims_payment = bool(PAYMENT_FAILURE_PATTERNS.search(customer_message))
        claims_payment_error = bool(PAYMENT_ERROR_PATTERNS.search(customer_message))
        items.append(
            ExtractedEvidence(
                evidence_text=customer_message,
                evidence_type="customer_report",
                source_name=ticket_source["source_name"],
                source_type=ticket_source["source_type"],
                reliability_score=ticket_source["reliability_score"],
                origin=ticket_origin,
                signals={
                    "claims_outage": claims_outage,
                    "claims_multi_user": claims_multi_user,
                    "claims_payment_failure": claims_payment
                    and (claims_outage or claims_payment_error),
                },
            )
        )

    reported_severity = _clean_text(ticket.get("reported_severity"))
    if reported_severity in {"Critical", "High", "Medium", "Low"}:
        items.append(
            ExtractedEvidence(
                evidence_text=f"Ticket severity reported as {reported_severity}.",
                evidence_type="reported_severity",
                source_name=ticket_source["source_name"],
                source_type=ticket_source["source_type"],
                reliability_score=ticket_source["reliability_score"],
                origin=ticket_origin,
                signals={"reported_severity": reported_severity},
            )
        )

    affected_users = _parse_int(ticket.get("affected_users"))
    if affected_users is not None:
        items.append(
            ExtractedEvidence(
                evidence_text=f"Reported affected users count: {affected_users}.",
                evidence_type="affected_users_metric",
                source_name=ticket_source["source_name"],
                source_type=ticket_source["source_type"],
                reliability_score=ticket_source["reliability_score"],
                origin=ticket_origin,
                signals={"affected_users": affected_users},
            )
        )

    telemetry_affected = _parse_int(ticket.get("telemetry_affected_users"))
    if telemetry_affected is not None:
        items.append(
            ExtractedEvidence(
                evidence_text=f"Telemetry observed affected users: {telemetry_affected}.",
                evidence_type="telemetry_impact",
                source_name=monitoring_source["source_name"],
                source_type=monitoring_source["source_type"],
                reliability_score=monitoring_source["reliability_score"],
                origin="system_observed",
                signals={"telemetry_affected_users": telemetry_affected},
            )
        )

    system_status = _clean_text(ticket.get("system_status"))
    if system_status in {"Operational", "Degraded", "Outage", "Intermittent"}:
        items.append(
            ExtractedEvidence(
                evidence_text=f"Monitoring system reported status: {system_status}.",
                evidence_type="system_telemetry",
                source_name=monitoring_source["source_name"],
                source_type=monitoring_source["source_type"],
                reliability_score=monitoring_source["reliability_score"],
                origin="system_observed",
                signals={"system_status": system_status},
            )
        )

    failure_rate = _parse_float(ticket.get("transaction_failure_rate"))
    if failure_rate is not None:
        items.append(
            ExtractedEvidence(
                evidence_text=f"Telemetry recorded transaction failure rate: {failure_rate}%.",
                evidence_type="transaction_telemetry",
                source_name=webhook_source["source_name"],
                source_type=webhook_source["source_type"],
                reliability_score=webhook_source["reliability_score"],
                origin="system_observed",
                signals={"transaction_failure_rate": failure_rate},
            )
        )

    return items
