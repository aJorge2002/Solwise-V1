"""Offline demonstration of the financial engine.

Run from the repository root (src layout):

    $env:PYTHONPATH = "src"        # PowerShell;  PYTHONPATH=src on other shells
    python -m gambit.books.demo
    python -m gambit.books.demo path\\to\\statement.csv --json-out report.json --fixed-time

With no file it analyses the bundled synthetic two-period statement. It needs no server, database,
API key, AI model or internet connection, and writes a file only when ``--json-out`` is given.
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

from gambit.books.csv_reader import Limits
from gambit.books.findings import percent_text
from gambit.books.metrics import trace_lines
from gambit.books.report import Analysis, analyze_csv, build_report, to_json

SAMPLE_CSV = Path(__file__).parent.joinpath("samples", "two_period_pnl.csv")
FIXED_TIME = "2025-01-01T00:00:00+00:00"
_MAX_REASON = 110


def _value_text(metric: dict[str, object]) -> str:
    status, value = metric["status"], metric["value"]
    if status != "ok":
        reason = str(metric["reason"] or "")
        reason = reason if len(reason) <= _MAX_REASON else reason[: _MAX_REASON - 3] + "..."
        return f"[{status}] {reason}"
    if metric["value_kind"] == "money":
        return f"{metric['unit']} {value}"
    if metric["value_kind"] == "ratio":
        return f"{value}  ({percent_text(Decimal(str(value)))})"
    return "yes" if value else "no"


def render_summary(analysis: Analysis, report: dict[str, object], source_name: str) -> str:
    out: list[str] = []
    add = out.append
    summary = report["validation_summary"]
    add("Solwise financial engine demo (offline: no network, database or AI)")
    add(f"Input: {source_name} ({report['provenance_summary']['source']['record_count']} data rows, "
        f"sha256 {analysis.source_sha256[:12]})")
    snapshot = report["snapshot"]
    add(f"Result: {str(report['result_status']).upper()}"
        + (f"   Snapshot: {snapshot['snapshot_id']} ({snapshot['validation_state']})" if snapshot else ""))
    add(f"Validation: {summary['errors']} error(s), {summary['warnings']} warning(s), "
        f"{summary['info']} info")
    for issue in summary["issues"]:
        where = f" at {issue['source_ref']}" if issue["source_ref"] else ""
        flags = []
        if issue["blocks_confirmation"]:
            flags.append("blocks confirmation")
        if issue["blocks_calculation"]:
            flags.append("blocks calculation")
        tail = f" [{', '.join(flags)}]" if flags else ""
        add(f"  - {issue['severity']} {issue['error_code']}{where}{tail}: {issue['explanation']}")

    metrics = report["metrics"]
    for period in report["reporting_periods"]:
        add("")
        add(f"Period {period['label']} ({period['period_type']}, basis {period['accounting_basis']}): "
            f"{period['status']}")
        for metric in metrics:
            if (metric["period_id"] == period["period_id"] and metric["comparison_period_id"] is None
                    and metric["subject"] is None and not metric["formula_id"].startswith("reconciliation")):
                add(f"    {metric['label']:<32} {_value_text(metric)}")
    pairs = {(m["comparison_period_id"], m["period_id"]) for m in metrics if m["comparison_period_id"]}
    for earlier, later in sorted(pairs):
        add("")
        add(f"Comparison {earlier} -> {later}")
        for metric in metrics:
            if metric["comparison_period_id"] == earlier and metric["period_id"] == later:
                subject = f" - {metric['subject']}" if metric["subject"] else ""
                add(f"    {metric['label'] + subject:<48} {_value_text(metric)}")

    add("")
    add("Findings")
    for finding in report["findings"]:
        add(f"  {finding['id']} [{finding['classification']}, {finding['status']}] {finding['text']}")
        add(f"      evidence: {len([r for r in finding['evidence_refs'] if r.startswith('line:')])} "
            "source line(s)")
    add("")
    add("Missing information")
    if report["missing_information"]:
        for entry in report["missing_information"]:
            add(f"  - {entry['period_id']}: {entry['label']}: {entry['reason']}")
    else:
        add("  (none)")

    snapshot_obj = analysis.snapshot
    if snapshot_obj is not None:
        by_id = {m.metric_id: m for m in analysis.metrics}
        lines = {line.line_id: line for line in snapshot_obj.lines}
        add("")
        add("Evidence trail (net profit)")
        for metric in analysis.metrics:
            if metric.formula_id.startswith("net_profit") and metric.status.value == "ok":
                traced = sorted(trace_lines(metric.metric_id, by_id))
                add(f"  {metric.metric_id} = {metric.value.format()} from {len(traced)} source rows:")
                for line_id in traced:
                    line = lines[line_id]
                    amount = line.amount.format() if line.amount else "blank"
                    add(f"      {line.source_ref}: {line.account_label} [{line.category}] {amount}")
    add("")
    for sentence in report["explanation"]:
        add(sentence)
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.books.demo", description=__doc__.split("\n")[0])
    parser.add_argument("csv_path", nargs="?", type=Path, help="CSV statement (default: bundled sample)")
    parser.add_argument("--business", default="Sample Co (synthetic data)")
    parser.add_argument("--json-out", type=Path, help="write the JSON report to this file")
    parser.add_argument("--print-json", action="store_true", help="print the full JSON report")
    parser.add_argument("--fixed-time", action="store_true",
                        help="use a fixed generated_at so the JSON is byte-for-byte reproducible")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    path = args.csv_path or SAMPLE_CSV
    limits = Limits()
    try:
        with open(path, "rb") as handle:
            data = handle.read(limits.max_bytes + 1)  # one extra byte lets the reader report "too large"
    except OSError as exc:
        print(f"Could not read {path.name}: {exc.strerror}", file=sys.stderr)
        return 2

    analysis = analyze_csv(data, limits)
    report = build_report(
        analysis, business_label=args.business, generated_at=FIXED_TIME if args.fixed_time else None
    )
    if args.print_json:
        sys.stdout.write(to_json(report))
    else:
        sys.stdout.write(render_summary(analysis, report, path.name))
    if args.json_out:
        # Bytes, not text mode, so the file is identical on every platform (no CRLF translation).
        args.json_out.write_bytes(to_json(report).encode("utf-8"))
        print(f"JSON report written to {args.json_out}", file=sys.stderr)
    return 0 if analysis.result_status.value != "blocked" else 1


if __name__ == "__main__":
    raise SystemExit(main())
