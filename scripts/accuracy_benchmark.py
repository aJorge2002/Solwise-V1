"""Run the accuracy benchmark and write its results to docs/accuracy/ (results.json, results.md).

    python scripts/accuracy_benchmark.py
    python scripts/accuracy_benchmark.py --auto   # every case with zero-input auto-save on; results go to a temporary folder

Offline: synthetic files, fake sign-in, a scripted model, temporary databases. No provider is reached and nothing is spent.
Exit code 0 only when every case passes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "accuracy"


def main(argv: list[str] | None = None) -> int:
    auto = "--auto" in (sys.argv[1:] if argv is None else argv)
    out = Path(tempfile.mkdtemp(prefix="accuracy-auto-")) if auto else OUT   # the committed results stay the default run's
    env = {**os.environ, "GAMBIT_ACCURACY_REPORT": str(out), "GAMBIT_ACCURACY_AUTO": "1" if auto else "0"}
    env.pop("GAMBIT_AUTH_ENABLED", None)
    code = subprocess.call([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_accuracy_benchmark.py"],
                           cwd=ROOT, env=env)
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    outcomes = Counter(r["outcome"] for r in results)
    failed = [r["id"] for r in results if not r["pass"]]
    print(f"\n{len(results)} cases: {len(results) - len(failed)} passed, {len(failed)} failed {failed or ''}")
    print("outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(outcomes.items())))
    print(f"keyed figures compared: {sum(r['figures_checked'] for r in results)}")
    if auto:
        direct = [r["id"] for r in results if r.get("direct")]
        print(f"auto-save on: {len(direct)} cases went straight to their report {direct or ''}")
    print(f"results: {out / 'results.md'}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
