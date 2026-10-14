"""Run the accuracy benchmark and write its results to docs/accuracy/ (results.json, results.md).

    python scripts/accuracy_benchmark.py

Offline: synthetic files, fake sign-in, a scripted model, temporary databases. No provider is reached and nothing is spent.
Exit code 0 only when every case passes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "accuracy"


def main() -> int:
    env = {**os.environ, "GAMBIT_ACCURACY_REPORT": str(OUT)}
    env.pop("GAMBIT_AUTH_ENABLED", None)
    code = subprocess.call([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_accuracy_benchmark.py"],
                           cwd=ROOT, env=env)
    results = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
    outcomes = Counter(r["outcome"] for r in results)
    failed = [r["id"] for r in results if not r["pass"]]
    print(f"\n{len(results)} cases: {len(results) - len(failed)} passed, {len(failed)} failed {failed or ''}")
    print("outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(outcomes.items())))
    print(f"keyed figures compared: {sum(r['figures_checked'] for r in results)}")
    print(f"results: {OUT / 'results.md'}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
