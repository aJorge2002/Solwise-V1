"""The "Just added" list on the Overview (2026-10-20 redesign): what happened to each file of the owner's latest upload.

One summary per owner, in the signed session cookie, replaced by the next upload and forgotten after SUMMARY_SECONDS. It
holds only what the upload route already knew: the file name, the saved report's address, the held upload's id (a file
that needs an answer) and, for a refused file, the plain-words reason. Everything else on a row (the detected type, the
reporting period, whether a held file still waits) is looked up when the Overview is drawn, so a row never goes stale."""

from __future__ import annotations

import time
from collections.abc import Callable, MutableMapping, Sequence
from typing import Any
from urllib.parse import urlsplit

KEY = "upload_summary"
SUMMARY_SECONDS = 30 * 60
MAX_ROWS = 12
MAX_NAME = 80
MAX_MESSAGE = 240
KIND_NAMES = {"pl": "Profit and loss", "sales": "Sales", "balance": "Balance sheet", "pdf": "PDF", "pipeline": "Sales pipeline",
              "targets": "Targets and commission", "cashflow": "Cash flow", "stock": "Stock report",
              "receivables": "Receivables aging", "payables": "Payables aging"}


def _clip(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def remember(session: MutableMapping[str, Any], owner: str, *, saved: Sequence[dict[str, str]] = (), held: Sequence[str] = (),
             refused: Sequence[dict[str, str]] = (), batch_id: str | None = None, clock: Callable[[], float] = time.time) -> None:
    """Start a new summary for this upload (any earlier one is replaced)."""
    session[KEY] = {
        "owner": owner, "at": int(clock()), "batch": batch_id,
        "saved": [{"name": _clip(r.get("name"), MAX_NAME), "url": str(r.get("url") or "")} for r in saved][:MAX_ROWS],
        "held": [str(i) for i in held][:MAX_ROWS],
        "refused": [{"name": _clip(r.get("name"), MAX_NAME), "title": _clip(r.get("title"), MAX_NAME),
                     "message": _clip(r.get("message"), MAX_MESSAGE)} for r in refused][:MAX_ROWS],
    }


def current(session: MutableMapping[str, Any], owner: str, clock: Callable[[], float] = time.time) -> dict[str, Any] | None:
    summary = session.get(KEY)
    if not isinstance(summary, dict) or summary.get("owner") != owner:
        return None
    if int(clock()) - int(summary.get("at") or 0) > SUMMARY_SECONDS:
        session.pop(KEY, None)
        return None
    return summary


def in_flow(session: MutableMapping[str, Any], owner: str, upload_id: str) -> bool:
    """Whether this held file came from the Add reports panel (so answering it returns to the Overview)."""
    summary = current(session, owner)
    return bool(summary and upload_id in summary.get("held", []))


def mark_saved(session: MutableMapping[str, Any], owner: str, upload_id: str, name: str, url: str) -> None:
    """A file that needed an answer is now saved: it moves from waiting to saved, in the same place in the list."""
    summary = current(session, owner)
    if summary is None:
        return
    summary["held"] = [i for i in summary.get("held", []) if i != upload_id]
    summary["saved"] = (summary.get("saved", []) + [{"name": _clip(name, MAX_NAME), "url": url}])[:MAX_ROWS]
    session[KEY] = summary


def dismiss(session: MutableMapping[str, Any]) -> None:
    session.pop(KEY, None)


def _path(url: str) -> str:
    return urlsplit(url).path


def rows(summary: dict[str, Any] | None, *, files: Sequence[Any], held_get: Callable[[str], Any],
         check_url: Callable[[str], str]) -> list[dict[str, str]]:
    """One row per file: name, detected type, reporting period, status (ready | attention | failed), what to do next.
    ``files`` are the Home file rows (web/home_page.FileRow), matched to a saved report by its address."""
    if not summary:
        return []
    by_path = {_path(f.url): f for f in files}
    out: list[dict[str, str]] = []
    for saved in summary.get("saved", []):
        row = by_path.get(_path(saved.get("url", "")))
        if row is None:
            continue   # deleted since, or not this owner's: nothing to show
        ok = row.tone == "good"
        out.append({"name": saved.get("name") or row.title, "kind": row.kind, "period": row.period or "Not stated in the file",
                    "status": "ready" if ok else "attention", "status_text": "Ready" if ok else row.status,
                    "detail": "" if ok else "Saved. Some figures could not be calculated; the report says which.",
                    "action": "Open report", "url": row.url})
    for upload_id in summary.get("held", []):
        record = held_get(upload_id)
        if record is None:
            continue   # saved, deleted or expired since: the Reports list has the truth
        out.append({"name": record.filename or "Your file", "kind": KIND_NAMES.get(record.kind, "Not sure yet"), "period": "",
                    "status": "attention", "status_text": "Needs your attention",
                    "detail": "Solwise needs one or more answers before it can save this report. It is kept for 15 minutes.",
                    "action": "Answer and save", "url": check_url(upload_id)})
    for refused in summary.get("refused", []):
        out.append({"name": refused.get("name") or "A file", "kind": "Not read", "period": "", "status": "failed",
                    "status_text": "Not accepted", "title": refused.get("title") or "", "detail": refused.get("message") or "",
                    "action": "Add a different file", "url": "#add-reports"})
    return out
