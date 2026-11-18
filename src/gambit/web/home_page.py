"""The Home page's view-model: where the owner is, what to do next, every file in one list, and which of the six areas their files unlock.

Pure: it is given what the owner already has (saved reports, held uploads) and a function that makes links. It reads nothing, calls
nothing, and every sentence on it is fixed text written by Solwise."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from gambit.web.home_glance import date_text, month_span

KIND_NAMES = {"pl": "Profit and loss", "sales": "Sales", "balance": "Balance sheet", "pdf": "PDF", "pipeline": "Sales pipeline",
              "targets": "Targets and commission", "cashflow": "Cash flow", "stock": "Stock report", "receivables": "Receivables aging",
              "payables": "Payables aging"}
GENERIC_LABELS = {"", "Unnamed business", "Untitled analysis"}
STEPS = ("Upload", "Check", "Save", "Explore")
# Home's area keys -> the dashboard tab that shows each area (insights/dashboard.py TABS).
DASHBOARD_TABS = {"retention": "customers", "revenue": "revenue", "marketing": "marketing", "efficiency": "efficiency",
                  "demand": "busy", "pricing": "pricing"}
AREAS = (
    ("retention", "Customer retention", "Who keeps coming back and who is slipping away.", {"sales"}, set()),
    ("revenue", "Revenue", "What you earned, and how it changed.", {"pl"}, {"sales"}),
    ("marketing", "Marketing", "What you spend on marketing, against what you earn.", {"pl"}, set()),
    ("efficiency", "Operational efficiency", "How much of each sale is left after costs.", {"pl"}, set()),
    ("demand", "Demand forecasting", "Busy and quiet times in your sales.", {"sales"}, set()),
    ("pricing", "Pricing", "How price changes moved your sales and margin.", {"pl"}, {"sales"}),
)
UNLOCK = {"pl": "a profit and loss", "sales": "a sales export (one row per sale, with dates and customer names)"}


@dataclass(frozen=True, slots=True)
class FileRow:
    title: str
    kind: str
    status: str
    tone: str          # "good" | "warn"
    when: str
    detail: str
    url: str
    action: str
    period: str = ""   # the period the figures describe (never the upload or saved date)
    # 2026-10-19: deleting straight from Files & reports (POST to delete_url with delete_fields, after a confirm)
    delete_url: str = ""
    delete_fields: tuple[tuple[str, str], ...] = ()
    delete_confirm: str = ""


def _get(item: Any, key: str) -> Any:
    return item[key] if isinstance(item, dict) else getattr(item, key)


def _title(label: str | None, kind: str, when: str) -> str:
    text = (label or "").strip()
    if text.casefold() == "standard sales":   # a layout's internal name, not something the owner wrote
        text = "Sales export"
    if text in GENERIC_LABELS:
        return KIND_NAMES.get(kind, kind)   # 2026-11-17: the "Uploaded" line and the period column already tell rows apart
    return text[:1].upper() + text[1:]


def _held_rows(held: list[Any], link: Callable[..., str], seconds_left: Callable[[Any], int]) -> list[FileRow]:
    rows, seen = [], set()
    for record in sorted(held, key=lambda r: r.created_at):
        if record.batch_id:
            if record.batch_id in seen:
                continue
            seen.add(record.batch_id)
            count = sum(1 for r in held if r.batch_id == record.batch_id)
            rows.append(FileRow(f"{count} files you uploaded together" if count != 1 else (record.filename or "A file you uploaded"),
                                "Several files" if count != 1 else KIND_NAMES.get(record.kind, record.kind), "Needs review", "warn", "just now",
                                f"Held for {seconds_left(record) // 60 + 1} more minutes, then deleted", link("financial_batch", batch_id=record.batch_id), "Finish checking"))
            continue
        rows.append(FileRow(record.filename or "Your file", KIND_NAMES.get(record.kind, record.kind), "Needs review", "warn", "just now",
                            f"Held for {seconds_left(record) // 60 + 1} more minutes, then deleted", link("financial_check", upload_id=record.upload_id), "Finish checking",
                            delete_url=link("financial_check_cancel", upload_id=record.upload_id),
                            delete_confirm="Delete this file? Nothing has been saved from it yet."))
    return rows


def doc_period(kind: str, report: dict[str, Any] | None) -> str:
    """What a saved document report covers, from what its reader recorded (2026-10-24): an aging report's "as of" date, a
    cash flow's first and last period. "" when the saved report records none (shown as "Period not detected")."""
    analysis = (report or {}).get("analysis") or {}
    if kind in ("receivables", "payables") and analysis.get("as_of"):
        return f"As of {date_text(str(analysis['as_of'])[:10])}"
    if kind == "cashflow":
        months = [str(m.get("period") or "") for m in analysis.get("months") or [] if m.get("period")]
        if months:
            return months[0] if months[0] == months[-1] else f"{months[0]} to {months[-1]}"
    return ""


_CONFIRM = "Delete this report? Its figures, findings and saved answers are removed for good. This cannot be undone."
PL_STATUS = {"complete": ("Report available", "good"), "partial": ("Limited: some figures missing", "warn"),
             "blocked": ("Needs review", "warn")}


