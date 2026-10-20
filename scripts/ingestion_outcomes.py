"""Print the intervention table for docs/accuracy/ingestion-hardening.md (2026-10-19).

    python scripts/ingestion_outcomes.py

Runs every file in tests/ingestion_outcome_cases.py through the real upload route in a throwaway app (temporary databases, fake
sign-in, auto-save on, no AI key) and prints a Markdown table: what each file is, what was expected and what happened. Nothing is
sent anywhere and no real database is touched."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("AI", "BOOKS", "SALES", "SESSIONS", "CHAT", "BALANCE", "DOCUMENTS", "SOURCES"):
            os.environ[f"GAMBIT_{name}_DB_PATH"] = str(Path(tmp) / f"{name.lower()}.db")
        from ingestion_outcome_cases import CASES, run
        from test_financial_upload_web import FinEnv

        print("| Group | File | Expected | Outcome |")
        print("|---|---|---|---|")
        wrong = 0
        for index, (group, label, filename, make, expected) in enumerate(CASES):
            folder = Path(tmp) / f"case{index}"
            folder.mkdir()
            env = FinEnv(folder, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})
            client = env.signed_in("owner@test.co")
            outcome, _where = run(env, client, filename, make())
            wrong += outcome != expected
            print(f"| {group} | {label} | {expected} | {outcome}{'' if outcome == expected else '  **(differs)**'} |")
        print(f"\n{len(CASES) - wrong} of {len(CASES)} as expected.")
        return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
