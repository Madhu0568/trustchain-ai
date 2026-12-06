"""CLI entry point to initialize the TrustChain AI SQLite database."""

from __future__ import annotations

import argparse
from pathlib import Path

from database.db import DEFAULT_DB_PATH, init_db


def main() -> None:
    """Parse arguments and initialize the SQLite database schema."""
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
    main()
