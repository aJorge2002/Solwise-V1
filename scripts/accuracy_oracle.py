"""The long accuracy run: thousands of generated files, every figure recounted independently (tests/analytics_oracle.py).

    python scripts/accuracy_oracle.py                    # 6 processes, about a minute
    python scripts/accuracy_oracle.py --cases 50 --seed 7 --show 3

Offline and in memory: no database, account, network or AI. Prints the figures checked and wrong per family, and the rate that
can honestly be claimed (95% confidence, exact binomial bound). Exit code 0 only when every figure agrees."""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]


def work(job: tuple[int, int]):
    from analytics_oracle import run
    return run(*job)


def at_least(right: int, total: int) -> float:
    """The lower 95% confidence bound on the share of figures that are right (Clopper-Pearson, one-sided)."""
    wrong = total - right
    lo, hi = 0.0, 1.0
    for _ in range(100):   # the error rate at which seeing this few wrong has a 5% chance
        rate = (lo + hi) / 2
        term = total * math.log1p(-rate) if rate < 1 else -math.inf
        chance = math.exp(term)
        for k in range(1, wrong + 1):
            if rate in (0.0, 1.0):
                break
            term += math.log((total - k + 1) / k) + math.log(rate) - math.log1p(-rate)
            chance += math.exp(term)
        lo, hi = (rate, hi) if chance > 0.05 else (lo, rate)
    return 1 - hi


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=int, default=150, help="files of each family per process")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--show", type=int, default=1, help="examples printed for each kind of wrong figure")
    args = ap.parse_args()
    started = time.time()
    with ProcessPoolExecutor(args.jobs) as pool:
        parts = list(pool.map(work, [(args.seed * 1000 + j, args.cases) for j in range(args.jobs)]))
    total, wrong = Counter(), []
    for part in parts:
        total.update(part.total)
        wrong += part.wrong
    bad = Counter(w[0] for w in wrong)
    for family in sorted(total):
        print(f"{family:16} {total[family]:>8,} checked {bad[family]:>7,} wrong")
    shown: Counter = Counter()
    for family, figure, expected, got, source in wrong:
        shown[family, figure] += 1
        if shown[family, figure] <= args.show:
            print(f"\nWRONG {family} / {figure}\n  expected {expected[:300]}\n  got      {got[:300]}\n  file:\n    " + "\n    ".join(source.splitlines()[:12]))
    if wrong:
        print("\nwrong by figure: " + ", ".join(f"{f}/{g} {n}" for (f, g), n in shown.most_common()))
    checked = sum(total.values())
    print(f"\n{checked:,} figures checked, {len(wrong):,} wrong: {(checked - len(wrong)) / checked:.4%} right; "
          f"at least {at_least(checked - len(wrong), checked):.4%} with 95% confidence on files like these ({time.time() - started:.0f}s)")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
