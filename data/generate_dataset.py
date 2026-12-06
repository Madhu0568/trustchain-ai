"""Generate a synthetic customer support ticket dataset for TrustChain AI (SNH-AI-05).

Produces 360 realistic, anonymized support ticket records with:
- Six support scenarios (Payment Failure, Server Outage, Login Problem,
  Network Connectivity, Application Crash, Minor Complaint)
- Intentionally conflicting evidence between customer reports and telemetry
- Intentionally missing fields in a subset of records
- Ground-truth priority and post-decision outcome labels for future ML experiments
"""

from __future__ import annotations

import csv
import random
from pathlib import Path
from typing import Any, Dict, List, Optional

OUTPUT_PATH = Path(__file__).resolve().parent / "support_tickets.csv"
RANDOM_SEED = 42
NUM_RECORDS = 360

SOURCES = [
    "Customer Portal",
    "Enterprise Support Email",
    "Automated Monitoring Alert",
    "Live Chat",
    "Social Media Mention",
    "API Webhook",
]

SCENARIOS: List[Dict[str, Any]] = [
    {
        "category": "Payment Failure",
        "messages": [
            "Checkout payments are failing with gateway timeout errors for multiple buyers.",
            "Card authorization endpoint returns HTTP 502 across our storefront checkout.",
            "Recurring subscription billing failed to process this morning for active accounts.",
            "Payment confirmation webhook is delayed and orders remain stuck in pending state.",
            "A single invoice retry failed with a generic decline message at checkout.",
        ],
        "outcomes": {
            "Critical": "Confirmed Payment Gateway Incident - Hotfix Deployed",
            "High": "Confirmed Billing Queue Bottleneck - Escalated to Payments Team",
            "Medium": "Resolved - Gateway Retry Policy Adjusted",
            "Low": "False Alarm - Isolated Card Decline",
        },
    },
    {
        "category": "Server Outage",
        "messages": [
            "Primary production API cluster is unreachable and returning 503 errors globally.",
            "Customer dashboard is completely down for our entire organization since 09:15 UTC.",
            "Regional EU compute node stopped responding to health probes and user requests.",
            "Application servers are restarting repeatedly under peak traffic load.",
            "Status page briefly showed degraded latency on one background worker node.",
        ],
        "outcomes": {
            "Critical": "Confirmed Regional Outage - Failover Executed",
            "High": "Confirmed Cluster Degradation - Capacity Scaled",
            "Medium": "Resolved - Worker Node Restarted",
            "Low": "False Alarm - Monitoring Accurate",
        },
    },
    {
        "category": "Login Problem",
        "messages": [
            "SSO authentication is rejecting all enterprise workspace logins with invalid token errors.",
            "Password reset emails are failing to deliver and MFA codes are timing out.",
            "Users on the mobile client are unexpectedly logged out every few minutes.",
            "OAuth callback returns an authorization error after recent identity provider sync.",
            "Unable to sign in after updating account password in profile settings.",
        ],
        "outcomes": {
            "Critical": "Confirmed Auth Service Outage - Token Signing Restored",
            "High": "Confirmed SSO Configuration Regression - Rolled Back",
            "Medium": "Resolved - Session Cache Cleared",
            "Low": "Resolved - User Credential Reset",
        },
    },
    {
        "category": "Network Connectivity",
        "messages": [
            "Severe packet loss and DNS resolution failures impacting all API integrations.",
            "Enterprise webhook traffic is dropping between US-East ingress and tenant endpoints.",
            "High latency spikes over 4000ms observed when syncing workspace assets.",
            "Intermittent TLS handshake timeouts reported from multiple regional offices.",
            "Slow file upload speeds experienced on large export downloads.",
        ],
        "outcomes": {
            "Critical": "Confirmed Ingress Routing Failure - Traffic Rerouted",
            "High": "Confirmed Upstream ISP Degradation - Mitigated",
            "Medium": "Resolved - DNS TTL & Edge Cache Tuned",
            "Low": "Transient Network Jitter - Self-Recovered",
        },
    },
    {
        "category": "Application Crash",
        "messages": [
            "Desktop client crashes immediately on launch after today's v4.2 update.",
            "Analytics export worker crashes with out-of-memory error on large reports.",
            "Mobile app freezes and force-closes whenever opening the billing history view.",
            "Browser dashboard throws unhandled exception when filtering audit logs.",
            "Settings modal occasionally closes unexpectedly when toggling dark theme.",
        ],
        "outcomes": {
            "Critical": "Confirmed Release Regression - Patch v4.2.1 Shipped",
            "High": "Confirmed Memory Leak in Export Worker - Patched",
            "Medium": "Resolved - Frontend Null Guard Added",
            "Low": "Minor UI Defect - Scheduled for Next Sprint",
        },
    },
    {
        "category": "Minor Complaint",
        "messages": [
            "Typo noticed in the monthly summary email footer text.",
            "CSV column header capitalization looks inconsistent in downloaded reports.",
            "Would appreciate an option to customize dashboard chart colors.",
            "Tooltip alignment is slightly off on narrow tablet viewports.",
            "Documentation link in settings opens in the same tab instead of a new tab.",
        ],
        "outcomes": {
            "Critical": "Escalated - Misclassified Policy Compliance Issue",
            "High": "Escalated - Customer Retention Follow-Up",
            "Medium": "Logged - UI Improvement Queued",
            "Low": "Standard Queue Resolution - Backlog Item Created",
        },
    },
]

