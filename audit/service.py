"""Audit engine service for analyzing tickets, persisting audit trails, and tracking outcomes."""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ai_engine.confidence import assess_confidence
from ai_engine.predictor import load_model_bundle, predict_ticket
from ai_engine.reasoning import generate_reasoning_steps
from ai_engine.trainer import DEFAULT_METRICS_PATH, DEFAULT_MODEL_PATH
from database.db import DEFAULT_DB_PATH, get_connection, init_db
from evidence.conflict_detector import detect_conflicts
from evidence.extractor import extract_evidence, lookup_source
from evidence.graph import build_decision_graph, graph_to_json
from evidence.missing_info import (
    VALID_SEVERITIES,
    VALID_SYSTEM_STATUSES,
    analyze_missing_information,
)

logger = logging.getLogger(__name__)

VALID_PRIORITIES = {"Critical", "High", "Medium", "Low"}


class ValidationError(ValueError):
    """Raised when incoming API payload fails validation."""


class DuplicateTicketError(ValueError):
    """Raised when attempting to re-analyze an already audited ticket_id."""


class DecisionNotFoundError(LookupError):
    """Raised when a requested decision_id does not exist."""


def _clean_optional_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    return text


def _safe_severity(value: Any) -> Optional[str]:
    text = _clean_optional_str(value)
    if text is None:
        return None
    lookup = {item.lower(): item for item in VALID_SEVERITIES}
    return lookup.get(text.lower())


def _safe_system_status(value: Any) -> Optional[str]:
    text = _clean_optional_str(value)
    if text is None:
        return None
    lookup = {item.lower(): item for item in VALID_SYSTEM_STATUSES}
    return lookup.get(text.lower())


def _safe_affected_users(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool) or str(value).strip() == "":
        return None
    try:
        num = float(value)
        if math.isfinite(num) and num.is_integer() and num >= 0:
            return int(num)
    except (TypeError, ValueError):
        return None
    return None


def _safe_failure_rate(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool) or str(value).strip() == "":
        return None
    try:
        num = float(value)
        if math.isfinite(num) and 0.0 <= num <= 100.0:
            return round(num, 4)
    except (TypeError, ValueError):
        return None
    return None


