"""Gambit financial intelligence engine (Phase 3): offline, deterministic, evidence-linked.

Pipeline: CSV bytes -> bounded reader -> exact normalisation -> validation -> exact
reconciliation -> deterministic metrics -> evidence-linked findings -> versioned JSON report.

Nothing here touches Flask, a database, the network or an AI model. See ``README.md`` in this
folder for the CSV contract, the issue codes and how to run the offline demonstration.
"""

from gambit.books.report import Analysis, analyze_csv, analyze_to_report, build_report, to_json

__all__ = ["Analysis", "analyze_csv", "analyze_to_report", "build_report", "to_json"]
