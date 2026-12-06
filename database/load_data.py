"""CLI entry point to load the synthetic support ticket CSV into SQLite."""

from __future__ import annotations

import argparse
from pathlib import Path

from database.db import DEFAULT_DB_PATH
from database.loader import DEFAULT_CSV_PATH, load_csv_to_db


def main() -> None:
    """Parse arguments and import CSV records into the SQLite database."""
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
    main()
