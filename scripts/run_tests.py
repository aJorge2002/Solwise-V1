"""Run the whole test suite in N parallel shards, balanced by measured time (standard library only, no pytest-xdist).

    python scripts/run_tests.py [N] [--record] [--out DIR]

Each shard is one pytest process with its own --basetemp; every test still runs exactly once. Files are assigned to
shards by their recorded run time (``tests/durations.json``), longest first, each to the shard with the least time so
far, so all shards finish together. Files with no recorded time use their size as a stand-in. ``--record`` rewrites
``tests/durations.json`` from this run's JUnit timings (do it after adding or speeding up tests).

2026-12-09: replaces the size-only splitter kept outside the repo, whose shards ran 5 to 12 minutes on one suite."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DURATIONS = ROOT / "tests" / "durations.json"
BYTES_PER_SECOND = 4_000   # rough stand-in for a file with no recorded time


def plan(files: list[Path], shards: int, known: dict[str, float]) -> list[list[Path]]:
    cost = {f: known.get(f.name, f.stat().st_size / BYTES_PER_SECOND) for f in files}
    groups: list[list[Path]] = [[] for _ in range(shards)]
    load = [0.0] * shards
    for f in sorted(files, key=lambda p: cost[p], reverse=True):
        k = load.index(min(load))
        groups[k].append(f)
        load[k] += cost[f]
    return groups


def file_times(xml: Path) -> Counter[str]:
    times: Counter[str] = Counter()
    if not xml.exists():
        return times
    for case in ET.parse(xml).getroot().iter("testcase"):
        module = str(case.get("classname") or "").split(".")[-1].split("::")[0]
        if module.startswith("test_"):
            times[module + ".py"] += float(case.get("time") or 0)
    return times


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("shards", nargs="?", type=int, default=6)
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    out = Path(args.out).resolve() if args.out else Path(tempfile.mkdtemp(prefix="solwise-tests-"))
    out.mkdir(parents=True, exist_ok=True)
    known = json.loads(DURATIONS.read_text(encoding="utf-8")) if DURATIONS.exists() else {}
    files = sorted((ROOT / "tests").glob("test_*.py"))
    groups = plan(files, args.shards, known)
    started = time.time()
    procs = []
    for k, group in enumerate(groups):
        log = open(out / f"shard{k}.txt", "w", encoding="utf-8")
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
               f"--basetemp={out / f'tmp{k}'}", f"--junitxml={out / f'shard{k}.xml'}", *map(str, group)]
        procs.append((k, subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT), log))
    failed = False
    totals = Counter()
    measured: Counter[str] = Counter()
    for k, proc, log in procs:
        code = proc.wait()
        log.close()
        last = (out / f"shard{k}.txt").read_text(encoding="utf-8").strip().splitlines()[-1:] or [""]
        print(f"shard {k}: exit {code}: {last[0]}")
        for n, word in re.findall(r"(\d+) (passed|failed|skipped|errors?)", last[0]):
            totals["errors" if word.startswith("error") else word] += int(n)
        measured.update(file_times(out / f"shard{k}.xml"))
        failed = failed or code != 0
    print(f"total: {totals['passed']} passed, {totals['failed']} failed, {totals['skipped']} skipped, "
          f"{totals['errors']} errors in {time.time() - started:.0f}s (logs in {out})")
    if args.record and measured:
        merged = {**known, **{name: round(secs, 2) for name, secs in measured.items()}}
        DURATIONS.write_text(json.dumps(dict(sorted(merged.items())), indent=0) + "\n", encoding="utf-8")
        print(f"recorded {len(measured)} file times in {DURATIONS.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