CONFLICTING_PAYMENT_MSG = (
    "Payment server appears down; multiple customers cannot complete checkout transactions."
)


def _derive_priority(
    category: str,
    reported_sev: str,
    affected_users: int,
    system_status: str,
    failure_rate: float,
    is_conflict: bool,
    rng: random.Random,
) -> str:
    """Compute realistic ground-truth priority based on underlying incident severity."""
    if category == "Minor Complaint" and not is_conflict:
        return "Low" if rng.random() < 0.85 else "Medium"

    score = 0
    if system_status == "Outage":
        score += 4
    elif system_status == "Degraded":
        score += 2
    elif system_status == "Intermittent":
        score += 1

    if failure_rate >= 35.0:
        score += 4
    elif failure_rate >= 15.0:
        score += 2
    elif failure_rate >= 3.0:
        score += 1

    if affected_users >= 200:
        score += 3
    elif affected_users >= 40:
        score += 2
    elif affected_users >= 5:
        score += 1

    sev_weight = {"Critical": 3, "High": 2, "Medium": 1, "Low": 0}[reported_sev]
    score += sev_weight

    if is_conflict:
        # In conflicting cases, actual priority reflects balanced investigation
        # rather than blindly trusting either the report or telemetry alone.
        if system_status == "Operational" and failure_rate < 2.0 and affected_users >= 50:
            return rng.choice(["High", "Medium"])
        if system_status in {"Outage", "Degraded"} and reported_sev == "Low":
            return "High" if failure_rate >= 15.0 else "Medium"

    if score >= 9:
        return "Critical"
    if score >= 6:
        return "High"
    if score >= 3:
        return "Medium"
    return "Low"