def _validate_ticket_payload(payload: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValidationError("Ticket payload must be a JSON object.")

    category = _clean_optional_str(payload.get("category"))
    if category is None:
        raise ValidationError("Field 'category' is required and cannot be empty.")

    raw_ticket_id = payload.get("ticket_id")
    if raw_ticket_id is not None and _clean_optional_str(raw_ticket_id) is None:
        raise ValidationError("Field 'ticket_id' cannot be blank when provided.")

    ticket_id = _clean_optional_str(raw_ticket_id) or f"TCKT-{uuid.uuid4().hex[:8].upper()}"

    has_signal = any(
        _clean_optional_str(payload.get(field)) is not None
        for field in (
            "customer_message",
            "reported_severity",
            "affected_users",
            "system_status",
            "transaction_failure_rate",
        )
    )
    if not has_signal:
        raise ValidationError(
            "Provide at least 'customer_message' or one telemetry/severity field."
        )

    return {
        "ticket_id": ticket_id,
        "customer_message": _clean_optional_str(payload.get("customer_message")),
        "category": category,
        # Preserve raw values for missing/invalid audit detection alongside SQL-safe normalized fields
        "reported_severity": payload.get("reported_severity"),
        "affected_users": payload.get("affected_users"),
        "system_status": payload.get("system_status"),
        "transaction_failure_rate": payload.get("transaction_failure_rate"),
        "telemetry_affected_users": payload.get("telemetry_affected_users"),
        "source": _clean_optional_str(payload.get("source")) or "Customer Portal",
        "sql_reported_severity": _safe_severity(payload.get("reported_severity")),
        "sql_affected_users": _safe_affected_users(payload.get("affected_users")),
        "sql_system_status": _safe_system_status(payload.get("system_status")),
        "sql_transaction_failure_rate": _safe_failure_rate(
            payload.get("transaction_failure_rate")
        ),
    }


def _fetch_decision_bundle(
    conn: sqlite3.Connection, decision_id: int
) -> Optional[Dict[str, Any]]:
    dec_row = conn.execute(
        """
        SELECT d.decision_id, d.ticket_id, d.predicted_priority, d.confidence_score,
               d.decision_status, d.created_at,
               t.customer_message, t.category, t.reported_severity, t.affected_users,
               t.system_status, t.transaction_failure_rate, t.source,
               t.actual_priority, t.actual_outcome
        FROM decisions d
        JOIN tickets t ON t.ticket_id = d.ticket_id
        WHERE d.decision_id = ?;
        """,
        (decision_id,),
    ).fetchone()

    if dec_row is None:
        return None

    ev_rows = conn.execute(
        """
        SELECT e.evidence_id, e.decision_id, e.evidence_text, e.evidence_type,
               e.source_id, s.source_name, s.source_type, s.reliability_score
        FROM evidence_items e
        JOIN sources s ON s.source_id = e.source_id
        WHERE e.decision_id = ?
        ORDER BY e.evidence_id ASC;
        """,
        (decision_id,),
    ).fetchall()

    conflict_rows = conn.execute(
        """
        SELECT conflict_id, decision_id, evidence_id_1, evidence_id_2, conflict_description
        FROM conflicts
        WHERE decision_id = ?
        ORDER BY conflict_id ASC;
        """,
        (decision_id,),
    ).fetchall()

    missing_rows = conn.execute(
        """
        SELECT missing_id, decision_id, missing_field, importance
        FROM missing_information
        WHERE decision_id = ?
        ORDER BY missing_id ASC;
        """,
        (decision_id,),
    ).fetchall()

    step_rows = conn.execute(
        """
        SELECT step_id, decision_id, step_description, step_order
        FROM reasoning_steps
        WHERE decision_id = ?
        ORDER BY step_order ASC;
        """,
        (decision_id,),
    ).fetchall()

    outcome_row = conn.execute(
        """
        SELECT outcome_id, decision_id, actual_outcome, prediction_correct, recorded_at
        FROM outcomes
        WHERE decision_id = ?;
        """,
        (decision_id,),
    ).fetchone()

    missing_step_pattern = re.compile(
        r"([a-zA-Z0-9_]+)\s*\((?:Critical|High|Medium|Low)\s+importance,\s*(missing|invalid)\)"
    )
    persisted_statuses: Dict[str, str] = {}
    for step in step_rows:
        desc = step["step_description"]
        if desc.startswith("[Missing Information]"):
            for field_name, field_status in missing_step_pattern.findall(desc):
                persisted_statuses[field_name] = field_status

    missing_list: List[Dict[str, Any]] = []
    for row in missing_rows:
        item = dict(row)
        item["status"] = persisted_statuses.get(item["missing_field"], "missing")
        missing_list.append(item)

    evidence_list = [dict(row) for row in ev_rows]
    sources_used = list(
        {
            row["source_id"]: {
                "source_id": row["source_id"],
                "source_name": row["source_name"],
                "source_type": row["source_type"],
                "reliability_score": row["reliability_score"],
            }
            for row in evidence_list
        }.values()
    )

    return {
        "decision_id": int(dec_row["decision_id"]),
        "ticket_id": dec_row["ticket_id"],
        "predicted_priority": dec_row["predicted_priority"],
        "confidence_score": dec_row["confidence_score"],
        "decision_status": dec_row["decision_status"],
        "created_at": dec_row["created_at"],
        "ticket": {
            "ticket_id": dec_row["ticket_id"],
            "customer_message": dec_row["customer_message"],
            "category": dec_row["category"],
            "reported_severity": dec_row["reported_severity"],
            "affected_users": dec_row["affected_users"],
            "system_status": dec_row["system_status"],
            "transaction_failure_rate": dec_row["transaction_failure_rate"],
            "source": dec_row["source"],
            "actual_priority": dec_row["actual_priority"],
        },
        "evidence_items": evidence_list,
        "source_provenance": sources_used,
        "conflicts": [dict(row) for row in conflict_rows],
        "missing_information": missing_list,
        "reasoning_steps": [dict(row) for row in step_rows],
        "outcome": dict(outcome_row) if outcome_row is not None else None,
    }


def analyze_ticket(
    payload: Mapping[str, Any],
    db_path: Path | str = DEFAULT_DB_PATH,
    model_path: Path | str = DEFAULT_MODEL_PATH,
    model_bundle: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Run full evidence, conflict, ML, confidence, reasoning, and audit persistence for one ticket."""
    normalized = _validate_ticket_payload(payload)
    bundle = model_bundle if model_bundle is not None else load_model_bundle(model_path)

    init_db(db_path)
    conn = get_connection(db_path)
    try:
        existing_ticket = conn.execute(
            "SELECT ticket_id FROM tickets WHERE ticket_id = ?;",
            (normalized["ticket_id"],),
        ).fetchone()
        existing_decision = conn.execute(
            "SELECT decision_id, decision_status FROM decisions WHERE ticket_id = ?;",
            (normalized["ticket_id"],),
        ).fetchone()

        if existing_decision is not None and existing_decision["decision_status"] != "PENDING":
            raise DuplicateTicketError(
                f"Ticket '{normalized['ticket_id']}' already has decision #{existing_decision['decision_id']}."
            )

        if existing_ticket is not None and existing_decision is None:
            raise DuplicateTicketError(
                f"Ticket '{normalized['ticket_id']}' already exists in the database."
            )

        # Build ML-safe input view using normalized valid values (invalid fields become None -> imputed)
        ml_input = {
            "customer_message": normalized["customer_message"],
            "category": normalized["category"],
            "reported_severity": normalized["sql_reported_severity"],
            "affected_users": normalized["sql_affected_users"],
            "system_status": normalized["sql_system_status"],
            "transaction_failure_rate": normalized["sql_transaction_failure_rate"],
        }

        evidence_items = extract_evidence(normalized, conn)
        conflicts = detect_conflicts(evidence_items)
        missing_info = analyze_missing_information(normalized)
        prediction = predict_ticket(ml_input, bundle=bundle)
        confidence = assess_confidence(
            prediction=prediction,
            missing_info=missing_info,
            conflicts=conflicts,
            evidence_items=evidence_items,
        )
        reasoning_steps = generate_reasoning_steps(
            ticket=normalized,
            evidence_items=evidence_items,
            missing_info=missing_info,
            conflicts=conflicts,
            prediction=prediction,
            confidence=confidence,
        )

        with conn:
            if existing_ticket is None:
                conn.execute(
                    """
                    INSERT INTO tickets (
                        ticket_id, customer_message, category, reported_severity,
                        affected_users, system_status, transaction_failure_rate, source
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        normalized["ticket_id"],
                        normalized["customer_message"],
                        normalized["category"],
                        normalized["sql_reported_severity"],
                        normalized["sql_affected_users"],
                        normalized["sql_system_status"],
                        normalized["sql_transaction_failure_rate"],
                        normalized["source"],
                    ),
                )

            if existing_decision is not None:
                decision_id = int(existing_decision["decision_id"])
                conn.execute(
                    """
                    UPDATE decisions
                    SET predicted_priority = ?,
                        confidence_score = ?,
                        decision_status = ?,
                        created_at = datetime('now')
                    WHERE decision_id = ?;
                    """,
                    (
                        prediction.predicted_priority,
                        confidence.final_confidence,
                        confidence.decision_status,
                        decision_id,
                    ),
                )
                # Clear any Phase 2 placeholder child records before inserting full audit rows
                conn.execute("DELETE FROM conflicts WHERE decision_id = ?;", (decision_id,))
                conn.execute("DELETE FROM evidence_items WHERE decision_id = ?;", (decision_id,))
                conn.execute("DELETE FROM missing_information WHERE decision_id = ?;", (decision_id,))
                conn.execute("DELETE FROM reasoning_steps WHERE decision_id = ?;", (decision_id,))
            else:
                decision_id = int(
                    conn.execute(
                        """
                        INSERT INTO decisions (
                            ticket_id, predicted_priority, confidence_score, decision_status
                        ) VALUES (?, ?, ?, ?);
                        """,
                        (
                            normalized["ticket_id"],
                            prediction.predicted_priority,
                            confidence.final_confidence,
                            confidence.decision_status,
                        ),
                    ).lastrowid
                )

            inserted_evidence_ids: List[int] = []
            for ev in evidence_items:
                src = lookup_source(conn, ev.source_name)
                ev_id = int(
                    conn.execute(
                        """
                        INSERT INTO evidence_items (
                            decision_id, evidence_text, evidence_type, source_id
                        ) VALUES (?, ?, ?, ?);
                        """,
                        (decision_id, ev.evidence_text, ev.evidence_type, src["source_id"]),
                    ).lastrowid
                )
                inserted_evidence_ids.append(ev_id)

            seen_conflict_pairs: set[tuple[int, int, str]] = set()
            for conflict in conflicts:
                ev1_id = inserted_evidence_ids[conflict.evidence_index_1]
                ev2_id = inserted_evidence_ids[conflict.evidence_index_2]
                dedup_key = (min(ev1_id, ev2_id), max(ev1_id, ev2_id), conflict.conflict_description)
                if dedup_key in seen_conflict_pairs:
                    continue
                seen_conflict_pairs.add(dedup_key)
                conn.execute(
                    """
                    INSERT INTO conflicts (
                        decision_id, evidence_id_1, evidence_id_2, conflict_description
                    ) VALUES (?, ?, ?, ?);
                    """,
                    (decision_id, ev1_id, ev2_id, conflict.conflict_description),
                )

            for item in missing_info:
                conn.execute(
                    """
                    INSERT INTO missing_information (
                        decision_id, missing_field, importance
                    ) VALUES (?, ?, ?);
                    """,
                    (decision_id, item.missing_field, item.importance),
                )

            for step in reasoning_steps:
                conn.execute(
                    """
                    INSERT INTO reasoning_steps (
                        decision_id, step_description, step_order
                    ) VALUES (?, ?, ?);
                    """,
                    (decision_id, step.step_description, step.step_order),
                )

        bundle_record = _fetch_decision_bundle(conn, decision_id)
        assert bundle_record is not None

        # Enrich API response with transparent model & confidence breakdown
        bundle_record["model_details"] = {
            "model_name": prediction.model_name,
            "raw_probabilities": prediction.raw_probabilities,
            "calibrated_probabilities": prediction.calibrated_probabilities,
            "raw_probability": prediction.raw_probability,
            "calibrated_probability": prediction.calibrated_probability,
            "used_calibrated": prediction.used_calibrated,
        }
        bundle_record["confidence_breakdown"] = {
            "base_probability": confidence.base_probability,
            "missing_penalty": confidence.missing_penalty,
            "conflict_penalty": confidence.conflict_penalty,
            "reliability_penalty": confidence.reliability_penalty,
            "mean_source_reliability": confidence.mean_source_reliability,
            "final_confidence": confidence.final_confidence,
            "reduction_factors": confidence.reduction_factors,
        }
        bundle_record["missing_information_details"] = [
            {
                "missing_field": item.missing_field,
                "importance": item.importance,
                "status": item.status,
                "reason": item.reason,
            }
            for item in missing_info
        ]
        return bundle_record
    finally:
        conn.close()


def batch_audit(
    tickets_list: Sequence[Mapping[str, Any]],
    db_path: Path | str = DEFAULT_DB_PATH,
    model_path: Path | str = DEFAULT_MODEL_PATH,
) -> Dict[str, Any]:
    """Analyze a batch of support tickets and return aggregate summary and per-ticket results."""
    bundle = load_model_bundle(model_path)
    results: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    skipped_duplicates = 0

    for idx, ticket in enumerate(tickets_list):
        ticket_ref = ticket.get("ticket_id") if isinstance(ticket, Mapping) else None
        try:
            audit_result = analyze_ticket(
                payload=ticket,
                db_path=db_path,
                model_path=model_path,
                model_bundle=bundle,
            )
            results.append(audit_result)
        except DuplicateTicketError as exc:
            skipped_duplicates += 1
            errors.append(
                {
                    "index": idx,
                    "ticket_id": ticket_ref,
                    "error_type": "duplicate",
                    "message": str(exc),
                }
            )
        except ValidationError as exc:
            errors.append(
                {
                    "index": idx,
                    "ticket_id": ticket_ref,
                    "error_type": "validation",
                    "message": str(exc),
                }
            )
        except Exception:
            logger.exception("Unexpected error during batch audit at index %s", idx)
            errors.append(
                {
                    "index": idx,
                    "ticket_id": ticket_ref,
                    "error_type": "internal",
                    "message": "Failed to analyze ticket due to an internal error.",
                }
            )

    return {
        "total": len(tickets_list),
        "analyzed": len(results),
        "skipped_duplicates": skipped_duplicates,
        "failed": len(errors) - skipped_duplicates,
        "results": results,
        "errors": errors,
    }


def list_decisions(
    db_path: Path | str = DEFAULT_DB_PATH,
    limit: int = 50,
    offset: int = 0,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    search: Optional[str] = None,
) -> Dict[str, Any]:
    """Retrieve stored decisions with optional status, priority, and ticket_id search filters."""
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        conditions: List[str] = []
        params: List[Any] = []
        if status is not None:
            conditions.append("d.decision_status = ?")
            params.append(status)
        if priority is not None:
            conditions.append("d.predicted_priority = ?")
            params.append(priority)
        if search is not None and search.strip():
            raw_q = search.strip()
            numeric_q = raw_q.lstrip("#")
            if numeric_q.isdigit():
                conditions.append(
                    "(LOWER(d.ticket_id) LIKE ? OR CAST(d.decision_id AS TEXT) = ?)"
                )
                params.extend([f"%{raw_q.lower()}%", str(int(numeric_q))])
            else:
                conditions.append("LOWER(d.ticket_id) LIKE ?")
                params.append(f"%{raw_q.lower()}%")

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        total = int(
            conn.execute(
                f"SELECT COUNT(*) FROM decisions d {where_clause};",
                params,
            ).fetchone()[0]
        )

        rows = conn.execute(
            f"""
            SELECT d.decision_id, d.ticket_id, d.predicted_priority, d.confidence_score,
                   d.decision_status, d.created_at,
                   t.category, t.reported_severity, t.system_status, t.source,
                   (SELECT COUNT(*) FROM conflicts c WHERE c.decision_id = d.decision_id) AS conflict_count,
                   (SELECT COUNT(*) FROM missing_information m WHERE m.decision_id = d.decision_id) AS missing_count,
                   o.actual_outcome, o.prediction_correct
            FROM decisions d
            JOIN tickets t ON t.ticket_id = d.ticket_id
            LEFT JOIN outcomes o ON o.decision_id = d.decision_id
            {where_clause}
            ORDER BY d.decision_id DESC
            LIMIT ? OFFSET ?;
            """,
            [*params, limit, offset],
        ).fetchall()

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "decisions": [dict(row) for row in rows],
        }
    finally:
        conn.close()


