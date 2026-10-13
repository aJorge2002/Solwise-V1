"""Command line entry point.

    python -m gambit.ingest FILE [--db PATH] [--report PATH]

Prints the import report as JSON. Exit code 0: the import ran to the end without database
failures (invalid records and review items are reported, not errors). 1: the document was
rejected, the import stopped early or a record hit a database failure. 2: the database
could not be opened.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from gambit.db.connection import SchemaVersionError, UnsafeDatabasePathError, connect, init_db

from .importer import import_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m gambit.ingest",
        description="Import a JSON file of businesses into the Solwise SQLite database.",
    )
    parser.add_argument("file", help="JSON file to import")
    parser.add_argument("--db", help="database path (default: GAMBIT_DB_PATH or the local app-data folder)")
    parser.add_argument("--report", help="also write the JSON report to this file")
    args = parser.parse_args(argv)

    try:
        conn = connect(args.db)
        try:
            init_db(conn)
            report = import_file(conn, args.file)
        finally:
            conn.close()
    except (UnsafeDatabasePathError, SchemaVersionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    text = json.dumps(report.to_dict(), indent=2)
    print(text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    return 0 if report.status == "completed" and report.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