def _saved_rows(reports: list[Any], sales: list[Any], balance: list[Any], docs: list[Any], link: Callable[..., str],
                pl_periods: dict[str, str] | None = None) -> list[FileRow]:
    saved: list[tuple[str, FileRow]] = []
    for r in reports:
        when = r.created_at[:10]
        status, tone = PL_STATUS.get(getattr(r, "result_status", "complete"), ("Report available", "good"))
        saved.append((r.created_at, FileRow(_title(r.business_label, "pl", when), "Profit and loss", status, tone, date_text(when), "",
                                            link("financial_report", report_id=r.report_id), "Open report",
                                            (pl_periods or {}).get(r.report_id, ""), link("financial_delete", report_id=r.report_id),
                                            (("scope", "all"),), _CONFIRM)))
    for u in sales:
        when = u.created_at[:10]
        span = month_span(str(u.date_from)[:7], str(u.date_to)[:7])
        saved.append((u.created_at, FileRow(_title(u.layout_label, "sales", when), "Sales", "Report available", "good", date_text(when),
                                            f"{span} · {u.rows_read:,} rows", link("sales_overview", sales_id=u.upload_id), "Open report", span,
                                            link("sales_delete", sales_id=u.upload_id), (), _CONFIRM)))
    for b in balance:
        created = _get(b, "created_at")
        when = created[:10]
        saved.append((created, FileRow(_title(_get(b, "label"), "balance", when), "Balance sheet", "Report available", "good", date_text(when), "",
                                       link("financial_balance_report", report_id=_get(b, "report_id")), "Open report", "",
                                       link("financial_balance_delete", report_id=_get(b, "report_id")), (), _CONFIRM)))
    for d in docs:
        created, kind = _get(d, "created_at"), _get(d, "kind")
        when = created[:10]
        saved.append((created, FileRow(_title(_get(d, "label"), kind, when), KIND_NAMES.get(kind, kind), "Report available", "good", date_text(when), "",
                                       link("financial_document_report", doc_id=_get(d, "doc_id")), "Open report",
                                       (d.get("period", "") if isinstance(d, dict) else ""),
                                       link("financial_document_delete", doc_id=_get(d, "doc_id")), (), _CONFIRM)))
    return [row for _, row in sorted(saved, key=lambda item: item[0], reverse=True)]


def build_home(*, reports: list[Any], sales: list[Any], balance: list[Any], docs: list[Any], held: list[Any],
               link: Callable[..., str], seconds_left: Callable[[Any], int] = lambda r: 0,
               pl_periods: dict[str, str] | None = None) -> dict[str, Any]:
    pending = _held_rows(held, link, seconds_left)
    saved = _saved_rows(reports, sales, balance, docs, link, pl_periods)
    have = {kind for kind, items in (("pl", reports), ("sales", sales)) if items}
    if pending:
        step, nxt = 1, {"title": f"Finish checking {pending[0].title}", "text": "You started this file and it is waiting for you. Check how Solwise read it, then save it. "
                        + pending[0].detail + ".", "button": "Continue", "url": pending[0].url}
    elif not saved:
        step, nxt = 0, {"title": "Upload your first file", "text": "Most owners start with a profit and loss or a sales export, straight from their accounting or sales system. Solwise does the rest.",
                        "button": "Choose a file", "url": "#upload"}
    elif "sales" not in have:
        step, nxt = 3, {"title": "Add a sales export to unlock more", "text": "A sales export (one row per sale, with dates and customer names) adds customer retention and demand, and goes deeper on revenue and pricing.",
                        "button": "Upload a sales file", "url": "#upload"}
    elif "pl" not in have:
        step, nxt = 3, {"title": "Add a profit and loss to unlock more", "text": "A profit and loss adds marketing spend and how much of each sale is left after costs.",
                        "button": "Upload a profit and loss", "url": "#upload"}
    else:
        step, nxt = 3, {"title": "See what your files say", "text": "Your dashboard now has something to show. Start with the top finding.",
                        "button": "Open your dashboard", "url": link("dashboard")}
    steps = [{"label": name, "state": "done" if i < step else "current" if i == step else "todo"} for i, name in enumerate(STEPS)]
    areas = []
    for key, name, shows, needs, helps in AREAS:
        if needs <= have:
            status, tone = ("Ready" if not helps or helps <= have else "Partly"), "good"
            more = "" if status == "Ready" else f"Add {UNLOCK[next(iter(helps - have))]} to see more."
        else:
            status, tone = "Needs a file", "warn"
            more = f"Upload {UNLOCK[next(iter(needs - have))]} to unlock it."
        areas.append({"key": key, "name": name, "shows": shows, "status": status, "tone": tone, "more": more,
                      "url": link("dashboard", tab=DASHBOARD_TABS[key])})
    return {"next": nxt, "steps": steps, "files": pending + saved, "pending": len(pending), "areas": areas,
            "empty": not (pending or saved), "ready_areas": sum(1 for a in areas if a["status"] != "Needs a file")}
