"""Phase 2 tests for SQLite schema, foreign keys, CSV loading, duplicates, and missing values."""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from database import DEFAULT_CSV_PATH, get_connection, init_db, load_csv_to_db

EXPECTED_TABLES = {
    "tickets",
    "sources",
    "decisions",
    "evidence_items",
    "conflicts",
    "missing_information",
    "reasoning_steps",
    "outcomes",
}


def test_database_connection_and_foreign_keys_enabled(tmp_path: Path):
    """get_connection should enable SQLite foreign key enforcement."""
    db_path = tmp_path / "fk_check.db"
    conn = get_connection(db_path)
    try:
        fk_status = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert fk_status == 1
    finally:
        conn.close()


def test_table_creation_and_idempotent_init(tmp_path: Path):
    """init_db should create all required tables and seed sources without duplicates."""
    db_path = tmp_path / "schema_test.db"
    init_db(db_path)
    init_db(db_path)  # Repeated call must be idempotent

    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table';"
        ).fetchall()
        table_names = {row["name"] for row in rows}
        assert EXPECTED_TABLES.issubset(table_names)

        source_count = conn.execute("SELECT COUNT(*) FROM sources;").fetchone()[0]
        assert source_count == 7
    finally:
        conn.close()


def test_foreign_key_constraints_enforced(tmp_path: Path):
    """Foreign key constraints should reject orphaned rows across all audit tables."""
    db_path = tmp_path / "fk_constraints.db"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        # Decision referencing non-existent ticket_id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO decisions (ticket_id, decision_status) VALUES ('MISSING-1', 'PENDING');"
            )

        # Evidence referencing non-existent decision_id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO evidence_items (decision_id, evidence_text, evidence_type, source_id)
                VALUES (9999, 'Sample', 'customer_report', 1);
                """
            )

        # Create valid ticket -> decision -> two evidence items
        with conn:
            conn.execute(
                """
                INSERT INTO tickets (
                    ticket_id, customer_message, category, actual_priority, actual_outcome
                ) VALUES ('TCKT-FK-1', 'Payment error', 'Payment Failure', 'High', 'Confirmed');
                """
            )
            decision_id = conn.execute(
                "INSERT INTO decisions (ticket_id, decision_status) VALUES ('TCKT-FK-1', 'PENDING');"
            ).lastrowid
            ev1 = conn.execute(
                """
                INSERT INTO evidence_items (decision_id, evidence_text, evidence_type, source_id)
                VALUES (?, 'Customer says payment down', 'customer_report', 4);
                """,
                (decision_id,),
            ).lastrowid
            ev2 = conn.execute(
                """
                INSERT INTO evidence_items (decision_id, evidence_text, evidence_type, source_id)
                VALUES (?, 'Monitoring says operational', 'system_telemetry', 1);
                """,
                (decision_id,),
            ).lastrowid

        # Conflict referencing non-existent evidence_id_2
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO conflicts (decision_id, evidence_id_1, evidence_id_2, conflict_description)
                VALUES (?, ?, 99999, 'Invalid ref');
                """,
                (decision_id, ev1),
            )

        # Conflict referencing the same evidence item twice violates CHECK constraint
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO conflicts (decision_id, evidence_id_1, evidence_id_2, conflict_description)
                VALUES (?, ?, ?, 'Self conflict');
                """,
                (decision_id, ev1, ev1),
            )

        # Missing info, reasoning steps, and outcomes with invalid decision_id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO missing_information (decision_id, missing_field, importance)
                VALUES (9999, 'affected_users', 'High');
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO reasoning_steps (decision_id, step_description, step_order)
                VALUES (9999, 'Step 1', 1);
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO outcomes (decision_id, actual_outcome)
                VALUES (9999, 'Confirmed');
                """
            )

        # Valid linked audit records succeed
        with conn:
            conn.execute(
                """
                INSERT INTO conflicts (decision_id, evidence_id_1, evidence_id_2, conflict_description)
                VALUES (?, ?, ?, 'Customer report conflicts with monitoring');
                """,
                (decision_id, ev1, ev2),
            )
            conn.execute(
                """
                INSERT INTO missing_information (decision_id, missing_field, importance)
                VALUES (?, 'transaction_failure_rate', 'High');
                """,
                (decision_id,),
            )
            conn.execute(
                """
                INSERT INTO reasoning_steps (decision_id, step_description, step_order)
                VALUES (?, 'Checked monitoring vs customer report', 1);
                """,
                (decision_id,),
            )
            conn.execute(
                """
                INSERT INTO outcomes (decision_id, actual_outcome, prediction_correct)
                VALUES (?, 'Confirmed', NULL);
                """,
                (decision_id,),
            )
    finally:
        conn.close()