def generate_records(num_records: int = NUM_RECORDS, seed: int = RANDOM_SEED) -> List[Dict[str, Any]]:
    """Generate synthetic customer support ticket records."""
    rng = random.Random(seed)
    records: List[Dict[str, Any]] = []

    for idx in range(1, num_records + 1):
        ticket_id = f"TCKT-{idx:04d}"
        scenario = SCENARIOS[(idx - 1) % len(SCENARIOS)]
        category = scenario["category"]

        # ~22% of records intentionally contain conflicting evidence
        is_conflict = (idx % 9 == 0) or (idx % 11 == 0)

        if is_conflict and category == "Payment Failure":
            # Matches the core SNH-AI-05 example: customer reports outage, monitoring says operational
            customer_message = CONFLICTING_PAYMENT_MSG
            reported_severity = "Critical"
            affected_users = rng.randint(60, 450)
            system_status = "Operational"
            failure_rate = round(rng.uniform(0.0, 1.2), 2)
            source = rng.choice(["Customer Portal", "Enterprise Support Email", "Live Chat"])
        elif is_conflict and category != "Minor Complaint":
            if rng.random() < 0.5:
                # High customer alarm vs healthy monitoring telemetry
                customer_message = scenario["messages"][0]
                reported_severity = rng.choice(["Critical", "High"])
                affected_users = rng.randint(35, 300)
                system_status = "Operational"
                failure_rate = round(rng.uniform(0.0, 1.5), 2)
                source = rng.choice(["Customer Portal", "Social Media Mention", "Live Chat"])
            else:
                # Telemetry indicates real degradation while ticket downplays severity
                customer_message = scenario["messages"][-1]
                reported_severity = "Low"
                affected_users = rng.randint(15, 180)
                system_status = rng.choice(["Outage", "Degraded"])
                failure_rate = round(rng.uniform(18.0, 68.0), 2)
                source = rng.choice(["Automated Monitoring Alert", "API Webhook", "Customer Portal"])
        elif category == "Minor Complaint":
            customer_message = rng.choice(scenario["messages"])
            reported_severity = rng.choice(["Low", "Low", "Medium"])
            affected_users = rng.randint(1, 3)
            system_status = "Operational"
            failure_rate = round(rng.uniform(0.0, 0.5), 2)
            source = rng.choice(["Customer Portal", "Enterprise Support Email", "Live Chat"])
        else:
            severity_tier = rng.choices(
                ["Critical", "High", "Medium", "Low"],
                weights=[0.20, 0.30, 0.30, 0.20],
                k=1,
            )[0]
            msg_idx = {"Critical": 0, "High": 1, "Medium": 2, "Low": 4}[severity_tier]
            customer_message = scenario["messages"][min(msg_idx, len(scenario["messages"]) - 1)]
            reported_severity = severity_tier
            if severity_tier == "Critical":
                affected_users = rng.randint(150, 1200)
                system_status = rng.choice(["Outage", "Degraded"])
                failure_rate = round(rng.uniform(35.0, 95.0), 2)
            elif severity_tier == "High":
                affected_users = rng.randint(30, 220)
                system_status = rng.choice(["Degraded", "Intermittent"])
                failure_rate = round(rng.uniform(12.0, 42.0), 2)
            elif severity_tier == "Medium":
                affected_users = rng.randint(5, 45)
                system_status = rng.choice(["Intermittent", "Operational"])
                failure_rate = round(rng.uniform(1.5, 12.0), 2)
            else:
                affected_users = rng.randint(1, 6)
                system_status = "Operational"
                failure_rate = round(rng.uniform(0.0, 1.5), 2)
            source = rng.choice(SOURCES)

        actual_priority = _derive_priority(
            category=category,
            reported_sev=reported_severity,
            affected_users=affected_users,
            system_status=system_status,
            failure_rate=failure_rate,
            is_conflict=is_conflict,
            rng=rng,
        )
        if is_conflict and system_status == "Operational" and actual_priority in {"Medium", "Low"}:
            actual_outcome = "False Alarm - Monitoring Accurate"
        else:
            actual_outcome = scenario["outcomes"][actual_priority]

        # Intentionally introduce missing values in ~18% of records (spread across optional fields)
        out_severity: Optional[str] = reported_severity
        out_users: Optional[int] = affected_users
        out_status: Optional[str] = system_status
        out_rate: Optional[float] = failure_rate
        out_source: Optional[str] = source

        if idx % 7 == 0:
            out_users = None
        if idx % 10 == 0:
            out_status = None
        if idx % 13 == 0:
            out_rate = None
        if idx % 17 == 0:
            out_severity = None
        if idx % 29 == 0:
            out_source = None

        records.append(
            {
                "ticket_id": ticket_id,
                "customer_message": customer_message,
                "category": category,
                "reported_severity": "" if out_severity is None else out_severity,
                "affected_users": "" if out_users is None else out_users,
                "system_status": "" if out_status is None else out_status,
                "transaction_failure_rate": "" if out_rate is None else out_rate,
                "source": "" if out_source is None else out_source,
                "actual_priority": actual_priority,
                "actual_outcome": actual_outcome,
            }
        )

    return records


def write_dataset(output_path: Path = OUTPUT_PATH, num_records: int = NUM_RECORDS) -> Path:
    """Write the synthetic dataset to CSV."""
    records = generate_records(num_records=num_records)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "ticket_id",
        "customer_message",
        "category",
        "reported_severity",
        "affected_users",
        "system_status",
        "transaction_failure_rate",
        "source",
        "actual_priority",
        "actual_outcome",
    ]
    with output_path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)
    return output_path


if __name__ == "__main__":
    path = write_dataset()
    print(f"Generated {NUM_RECORDS} records at {path}")
