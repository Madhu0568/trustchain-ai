"""SQLite database connectivity and schema initialization for TrustChain AI."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path
from typing import Optional, Tuple

from flask import Flask, current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_DB_PATH = Path(__file__).resolve().parent / "trustchain.db"

DEFAULT_SOURCES: Tuple[Tuple[str, str, float], ...] = (
    ("Automated Monitoring Alert", "telemetry", 0.95),
    ("API Webhook", "telemetry", 0.90),
    ("Enterprise Support Email", "customer_channel", 0.78),
    ("Customer Portal", "customer_channel", 0.75),
    ("Live Chat", "customer_channel", 0.70),
    ("Social Media Mention", "public_channel", 0.45),
    ("Unknown Source", "unspecified", 0.50),
)


def get_connection(db_path: Path | str) -> sqlite3.Connection:
    """Open a standalone SQLite connection with Row factory and foreign keys enabled."""
    resolved_path = Path(db_path)
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(resolved_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection, creating it if needed."""
    if "db" not in g:
        g.db = get_connection(current_app.config["DATABASE"])
    return g.db


def close_db(exception: Optional[BaseException] = None) -> None:
    """Close the request-scoped SQLite connection at teardown."""
    db: Optional[sqlite3.Connection] = g.pop("db", None)
    if db is not None:
        db.close()


def check_db_connection() -> bool:
    """Verify live SQLite connectivity with a lightweight query."""
    try:
        conn = get_db()
        cursor = conn.execute("SELECT 1;")
        row = cursor.fetchone()
        return row is not None and row[0] == 1
    except sqlite3.Error:
        return False


def seed_default_sources(conn: sqlite3.Connection) -> None:
    """Insert known evidence sources idempotently without creating duplicates."""
    conn.executemany(
        """
        INSERT OR IGNORE INTO sources (source_name, source_type, reliability_score)
        VALUES (?, ?, ?);
        """,
        DEFAULT_SOURCES,
    )


def _migrate_tickets_nullable_ground_truth(conn: sqlite3.Connection) -> None:
    """Allow NULL actual_priority/actual_outcome on tickets for live unlabelled API submissions."""
    cols = conn.execute("PRAGMA table_info(tickets);").fetchall()
    needs_migration = any(
        col["name"] in {"actual_priority", "actual_outcome"} and col["notnull"] == 1
        for col in cols
    )
    if not needs_migration:
        return

    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        with conn:
            conn.executescript(
                """
                CREATE TABLE tickets_new (
                    ticket_id TEXT PRIMARY KEY,
                    customer_message TEXT,
                    category TEXT NOT NULL,
                    reported_severity TEXT CHECK (
                        reported_severity IS NULL
                        OR reported_severity IN ('Critical', 'High', 'Medium', 'Low')
                    ),
                    affected_users INTEGER CHECK (
                        affected_users IS NULL OR affected_users >= 0
                    ),
                    system_status TEXT CHECK (
                        system_status IS NULL
                        OR system_status IN ('Operational', 'Degraded', 'Outage', 'Intermittent')
                    ),
                    transaction_failure_rate REAL CHECK (
                        transaction_failure_rate IS NULL
                        OR (transaction_failure_rate >= 0.0 AND transaction_failure_rate <= 100.0)
                    ),
                    source TEXT,
                    actual_priority TEXT CHECK (
                        actual_priority IS NULL
                        OR actual_priority IN ('Critical', 'High', 'Medium', 'Low')
                    ),
                    actual_outcome TEXT,
                    imported_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                INSERT INTO tickets_new SELECT * FROM tickets;
                DROP TABLE tickets;
                ALTER TABLE tickets_new RENAME TO tickets;
                """
            )
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def init_db(db_path: Optional[Path | str] = None) -> Path:
    """Initialize SQLite schema and default lookup records idempotently."""
    target_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")

    conn = get_connection(target_path)
    try:
        conn.executescript(schema_sql)
        # Re-enable foreign keys because executescript resets connection state
        conn.execute("PRAGMA foreign_keys = ON;")
        _migrate_tickets_nullable_ground_truth(conn)
        with conn:
            seed_default_sources(conn)
    finally:
        conn.close()

    return target_path


def init_app(app: Flask) -> None:
    """Register database teardown hooks and initialize schema on app setup."""
    init_db(app.config["DATABASE"])
    app.teardown_appcontext(close_db)


def _main() -> None:
    parser = argparse.ArgumentParser(description="Initialize TrustChain AI SQLite database.")
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to the SQLite database file.",
    )
    args = parser.parse_args()
    initialized_path = init_db(args.db)
    print(f"Database initialized successfully at {initialized_path}")


if __name__ == "__main__":
    _main()