def test_synthetic_dataset_structure_and_size():
    """Synthetic CSV dataset should exist and contain at least 300 records with required columns."""
    assert DEFAULT_CSV_PATH.exists()
    df = pd.read_csv(DEFAULT_CSV_PATH)
    assert len(df) >= 300
    expected_cols = {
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
    }
    assert expected_cols.issubset(set(df.columns))


def test_dataset_loading_and_duplicate_prevention(tmp_path: Path):
    """load_csv_to_db should import all tickets once and skip duplicates on rerun."""
    db_path = tmp_path / "load_test.db"

    first_run = load_csv_to_db(csv_path=DEFAULT_CSV_PATH, db_path=db_path)
    assert first_run.total_rows >= 300
    assert first_run.inserted == first_run.total_rows
    assert first_run.skipped_duplicates == 0
    assert first_run.validation_errors == 0

    second_run = load_csv_to_db(csv_path=DEFAULT_CSV_PATH, db_path=db_path)
    assert second_run.inserted == 0
    assert second_run.skipped_duplicates == first_run.total_rows
    assert second_run.validation_errors == 0

    conn = get_connection(db_path)
    try:
        tickets_count = conn.execute("SELECT COUNT(*) FROM tickets;").fetchone()[0]
        decisions_count = conn.execute("SELECT COUNT(*) FROM decisions;").fetchone()[0]
        outcomes_count = conn.execute("SELECT COUNT(*) FROM outcomes;").fetchone()[0]
        evidence_count = conn.execute("SELECT COUNT(*) FROM evidence_items;").fetchone()[0]
        pending_count = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE decision_status = 'PENDING' AND predicted_priority IS NULL;"
        ).fetchone()[0]

        assert tickets_count == first_run.total_rows
        assert decisions_count == first_run.total_rows
        assert outcomes_count == first_run.total_rows
        assert pending_count == first_run.total_rows
        assert evidence_count >= first_run.total_rows
    finally:
        conn.close()


def test_missing_values_duplicate_rows_and_graceful_error_handling(tmp_path: Path):
    """Loader should store missing fields as NULL, skip duplicate IDs, and handle bad rows gracefully."""
    csv_path = tmp_path / "edge_cases.csv"
    db_path = tmp_path / "edge_cases.db"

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
    rows = [
        # Valid row with missing optional values
        {
            "ticket_id": "TCKT-EDGE-1",
            "customer_message": "Checkout failed for our account.",
            "category": "Payment Failure",
            "reported_severity": "",
            "affected_users": "",
            "system_status": "",
            "transaction_failure_rate": "",
            "source": "",
            "actual_priority": "High",
            "actual_outcome": "Confirmed",
        },
        # Duplicate ticket_id in same CSV
        {
            "ticket_id": "TCKT-EDGE-1",
            "customer_message": "Duplicate entry",
            "category": "Payment Failure",
            "reported_severity": "High",
            "affected_users": "10",
            "system_status": "Degraded",
            "transaction_failure_rate": "15.0",
            "source": "Customer Portal",
            "actual_priority": "High",
            "actual_outcome": "Confirmed",
        },
        # Invalid row (negative affected_users) should not crash loader
        {
            "ticket_id": "TCKT-EDGE-BAD",
            "customer_message": "Invalid user count",
            "category": "Login Problem",
            "reported_severity": "Medium",
            "affected_users": "-5",
            "system_status": "Operational",
            "transaction_failure_rate": "0.0",
            "source": "Live Chat",
            "actual_priority": "Low",
            "actual_outcome": "Resolved",
        },
    ]

    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    result = load_csv_to_db(csv_path=csv_path, db_path=db_path)
    assert result.total_rows == 3
    assert result.inserted == 1
    assert result.skipped_duplicates == 1
    assert result.validation_errors == 1
    assert len(result.errors) == 1

    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM tickets WHERE ticket_id = 'TCKT-EDGE-1';"
        ).fetchone()
        assert row is not None
        assert row["reported_severity"] is None
        assert row["affected_users"] is None
        assert row["system_status"] is None
        assert row["transaction_failure_rate"] is None
        assert row["source"] is None
    finally:
        conn.close()

    # Missing file should be handled gracefully without raising an unhandled exception
    missing_result = load_csv_to_db(csv_path=tmp_path / "does_not_exist.csv", db_path=db_path)
    assert missing_result.inserted == 0
    assert len(missing_result.errors) == 1
