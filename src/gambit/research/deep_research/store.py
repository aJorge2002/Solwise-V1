"""Owner-scoped storage for Deep Research reports (JSON files beside the database).

Mirrors ``research.store``: one file per report, strict ids (no path escape), a size cap, a schema
stamp and atomic writes (``research.store.atomic_write_text``). The difference is access: every
report records its ``owner_id``, and every read takes the requesting owner and returns nothing for
anyone else, so a report is never exposed by knowing or guessing its id. No database schema is
changed.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gambit.research.store import atomic_write_text

SCHEMA = "gambit.deep_research_report.v1"
_REPORT_ID = re.compile(r"^[a-f0-9]{32}$")
_MAX_REPORT_BYTES = 2_000_000
_REQUIRED = ("schema", "report_id", "owner_id", "company", "question", "status", "sources", "observations",
             "hypotheses", "gaps", "usage", "created_at")


def deep_research_dir_for(db_path: str | os.PathLike[str]) -> Path:
    return Path(db_path).parent / "deep_research"


def _path(report_id: str, directory: str | os.PathLike[str]) -> Path | None:
    if not isinstance(report_id, str) or not _REPORT_ID.fullmatch(report_id):
        return None
    return Path(directory) / f"{report_id}.json"


def _valid(data: Any) -> bool:
    return (isinstance(data, dict) and data.get("schema") == SCHEMA and all(k in data for k in _REQUIRED)
            and isinstance(data.get("owner_id"), str) and bool(data["owner_id"]))


def save_report(report: dict[str, Any], directory: str | os.PathLike[str]) -> Path:
    if not _valid(report):
        raise ValueError("Refusing to save an incomplete Deep Research report.")
    path = _path(report["report_id"], directory)
    if path is None:
        raise ValueError("Unsafe report id.")
    text = json.dumps(report, ensure_ascii=False, indent=1)
    if len(text.encode("utf-8")) > _MAX_REPORT_BYTES:
        raise ValueError("The report is larger than the storage limit.")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, text)
    return path


def _read(path: Path) -> dict[str, Any] | None:
    try:
        if not path.exists() or path.stat().st_size > _MAX_REPORT_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if _valid(data) else None


def load_for_owner(report_id: str, owner_id: str, directory: str | os.PathLike[str]) -> dict[str, Any] | None:
    """The report, only if it exists, is intact and belongs to ``owner_id``; otherwise None."""
    path = _path(report_id, directory)
    if path is None or not owner_id:
        return None
    data = _read(path)
    if data is None or data["owner_id"] != owner_id or data["report_id"] != report_id:
        return None
    return data


def list_for_owner(owner_id: str, directory: str | os.PathLike[str], limit: int = 50) -> list[dict[str, Any]]:
    """The owner's reports, newest first (summary fields only)."""
    folder = Path(directory)
    if not owner_id or not folder.exists():
        return []
    reports = []
    for path in folder.glob("*.json"):
        data = _read(path)
        if data and data["owner_id"] == owner_id and _path(data["report_id"], folder) == path:
            reports.append({k: data[k] for k in ("report_id", "company", "question", "status", "created_at")})
    reports.sort(key=lambda r: r["created_at"], reverse=True)
    return reports[:limit]


def find_recent(owner_id: str, business_id: str, question_key: str, directory: str | os.PathLike[str],
                max_age_hours: float, now: datetime) -> dict[str, Any] | None:
    """A completed report by the same owner, for the same company and question, young enough to reuse."""
    folder = Path(directory)
    if not owner_id or not folder.exists():
        return None
    best = None
    for path in folder.glob("*.json"):
        data = _read(path)
        if (not data or data["owner_id"] != owner_id or data["status"] != "completed"
                or data["company"].get("business_id") != business_id or data.get("question_key") != question_key):
            continue
        try:
            created = datetime.fromisoformat(data["created_at"])
        except ValueError:
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if (now - created).total_seconds() <= max_age_hours * 3600 and (best is None or data["created_at"] > best["created_at"]):
            best = data
    return best