def get_decision_detail(
    decision_id: int, db_path: Path | str = DEFAULT_DB_PATH
) -> Dict[str, Any]:
    """Retrieve a complete decision audit record by decision_id."""
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        record = _fetch_decision_bundle(conn, decision_id)
        if record is None:
            raise DecisionNotFoundError(f"Decision {decision_id} was not found.")
        return record
    finally:
        conn.close()


def get_decision_graph(
    decision_id: int, db_path: Path | str = DEFAULT_DB_PATH
) -> Dict[str, Any]:
    """Build and serialize the NetworkX evidence graph for a decision."""
    record = get_decision_detail(decision_id, db_path=db_path)
    graph = build_decision_graph(record)
    return graph_to_json(graph, decision_id=decision_id)


def record_outcome(
    decision_id: int,
    actual_outcome: str,
    actual_priority: Optional[str] = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """Record post-decision actual outcome and compare predicted vs actual priority."""
    cleaned_outcome = _clean_optional_str(actual_outcome)
    if cleaned_outcome is None:
        raise ValidationError("Field 'actual_outcome' is required and cannot be empty.")

    normalized_priority: Optional[str] = None
    if actual_priority is not None:
        lookup = {p.lower(): p for p in VALID_PRIORITIES}
        normalized_priority = lookup.get(str(actual_priority).strip().lower())
        if normalized_priority is None:
            raise ValidationError(
                f"Invalid 'actual_priority'. Allowed: {sorted(VALID_PRIORITIES)}."
            )

    init_db(db_path)
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT d.decision_id, d.ticket_id, d.predicted_priority, d.confidence_score,
                   d.decision_status, t.actual_priority
            FROM decisions d
            JOIN tickets t ON t.ticket_id = d.ticket_id
            WHERE d.decision_id = ?;
            """,
            (decision_id,),
        ).fetchone()

        if row is None:
            raise DecisionNotFoundError(f"Decision {decision_id} was not found.")

        resolved_priority = normalized_priority or row["actual_priority"]
        predicted_priority = row["predicted_priority"]

        prediction_correct: Optional[int]
        if predicted_priority is not None and resolved_priority is not None:
            prediction_correct = 1 if predicted_priority == resolved_priority else 0
        else:
            prediction_correct = None

        with conn:
            # Preserve the original decisions row completely; only update outcomes (and missing ticket label if newly supplied)
            if normalized_priority is not None and row["actual_priority"] is None:
                conn.execute(
                    """
                    UPDATE tickets
                    SET actual_priority = ?, actual_outcome = ?
                    WHERE ticket_id = ?;
                    """,
                    (normalized_priority, cleaned_outcome, row["ticket_id"]),
                )

            conn.execute(
                """
                INSERT INTO outcomes (decision_id, actual_outcome, prediction_correct, recorded_at)
                VALUES (?, ?, ?, datetime('now'))
                ON CONFLICT(decision_id) DO UPDATE SET
                    actual_outcome = excluded.actual_outcome,
                    prediction_correct = excluded.prediction_correct,
                    recorded_at = datetime('now');
                """,
                (decision_id, cleaned_outcome, prediction_correct),
            )

        outcome_row = conn.execute(
            """
            SELECT outcome_id, decision_id, actual_outcome, prediction_correct, recorded_at
            FROM outcomes
            WHERE decision_id = ?;
            """,
            (decision_id,),
        ).fetchone()

        return {
            "outcome_id": int(outcome_row["outcome_id"]),
            "decision_id": int(outcome_row["decision_id"]),
            "ticket_id": row["ticket_id"],
            "predicted_priority": predicted_priority,
            "actual_priority": resolved_priority,
            "actual_outcome": outcome_row["actual_outcome"],
            "prediction_correct": (
                bool(outcome_row["prediction_correct"])
                if outcome_row["prediction_correct"] is not None
                else None
            ),
            "decision_status": row["decision_status"],
            "recorded_at": outcome_row["recorded_at"],
        }
    finally:
        conn.close()


def get_system_metrics(
    db_path: Path | str = DEFAULT_DB_PATH,
    metrics_path: Path | str = DEFAULT_METRICS_PATH,
) -> Dict[str, Any]:
    """Return persisted ML evaluation metrics alongside live database audit statistics."""
    model_metrics: Optional[Dict[str, Any]] = None
    m_path = Path(metrics_path)
    if m_path.exists():
        model_metrics = json.loads(m_path.read_text(encoding="utf-8"))

    init_db(db_path)
    conn = get_connection(db_path)
    try:
        status_rows = conn.execute(
            "SELECT decision_status, COUNT(*) AS cnt FROM decisions GROUP BY decision_status;"
        ).fetchall()
        status_counts = {row["decision_status"]: int(row["cnt"]) for row in status_rows}

        priority_rows = conn.execute(
            """
            SELECT predicted_priority, COUNT(*) AS cnt
            FROM decisions
            WHERE predicted_priority IS NOT NULL
            GROUP BY predicted_priority;
            """
        ).fetchall()
        priority_counts = {row["predicted_priority"]: int(row["cnt"]) for row in priority_rows}

        total_decisions = int(conn.execute("SELECT COUNT(*) FROM decisions;").fetchone()[0])
        analyzed_decisions = int(
            conn.execute(
                "SELECT COUNT(*) FROM decisions WHERE decision_status != 'PENDING';"
            ).fetchone()[0]
        )
        avg_conf_row = conn.execute(
            "SELECT AVG(confidence_score) FROM decisions WHERE confidence_score IS NOT NULL;"
        ).fetchone()[0]
        total_conflicts = int(conn.execute("SELECT COUNT(*) FROM conflicts;").fetchone()[0])
        total_missing = int(
            conn.execute("SELECT COUNT(*) FROM missing_information;").fetchone()[0]
        )

        evaluated_outcomes = int(
            conn.execute(
                "SELECT COUNT(*) FROM outcomes WHERE prediction_correct IS NOT NULL;"
            ).fetchone()[0]
        )
        correct_outcomes = int(
            conn.execute(
                "SELECT COUNT(*) FROM outcomes WHERE prediction_correct = 1;"
            ).fetchone()[0]
        )
        live_accuracy = (
            round(correct_outcomes / evaluated_outcomes, 4)
            if evaluated_outcomes > 0
            else None
        )

        return {
            "model_metrics": model_metrics,
            "decision_statistics": {
                "total_decisions": total_decisions,
                "analyzed_decisions": analyzed_decisions,
                "status_breakdown": status_counts,
                "predicted_priority_breakdown": priority_counts,
                "average_confidence": (
                    round(float(avg_conf_row), 4) if avg_conf_row is not None else None
                ),
                "total_conflicts_detected": total_conflicts,
                "total_missing_fields_flagged": total_missing,
                "evaluated_outcomes": evaluated_outcomes,
                "correct_outcomes": correct_outcomes,
                "live_outcome_accuracy": live_accuracy,
            },
        }
    finally:
        conn.close()
