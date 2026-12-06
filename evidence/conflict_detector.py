"""Conflict detection between contradictory evidence items."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Set, Tuple

from evidence.extractor import ExtractedEvidence


@dataclass
class DetectedConflict:
    """Represents a contradiction between two observed evidence items."""

    evidence_index_1: int
    evidence_index_2: int
    conflict_description: str
    conflict_code: str
    conflict_group: str = ""


def detect_conflicts(
    evidence_items: Sequence[ExtractedEvidence],
) -> List[DetectedConflict]:
    """Identify contradictory pairs of evidence without overlapping or self-conflicts."""
    conflicts: List[DetectedConflict] = []
    seen_keys: Set[Tuple[int, int, str]] = set()

    def _add(
        idx1: int,
        idx2: int,
        code: str,
        description: str,
        group: str,
    ) -> None:
        if idx1 == idx2:
            return
        pair = (min(idx1, idx2), max(idx1, idx2), code)
        if pair in seen_keys:
            return
        seen_keys.add(pair)
        conflicts.append(
            DetectedConflict(
                evidence_index_1=pair[0],
                evidence_index_2=pair[1],
                conflict_description=description,
                conflict_code=code,
                conflict_group=group,
            )
        )

    def _different_cross_origin(ev_customer: ExtractedEvidence, ev_system: ExtractedEvidence) -> bool:
        return (
            ev_customer.origin == "customer_reported"
            and ev_system.origin == "system_observed"
            and ev_customer.source_name != ev_system.source_name
        )

    indexed = list(enumerate(evidence_items))
    reports = [(i, ev) for i, ev in indexed if ev.evidence_type == "customer_report"]
    severities = [(i, ev) for i, ev in indexed if ev.evidence_type == "reported_severity"]
    user_metrics = [(i, ev) for i, ev in indexed if ev.evidence_type == "affected_users_metric"]
    tel_impacts = [(i, ev) for i, ev in indexed if ev.evidence_type == "telemetry_impact"]
    sys_statuses = [(i, ev) for i, ev in indexed if ev.evidence_type == "system_telemetry"]
    tx_rates = [(i, ev) for i, ev in indexed if ev.evidence_type == "transaction_telemetry"]

    # Track system_telemetry indices already flagged by customer outage claims
    # so reported_severity doesn't double-flag the same customer-vs-monitoring contradiction.
    outage_contradicted_status_indices: Set[int] = set()

    # 1. Customer reports outage/service failure vs. monitoring reports Operational
    for r_idx, rep in reports:
        if rep.signals.get("claims_outage"):
            for s_idx, status_ev in sys_statuses:
                if (
                    status_ev.signals.get("system_status") == "Operational"
                    and _different_cross_origin(rep, status_ev)
                ):
                    outage_contradicted_status_indices.add(s_idx)
                    _add(
                        r_idx,
                        s_idx,
                        "OUTAGE_VS_OPERATIONAL",
                        "Customer message reports a service failure or outage, while monitoring reports system status as Operational.",
                        group=f"status_contradiction:{s_idx}",
                    )

    for sev_idx, sev_ev in severities:
        if sev_ev.signals.get("reported_severity") in {"Critical", "High"}:
            for s_idx, status_ev in sys_statuses:
                if s_idx in outage_contradicted_status_indices:
                    continue
                if (
                    status_ev.signals.get("system_status") == "Operational"
                    and _different_cross_origin(sev_ev, status_ev)
                ):
                    _add(
                        sev_idx,
                        s_idx,
                        "HIGH_SEV_VS_OPERATIONAL",
                        f"Ticket severity is reported as {sev_ev.signals['reported_severity']}, while monitoring reports system status as Operational.",
                        group=f"status_contradiction:{s_idx}",
                    )

    # 2. Customer reports multiple users affected vs. zero affected users
    multi_user_contradicted_tel_indices: Set[int] = set()
    for r_idx, rep in reports:
        if rep.origin == "customer_reported" and rep.signals.get("claims_multi_user"):
            for u_idx, user_ev in user_metrics:
                if (
                    user_ev.origin == "customer_reported"
                    and user_ev.signals.get("affected_users") == 0
                ):
                    _add(
                        r_idx,
                        u_idx,
                        "MULTI_USER_VS_ZERO_USERS",
                        "Customer message reports multiple affected users, while affected_users metric is 0.",
                        group=f"user_count_contradiction:{u_idx}",
                    )
            for t_idx, tel_ev in tel_impacts:
                if (
                    tel_ev.signals.get("telemetry_affected_users") == 0
                    and _different_cross_origin(rep, tel_ev)
                ):
                    multi_user_contradicted_tel_indices.add(t_idx)
                    _add(
                        r_idx,
                        t_idx,
                        "MULTI_USER_VS_ZERO_TELEMETRY_USERS",
                        "Customer message reports multiple affected users, while telemetry reports 0 affected users.",
                        group=f"telemetry_users_contradiction:{t_idx}",
                    )

    for u_idx, user_ev in user_metrics:
        if (user_ev.signals.get("affected_users") or 0) > 1:
            for t_idx, tel_ev in tel_impacts:
                if t_idx in multi_user_contradicted_tel_indices:
                    continue
                if (
                    tel_ev.signals.get("telemetry_affected_users") == 0
                    and _different_cross_origin(user_ev, tel_ev)
                ):
                    _add(
                        u_idx,
                        t_idx,
                        "REPORTED_USERS_VS_ZERO_TELEMETRY",
                        f"Ticket reports {user_ev.signals['affected_users']} affected users, while telemetry reports 0 affected users.",
                        group=f"telemetry_users_contradiction:{t_idx}",
                    )

    # 3. Customer reports transaction/payment failures vs. zero (or negligible widespread) failure rate
    for r_idx, rep in reports:
        if rep.signals.get("claims_payment_failure"):
            for tx_idx, tx_ev in tx_rates:
                if not _different_cross_origin(rep, tx_ev):
                    continue
                rate = tx_ev.signals.get("transaction_failure_rate")
                if rate is not None and rate == 0.0:
                    _add(
                        r_idx,
                        tx_idx,
                        "TX_FAILURE_VS_ZERO_RATE",
                        "Customer reports payment or transaction failures, while telemetry records a 0.0% transaction failure rate.",
                        group=f"tx_rate_contradiction:{tx_idx}",
                    )
                elif (
                    rate is not None
                    and 0.0 < rate < 1.5
                    and (rep.signals.get("claims_multi_user") or rep.signals.get("claims_outage"))
                ):
                    _add(
                        r_idx,
                        tx_idx,
                        "OUTAGE_VS_LOW_TX_RATE",
                        f"Customer reports widespread payment failure or outage, while transaction failure rate is low ({rate}%).",
                        group=f"tx_rate_contradiction:{tx_idx}",
                    )

    # 4. System telemetry indicates outage/degradation or high failure rate vs. Low reported severity
    for sev_idx, sev_ev in severities:
        if sev_ev.signals.get("reported_severity") == "Low":
            for s_idx, status_ev in sys_statuses:
                if (
                    status_ev.signals.get("system_status") in {"Outage", "Degraded"}
                    and _different_cross_origin(sev_ev, status_ev)
                ):
                    _add(
                        sev_idx,
                        s_idx,
                        "LOW_SEV_VS_SYSTEM_DEGRADATION",
                        f"Ticket severity is reported as Low, while monitoring reports {status_ev.signals['system_status']}.",
                        group=f"low_sev_vs_telemetry:{s_idx}",
                    )
            for tx_idx, tx_ev in tx_rates:
                rate = tx_ev.signals.get("transaction_failure_rate")
                if (
                    rate is not None
                    and rate >= 15.0
                    and _different_cross_origin(sev_ev, tx_ev)
                ):
                    _add(
                        sev_idx,
                        tx_idx,
                        "LOW_SEV_VS_HIGH_TX_RATE",
                        f"Ticket severity is reported as Low, while transaction failure rate is elevated at {rate}%.",
                        group=f"low_sev_vs_tx:{tx_idx}",
                    )

    return conflicts
