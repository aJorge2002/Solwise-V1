"""Run the pytest suite in N parallel shards with the standard library only (no pytest-xdist).

Usage, from the repo or worktree root:
    python "C:\\Users\\ajorg\\Solwise V4\\.agents\\tasks\\solwise-ui-revamp\\run_shards.py" OUT_DIR [N]

Splits tests/test_*.py into N groups by file size (a rough stand-in for run time), runs one pytest per group at once,
each with its own --basetemp, writes shardK.txt into OUT_DIR, prints each group's last line and the totals, and exits 1
when any group fails. Every test still runs exactly once."""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    out.mkdir(parents=True, exist_ok=True)
    files = sorted(Path("tests").glob("test_*.py"), key=lambda p: p.stat().st_size, reverse=True)
    groups: list[list[Path]] = [[] for _ in range(count)]
    sizes = [0] * count
    for f in files:   # greedy: the biggest file goes to the lightest group
        k = sizes.index(min(sizes))
        groups[k].append(f)
        sizes[k] += f.stat().st_size
    started = time.time()
    procs = []
    for k, group in enumerate(groups):
        log = open(out / f"shard{k}.txt", "w", encoding="utf-8")
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
               f"--basetemp={out / f'tmp{k}'}", *map(str, group)]
        procs.append((k, subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT), log))
    failed = False
    totals = {"passed": 0, "failed": 0, "skipped": 0, "error": 0, "errors": 0}
    for k, proc, log in procs:
        code = proc.wait()
        log.close()
        last = (out / f"shard{k}.txt").read_text(encoding="utf-8").strip().splitlines()[-1:] or [""]
        print(f"shard {k}: exit {code}: {last[0]}")
        for n, word in re.findall(r"(\d+) (passed|failed|skipped|errors?)", last[0]):
            totals[word] += int(n)
        failed = failed or code != 0
    print(f"total: {totals['passed']} passed, {totals['failed']} failed, {totals['skipped']} skipped, "
          f"{totals['error'] + totals['errors']} errors in {time.time() - started:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
