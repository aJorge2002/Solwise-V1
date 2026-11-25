"""Send the local waitlist copy (waitlist.db) to the Supabase ``waitlist`` table (2026-10-20, owner: the waitlist lives
in Supabase). Run once after the table is made, for the addresses collected before, and again whenever the app logged
that Supabase could not be reached. Safe to repeat: an address already there is skipped by Supabase.

    python -m gambit.waitlist_sync [--data DIR]
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from gambit.auth.client import AuthClient, AuthError
from gambit.auth.config import load_auth_config
from gambit.db.connection import default_db_path


def sync(path: Path, client: Any) -> tuple[int, int]:
    """(sent, failed) for every address in the local copy."""
    if not Path(path).exists():
        return 0, 0
    with closing(sqlite3.connect(path)) as conn:
        emails = [row[0] for row in conn.execute("SELECT email FROM waitlist ORDER BY joined_at")]
    sent = failed = 0
    for email in emails:
        try:
            client.join_waitlist(email, "local copy")
            sent += 1
        except AuthError:
            failed += 1
    return sent, failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.waitlist_sync", description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=None, help="the data folder holding waitlist.db")
    args = parser.parse_args(argv)
    config = load_auth_config({**os.environ, "GAMBIT_AUTH_ENABLED": "1"})
    if config is None:
        print("Set SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY and GAMBIT_FLASK_SECRET_KEY first.", file=sys.stderr)
        return 2
    folder = args.data or default_db_path().parent
    sent, failed = sync(folder / "waitlist.db", AuthClient(config))
    print(f"Sent {sent} address(es) to the Supabase waitlist; {failed} could not be sent.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
