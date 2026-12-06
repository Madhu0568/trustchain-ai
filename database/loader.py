"""CSV dataset loader for importing support tickets into SQLite."""

from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import pandas as pd

from database.db import DEFAULT_DB_PATH, get_connection, init_db

DEFAULT_CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "support_tickets.csv"

REQUIRED_COLUMNS = {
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

VALID_PRIORITIES = {"Critical", "High", "Medium", "Low"}
VALID_SYSTEM_STATUSES = {"Operational", "Degraded", "Outage", "Intermittent"}


@dataclass
class LoadResult:
    """Summary of a CSV-to-SQLite import run."""

    total_rows: int = 0
    inserted: int = 0
    skipped_duplicates: int = 0
    validation_errors: int = 0
    errors: List[str] = field(default_factory=list)


def _clean_str(value: Any) -> Optional[str]:
    """Convert NaN/blank values to None, otherwise return a stripped string."""
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text if text else None


def _normalize_choice(value: Any, allowed: set[str], field_name: str, required: bool) -> Optional[str]:
    """Validate and normalize an enumerated string field."""
    cleaned = _clean_str(value)
    if cleaned is None:
        if required:
            raise ValueError(f"Missing required field '{field_name}'.")
        return None

    lookup = {item.lower(): item for item in allowed}
    normalized = lookup.get(cleaned.lower())
    if normalized is None:
        raise ValueError(
            f"Invalid value '{cleaned}' for '{field_name}'. Allowed: {sorted(allowed)}."
        )
    return normalized


def _parse_non_negative_int(value: Any, field_name: str) -> Optional[int]:
    """Parse an optional non-negative integer field."""
    cleaned = _clean_str(value)
    if cleaned is None:
        return None
    try:
        numeric = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid integer '{cleaned}' for '{field_name}'.") from exc

    if not numeric.is_integer() or numeric < 0:
        raise ValueError(f"Field '{field_name}' must be a non-negative integer, got '{cleaned}'.")
    return int(numeric)


def _parse_percentage(value: Any, field_name: str) -> Optional[float]:
    """Parse an optional float percentage in [0.0, 100.0]."""
    cleaned = _clean_str(value)
    if cleaned is None:
        return None
    try:
        numeric = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid float '{cleaned}' for '{field_name}'.") from exc

    if numeric < 0.0 or numeric > 100.0:
        raise ValueError(f"Field '{field_name}' must be between 0 and 100, got '{cleaned}'.")
    return round(numeric, 4)


def validate_and_normalize_row(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate a raw CSV row and convert fields into SQLite-ready Python types."""
    ticket_id = _clean_str(row.get("ticket_id"))
    if ticket_id is None:
        raise ValueError("Missing required field 'ticket_id'.")

    category = _clean_str(row.get("category"))
    if category is None:
        raise ValueError("Missing required field 'category'.")

    actual_priority = _normalize_choice(
        row.get("actual_priority"), VALID_PRIORITIES, "actual_priority", required=True
    )
    actual_outcome = _clean_str(row.get("actual_outcome"))
    if actual_outcome is None:
        raise ValueError("Missing required field 'actual_outcome'.")

    return {
        "ticket_id": ticket_id,
        "customer_message": _clean_str(row.get("customer_message")),
        "category": category,
        "reported_severity": _normalize_choice(
            row.get("reported_severity"), VALID_PRIORITIES, "reported_severity", required=False
        ),
        "affected_users": _parse_non_negative_int(row.get("affected_users"), "affected_users"),
        "system_status": _normalize_choice(
            row.get("system_status"), VALID_SYSTEM_STATUSES, "system_status", required=False
        ),
        "transaction_failure_rate": _parse_percentage(
            row.get("transaction_failure_rate"), "transaction_failure_rate"
        ),
        "source": _clean_str(row.get("source")),
        "actual_priority": actual_priority,
        "actual_outcome": actual_outcome,
    }


def _resolve_source_id(
    conn: sqlite3.Connection,
    source_cache: Dict[str, int],
    source_name: Optional[str],
) -> int:
    """Return the source_id for a source name, inserting unknown custom sources safely."""
    resolved_name = source_name or "Unknown Source"
    if resolved_name in source_cache:
        return source_cache[resolved_name]

    conn.execute(
        """
        INSERT OR IGNORE INTO sources (source_name, source_type, reliability_score)
        VALUES (?, 'custom', 0.50);
        """,
        (resolved_name,),
    )
    row = conn.execute(
        "SELECT source_id FROM sources WHERE source_name = ?;",
        (resolved_name,),
    ).fetchone()
    if row is None:
        raise sqlite3.IntegrityError(f"Failed to resolve source_id for '{resolved_name}'.")
    source_id = int(row["source_id"])
    source_cache[resolved_name] = source_id
    return source_id


def load_csv_to_db(
    csv_path: Path | str = DEFAULT_CSV_PATH,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> LoadResult:
    """Validate and import support ticket records from CSV into SQLite."""
    result = LoadResult()
    csv_file = Path(csv_path)

    if not csv_file.exists():
        result.errors.append(f"CSV file not found: {csv_file}")
        return result

    try:
        df = pd.read_csv(csv_file, dtype=str, keep_default_na=True)
    except Exception as exc:
        result.errors.append(f"Failed to read CSV file '{csv_file}': {exc}")
        return result

    missing_cols = sorted(REQUIRED_COLUMNS - set(df.columns))
    if missing_cols:
        result.errors.append(f"CSV is missing required columns: {missing_cols}")
        return result

    result.total_rows = len(df)
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        existing_tickets = {
            row["ticket_id"]
            for row in conn.execute("SELECT ticket_id FROM tickets;").fetchall()
        }
        source_cache: Dict[str, int] = {
            row["source_name"]: int(row["source_id"])
            for row in conn.execute("SELECT source_id, source_name FROM sources;").fetchall()
        }
        monitoring_source_id = _resolve_source_id(
            conn, source_cache, "Automated Monitoring Alert"
        )

        for idx, raw_row in enumerate(df.to_dict(orient="records"), start=1):
            raw_ticket_id = _clean_str(raw_row.get("ticket_id"))
            if raw_ticket_id is not None and raw_ticket_id in existing_tickets:
                result.skipped_duplicates += 1
                continue

            try:
                record = validate_and_normalize_row(raw_row)
            except ValueError as exc:
                result.validation_errors += 1
                result.errors.append(f"Row {idx} ({raw_ticket_id or 'unknown'}): {exc}")
                continue

            if record["ticket_id"] in existing_tickets:
                result.skipped_duplicates += 1
                continue

            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO tickets (
                            ticket_id, customer_message, category, reported_severity,
                            affected_users, system_status, transaction_failure_rate,
                            source, actual_priority, actual_outcome
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            record["ticket_id"],
                            record["customer_message"],
                            record["category"],
                            record["reported_severity"],
                            record["affected_users"],
                            record["system_status"],
                            record["transaction_failure_rate"],
                            record["source"],
                            record["actual_priority"],
                            record["actual_outcome"],
                        ),
                    )

                    decision_cursor = conn.execute(
                        """
                        INSERT INTO decisions (
                            ticket_id, predicted_priority, confidence_score, decision_status
                        ) VALUES (?, NULL, NULL, 'PENDING');
                        """,
                        (record["ticket_id"],),
                    )
                    decision_id = int(decision_cursor.lastrowid)

                    report_source_id = _resolve_source_id(
                        conn, source_cache, record["source"]
                    )
                    if record["customer_message"] is not None:
                        conn.execute(
                            """
                            INSERT INTO evidence_items (
                                decision_id, evidence_text, evidence_type, source_id
                            ) VALUES (?, ?, 'customer_report', ?);
                            """,
                            (decision_id, record["customer_message"], report_source_id),
                        )

                    if (
                        record["system_status"] is not None
                        or record["transaction_failure_rate"] is not None
                    ):
                        status_text = record["system_status"] or "Missing"
                        rate_text = (
                            f"{record['transaction_failure_rate']}%"
                            if record["transaction_failure_rate"] is not None
                            else "Missing"
                        )
                        telemetry_text = (
                            f"System status: {status_text}; "
                            f"Transaction failure rate: {rate_text}"
                        )
                        conn.execute(
                            """
                            INSERT INTO evidence_items (
                                decision_id, evidence_text, evidence_type, source_id
                            ) VALUES (?, ?, 'system_telemetry', ?);
                            """,
                            (decision_id, telemetry_text, monitoring_source_id),
                        )

                    conn.execute(
                        """
                        INSERT INTO outcomes (
                            decision_id, actual_outcome, prediction_correct
                        ) VALUES (?, ?, NULL);
                        """,
                        (decision_id, record["actual_outcome"]),
                    )

                existing_tickets.add(record["ticket_id"])
                result.inserted += 1
            except sqlite3.Error as exc:
                result.validation_errors += 1
                result.errors.append(
                    f"Row {idx} ({record['ticket_id']}): database error: {exc}"
                )
    finally:
        conn.close()

    return result


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Load synthetic customer support CSV dataset into SQLite."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV_PATH,
        help="Path to the input CSV dataset.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to the target SQLite database.",
    )
    args = parser.parse_args()

    summary = load_csv_to_db(csv_path=args.csv, db_path=args.db)
    print(
        f"Load complete: total={summary.total_rows}, "
        f"inserted={summary.inserted}, "
        f"skipped_duplicates={summary.skipped_duplicates}, "
        f"validation_errors={summary.validation_errors}"
    )
    for err in summary.errors:
        print(f"  ERROR: {err}")


if __name__ == "__main__":
    _main()
