"""Solwise engineering benchmark (2026-12-08). Reproducible, free, offline.

    python scripts/benchmark.py [--label TEXT] [--no-record]

Runs the critical acceptance groups below (existing end-to-end and failure tests, fakes only: no network, no keys, no
paid calls), measures pass rate and wall time per group, adds simple code-health numbers, and appends one JSON line to
``docs/benchmarks/history.jsonl`` with the git commit, so later runs compare against earlier ones instead of starting
over. Live AI quality and cost are NOT measured here (they cost money): record those from
``docs/audit/2026-12-08-outreach-focus/eval/eval_runs.py`` runs in ``docs/benchmarks/live_evals.jsonl`` by hand, with the
sample size.

A group's definition (its test files) is part of the benchmark: change it only with a note in history, never to make a
failing group pass."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "docs" / "benchmarks" / "history.jsonl"

GROUPS: dict[str, tuple[str, list[str]]] = {
    "A_business_intelligence": ("Upload -> validate -> analytics -> grounded explanation and chat", [
        "test_upload_flow_e2e.py", "test_v1_owner_files_end_to_end.py", "test_m3_2d_end_to_end.py",
        "test_accuracy_benchmark.py", "test_insights_interpret.py", "test_chat_validate.py"]),
    "B_customer_acquisition": ("Context -> find -> qualify -> research -> draft -> send -> follow up -> won to CRM", [
        "test_outreach_web.py", "test_outreach_pro_run.py", "test_outreach_pro_web.py", "test_leads_pipeline.py",
        "test_client_journey.py", "test_outreach_sending.py", "test_outreach_followups.py",
        "test_outreach_depth_fixes.py", "test_outreach_research_cache.py", "test_outreach_crm_link.py"]),
    "C_business_improvement": ("Analysis -> plan -> actions -> results available later", [
        "test_workspace.py", "test_plan_builder.py", "test_value_lift.py", "test_monthly_results.py", "test_results.py"]),
    "D_failure_recovery": ("Provider/model/database failures recover, preserve data, say what happened", [
        "test_outreach_runs.py", "test_messaging_outbox.py", "test_phase2_crm_race.py", "test_backup.py",
        "test_healthz.py", "test_error_alerts.py", "test_ai_ledger.py"]),
    "S_security_isolation": ("Sign-in, tenant isolation, paid endpoints, headers", [
        "test_security_access.py", "test_crm_access.py", "test_launch_isolation.py", "test_books_isolation.py",
        "test_paid_endpoints_closed.py", "test_security_headers.py", "test_research_report_access.py", "test_auth.py",
        # 2026-12-08: webhook and payment trust boundaries added after the full suite caught regressions these groups missed
        "test_phase2_messaging_inbound.py", "test_messaging_checkpoint.py", "test_phase2_capture_money.py",
        "test_review_4_8.py"]),
}


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def run_group(files: list[str]) -> dict[str, object]:
    present = [f for f in files if (ROOT / "tests" / f).exists()]
    missing = [f for f in files if f not in present]
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "r.xml"
        started = time.perf_counter()
        subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}",
                        *[f"tests/{f}" for f in present]], cwd=ROOT, capture_output=True, text=True)
        secs = time.perf_counter() - started
        tests = failures = errors = skipped = 0
        failed: list[str] = []
        if xml.exists():
            for case in ET.parse(xml).getroot().iter("testcase"):
                tests += 1
                if case.find("failure") is not None or case.find("error") is not None:
                    failures += 1
                    failed.append(f"{case.get('classname', '')}::{case.get('name', '')}")
                elif case.find("skipped") is not None:
                    skipped += 1
    passed = tests - failures - skipped
    return {"tests": tests, "passed": passed, "failed": failures, "skipped": skipped,
            "pass_rate": round(passed / (tests - skipped), 4) if tests - skipped else None,
            "seconds": round(secs, 1), "failed_tests": failed[:20], "missing_files": missing}


def code_health() -> dict[str, object]:
    src = list((ROOT / "src" / "gambit").rglob("*.py"))
    lines = sum(len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in src)
    big = sorted(((len(p.read_text(encoding="utf-8", errors="replace").splitlines()), p) for p in src), reverse=True)[:3]
    deps = re.search(r"dependencies\s*=\s*\[(.*?)\]", (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.S)
    return {"python_files": len(src), "python_lines": lines,
            "largest_modules": [f"{p.relative_to(ROOT / 'src').as_posix()}:{n}" for n, p in big],
            "runtime_dependencies": len(re.findall(r'"[^"]+"', deps.group(1))) if deps else None,
            "test_files": len(list((ROOT / "tests").glob("test_*.py")))}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="")
    ap.add_argument("--no-record", action="store_true")
    args = ap.parse_args()
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "commit": _git("rev-parse", "--short", "HEAD"),
              "dirty": bool(_git("status", "--porcelain", "--", "src", "tests")), "label": args.label,
              "python": sys.version.split()[0], "groups": {}, "code": code_health()}
    for name, (what, files) in GROUPS.items():
        result = run_group(files)
        result["what"] = what
        record["groups"][name] = result
        print(f"{name:26} {result['passed']}/{result['tests'] - result['skipped']} passed "
              f"({result['skipped']} skipped) in {result['seconds']}s" + (f"  MISSING {result['missing_files']}" if result['missing_files'] else ""))
        for t in result["failed_tests"]:
            print(f"    FAILED {t}")
    total = sum(g["tests"] - g["skipped"] for g in record["groups"].values())
    ok = sum(g["passed"] for g in record["groups"].values())
    record["critical_pass_rate"] = round(ok / total, 4) if total else None
    print(f"critical acceptance: {ok}/{total}  code: {record['code']}")
    if not args.no_record:
        HISTORY.parent.mkdir(parents=True, exist_ok=True)
        with HISTORY.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        print(f"recorded in {HISTORY.relative_to(ROOT)}")
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
