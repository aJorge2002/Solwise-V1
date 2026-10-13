"""Where research reports are kept, and how to read one back.

The SQLite schema is not used for research. Each business gets one small JSON file in a
``research`` folder next to the live database (the per-user app-data folder, never inside the
repository). A report keeps what the pages showed (``observed_signals``) apart from what the AI
suggested (``hypotheses`` and the questions), and always says it is preliminary and unverified.

Files are written atomically (a temporary file in the same folder, then a rename), the business
id must match a strict pattern so it cannot point outside the folder, and a file that is
corrupt or from a different report version is reported, never half-used.

For other parts of gambit. (a future SmartMatch step, for example) the entry point is::

    from gambit.research import get_research_report
    report = get_research_report(business_id, directory)   # dict, or None if never researched

No AI request is ever made when a report is read.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

REPORT_VERSION = 1
SCHEMA = "gambit.research_report.v1"
_BUSINESS_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_MAX_REPORT_BYTES = 1_000_000
_REQUIRED_KEYS = (
    "report_version",
    "schema",
    "business_id",
    "business_name",
    "researched_at",
    "model_id",
    "prompt_version",
    "cache_key",
    "source_pages",
    "observed_signals",
    "hypotheses",
    "suggested_service_categories",
    "verification_questions",
    "unknowns",
    "overall_research_status",
    "provenance",
)
_LIST_KEYS = (
    "source_pages",
    "observed_signals",
    "hypotheses",
    "suggested_service_categories",
    "verification_questions",
    "unknowns",
)


class ReportError(Exception):
    """A stored report is unusable (corrupt, wrong version) or an id is unsafe."""


def research_dir_for(db_path: str | os.PathLike[str]) -> Path:
    """The research folder that sits beside a database file."""
    return Path(db_path).parent / "research"


def report_path(business_id: str, directory: str | os.PathLike[str]) -> Path:
    if not isinstance(business_id, str) or not _BUSINESS_ID.fullmatch(business_id):
        raise ReportError("That business id is not valid for a research report.")
    return Path(directory) / f"{business_id}.json"


def validate_report(report: Any, business_id: str | None = None) -> dict[str, Any]:
    """Raise ReportError unless ``report`` has the structure this version writes."""
    if not isinstance(report, dict):
        raise ReportError("The research report is not a JSON object.")
    if report.get("report_version") != REPORT_VERSION or report.get("schema") != SCHEMA:
        raise ReportError("The research report is from a different version of Solwise")
    missing = [key for key in _REQUIRED_KEYS if key not in report]
    if missing:
        raise ReportError(f"The research report is missing: {', '.join(missing)}.")
    if any(not isinstance(report[key], list) for key in _LIST_KEYS):
        raise ReportError("The research report has a malformed section.")
    if not isinstance(report["provenance"], dict) or report["provenance"].get("verified_by_gambit") is not False:
        raise ReportError("The research report's provenance is missing or invalid.")
    if business_id is not None and report["business_id"] != business_id:
        raise ReportError("The research report belongs to a different business.")
    return report


def save_report(report: dict[str, Any], directory: str | os.PathLike[str]) -> Path:
    """Validate and write a report atomically. Overwrites the business's previous report."""
    validate_report(report)
    path = report_path(report["business_id"], directory)
    payload = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    if len(payload.encode("utf-8")) > _MAX_REPORT_BYTES:
        raise ReportError("The research report is too large to store.")
    atomic_write_text(path, payload)
    return path


def atomic_write_text(path: Path, payload: str) -> None:
    """Write a file so readers never see half of it: temp file in the same folder, then rename."""
    folder = path.parent
    folder.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".tmp-research-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def load_report(business_id: str, directory: str | os.PathLike[str]) -> dict[str, Any] | None:
    """The stored report for a business, or None if it has never been researched.

    Raises ReportError if a file exists but cannot be used.
    """
    path = report_path(business_id, directory)
    try:
        if path.stat().st_size > _MAX_REPORT_BYTES:
            raise ReportError("The research report file is unexpectedly large.")
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise ReportError("The research report file could not be read.") from None
    return validate_report(data, business_id)


def has_report(business_id: str, directory: str | os.PathLike[str]) -> bool:
    try:
        return report_path(business_id, directory).is_file()
    except ReportError:
        return False


def get_research_report(business_id: str, directory: str | os.PathLike[str]) -> dict[str, Any] | None:
    """Public read-only interface: the validated report for a business, or None.

    The result separates ``observed_signals`` (what the pages showed) from ``hypotheses`` (AI
    suggestions, each with verbatim evidence) and ``unknowns``. ``suggested_service_categories``
    lists the consulting categories those hypotheses relate to. Everything is preliminary and
    unverified. Reading never contacts the AI or any website. Raises ReportError for a corrupt
    file.
    """
    return load_report(business_id, directory)
