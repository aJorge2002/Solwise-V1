"""The balance sheet check page, report page and their actions (BS-2, 2026-10-13). Offline and deterministic: the engine in
``gambit.balance`` reads the held file; no AI, no network. The owner's answers live in the held upload's ``sales_options``
slot as a ``BalanceOptions`` (the held store is one in-memory record per upload and kind-agnostic)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any

from flask import abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.balance.model import SECTION_LABELS, BalanceOptions
from gambit.balance_store import BalanceLimitReached
from gambit.web.auto_save import take_notice
from gambit.web.billing_routes import analysis_saved

METRIC_LABELS = {
    "current_assets": "Current assets", "non_current_assets": "Non-current assets",
    "current_liabilities": "Current liabilities", "non_current_liabilities": "Non-current liabilities",
    "total_assets": "Total assets", "total_liabilities": "Total liabilities", "equity": "Equity",
    "working_capital": "Working capital (current assets minus current liabilities)", "current_ratio": "Current ratio",
    "quick_ratio": "Quick ratio", "cash_position": "Cash (excluding restricted cash)", "restricted_cash": "Restricted cash",
    "debt_to_equity": "Debt to equity", "equity_ratio": "Equity ratio",
}
BALANCE_STATES = {"balanced": "Balanced: assets equal liabilities plus equity",
                  "not_balanced": "Does not balance", "cannot_be_confirmed": "Cannot be confirmed: a line is unknown"}
SCOPE_TEXT = ("A balance sheet shows what a business owns and owes on one day. It cannot show profit, cash flow or "
              "prices, and Solwise does not infer them. Figures are calculated from the file you supplied, not audited.")
_REPORT_ID = re.compile(r"[A-Za-z0-9_-]{16,40}")


def money(value: str | None, currency: str) -> str:
    if value is None:
        return "Not available"
    try:
        return f"{currency} {Decimal(value):,.2f}"
    except InvalidOperation:
        return value


AS_READ = ("total_assets", "total_liabilities", "equity")  # shown as read even when a date does not balance
BLOCKED_REASON = "This date does not balance, so it is not worked out."
TOTAL_REASON = "A printed total on this date does not match its lines, so it is not worked out."


def why_blocked(date: dict[str, Any]) -> str:
    """"balance" when assets differ from liabilities plus equity; otherwise "total" (a printed total disagrees with its
    lines): the words follow the real blocker, never the other one."""
    return "balance" if date.get("balance_check") == "not_balanced" else "total"


def unconcluded(date: dict[str, Any]) -> dict[str, Any]:
    """A date that does not balance (state "blocked") keeps its totals as read, but nothing is worked out from them: a
    ratio or verdict from figures the engine itself refused would look exact while being wrong (accuracy benchmark B-P1)."""
    if date.get("state") != "blocked":
        return date
    metrics = {key: (metric if key in AS_READ else {"status": "unavailable", "value": None, "exact": None,
                                                     "reason": BLOCKED_REASON if why_blocked(date) == "balance" else TOTAL_REASON,
                                                     "evidence": []})
               for key, metric in date["metrics"].items()}
    return {**date, "metrics": metrics}


def metric_rows(date: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    rows = []
    for key, metric in date["metrics"].items():
        ratio = key.endswith("ratio") or key == "debt_to_equity"
        if metric["status"] == "ok" and metric["value"] is not None:
            shown = f"{Decimal(metric['value']):.2f}" if ratio else money(metric["value"], currency)
        else:
            shown = "Not available"
        rows.append({"label": METRIC_LABELS.get(key, key.replace("_", " ").capitalize()), "shown": shown,
                     "exact": metric["exact"] if ratio else None, "reason": metric["reason"],
                     "rows": ", ".join(str(n) for n in metric["evidence"] if n > 0)})
    return rows


RATIO_KEYS = ("current_ratio", "quick_ratio", "debt_to_equity", "equity_ratio")


def _dec(value: Any) -> Decimal | None:
    try:
        return None if value is None else Decimal(str(value))
    except InvalidOperation:
        return None


def _is_ratio(key: str) -> bool:
    return key in RATIO_KEYS or key.endswith("ratio")


def _shown(key: str, value: Any, currency: str) -> str:
    number = _dec(value)
    if number is None:
        return "Not available"
    return f"{number:.2f}" if _is_ratio(key) else money(str(number), currency)


def _tile(label: str, key: str, metric: dict[str, Any], currency: str, verdicts: bool = True, why: str = "balance") -> dict[str, Any]:
    number = _dec(metric["value"]) if metric["status"] == "ok" else None
    tone, badge, note = "", "", metric["reason"] or ""
    if not verdicts:
        return {"label": label, "value": _shown(key, metric["value"], currency), "tone": "", "badge": "",
                "note": ("As read; this date does not balance." if why == "balance" else "As read; a printed total on this date does not match its lines.")
                if number is not None else note}
    if number is not None:
        if key == "working_capital":
            tone, badge = ("good", "Short-term assets exceed short-term bills") if number > 0 else ("bad", "Short-term bills exceed short-term assets") if number < 0 else ("warn", "Exactly even")
        elif key == "current_ratio":
            tone, badge = ("good", "Above 1.0: assets cover bills") if number >= 1 else ("bad", "Below 1.0: bills exceed assets")
        elif key == "equity":
            tone, badge = ("good", "Positive") if number > 0 else ("bad", "Negative: owing more than owning")
    return {"label": label, "value": _shown(key, metric["value"], currency), "tone": tone, "badge": badge,
            "note": note if number is None else (f"exactly {metric['exact']}" if metric["exact"] and _is_ratio(key) else "")}


def _bar(parts: list[tuple[str, str, Decimal | None]], currency: str) -> dict[str, Any] | None:
    known = [(css, label, value) for css, label, value in parts if value is not None and value > 0]
    total = sum((v for _c, _l, v in known), Decimal(0))
    if not known or total <= 0:
        return None
    return {"segments": [{"css": css, "label": label, "value": money(str(value), currency),
                          "pct": f"{(value / total * 100):.1f}"} for css, label, value in known],
            "total": money(str(total), currency)}


def date_view(date: dict[str, Any], currency: str) -> dict[str, Any]:
    blocked = date.get("state") == "blocked"
    why = why_blocked(date)
    date = unconcluded(date)
    m, sec = date["metrics"], {k: _dec(v) for k, v in date["sections"].items()}
    tiles = [_tile(label, key, m[key], currency, not blocked, why) for label, key in (
        ("Total assets", "total_assets"), ("Total liabilities", "total_liabilities"), ("Equity", "equity"),
        ("Working capital", "working_capital"), ("Current ratio", "current_ratio"), ("Cash", "cash_position")) if key in m]
    state = date["balance_check"]
    return {
        "as_at": date["as_at"], "tiles": tiles, "metrics": metric_rows(date, currency),
        "pill": {"balanced": ("is-ok", "✓ Balanced: assets equal liabilities plus equity"),
                 "not_balanced": ("is-bad", "! Does not balance" + (f" (difference {money(date['difference'], currency)})" if date["difference"] else "")),
                 }.get(state, ("is-warn", "? Cannot be confirmed: a line is unknown")),
        "blocked": blocked, "why": why,
        "owns": None if blocked else _bar([("seg-a1", "Assets", sec.get("asset_total"))] if "asset_total" in sec else
                                          [("seg-a1", "Current assets", sec.get("current_asset")), ("seg-a2", "Non-current assets", sec.get("non_current_asset"))], currency),
        "owes": None if blocked else _bar(([("seg-l1", "Liabilities", sec.get("liability_total"))] if "liability_total" in sec else
                                           [("seg-l1", "Current liabilities", sec.get("current_liability")), ("seg-l2", "Non-current liabilities", sec.get("non_current_liability"))])
                                          + [("seg-e", "Equity", sec.get("equity"))], currency),
        "findings": date["findings"],
    }


def change_rows(view: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    by_date = {d["as_at"]: d["metrics"] for d in view["dates"]}
    blocked = {d["as_at"] for d in view["dates"] if d.get("state") == "blocked"}
    rows = []
    for c in view["changes"]:
        if c["from"] in blocked or c["to"] in blocked:
            continue  # a change to or from a date that does not balance is not worked out either
        key, delta = c["metric"], _dec(c["change"])
        before, after = by_date.get(c["from"], {}).get(key), by_date.get(c["to"], {}).get(key)
        if delta is None:
            continue
        ratio = _is_ratio(key)
        text = f"{abs(delta):.2f}" if ratio else money(str(abs(delta)), currency)
        rows.append({"label": METRIC_LABELS.get(key, key.replace("_", " ").capitalize()), "from": c["from"], "to": c["to"],
                     "before": _shown(key, before["value"], currency) if before else "", "after": _shown(key, after["value"], currency) if after else "",
                     "arrow": "▲" if delta > 0 else "▼" if delta < 0 else "•", "dir": "up" if delta > 0 else "down" if delta < 0 else "flat",
                     "delta": text})
    return rows


def headline(dates: list[dict[str, Any]], view: dict[str, Any]) -> dict[str, Any]:
    """One sentence a person can take away: what the latest date says, from the arithmetic only."""
    if not dates:
        return {"text": "", "tone": ""}
    last = dates[0]  # the newest date comes first
    if last.get("blocked"):
        reason = ("does not balance" if last.get("why", "balance") == "balance"
                  else "has a printed total that does not match its lines")
        return {"text": f"The latest date {reason}, so Solwise draws no conclusion from it.", "tone": "bad",
                "as_at": last["as_at"]}
    tones = [t["tone"] for t in last["tiles"] if t["tone"]]
    tone = "bad" if "bad" in tones else "warn" if "warn" in tones else "good" if tones else ""
    return {"text": {"good": "Short-term assets cover short-term bills at the latest date.",
                     "warn": "One figure needs a closer look at the latest date.",
                     "bad": "At the latest date, something below needs attention first."}.get(tone, "Here is what the balance sheet shows."),
            "tone": tone, "as_at": last["as_at"]}


class BalanceFlow:
    def __init__(self, *, held: Callable[[], Any], store: Callable[[], Any], ensure_csrf: Callable[[], str]) -> None:
        self.held, self.store, self.ensure_csrf = held, store, ensure_csrf

    def options(self, record: Any) -> BalanceOptions:
        return record.sales_options if isinstance(record.sales_options, BalanceOptions) else BalanceOptions()

    def hold_options(self, owner_id: str, upload_id: str) -> None:
        self.held().update_fields(owner_id, upload_id, kind="balance", sales_options=BalanceOptions())

    # ---------------------------------------------------------------- check page

    def render_check(self, record: Any, status: int = 200, error: str | None = None) -> Any:
        self.ensure_csrf()
        result = analyze_balance_sheet(record.data, self.options(record))
        view = to_dict(result)
        can_save = view["status"] == "ready"
        html = render_template(
            "check_balance.html", page="financials", record=record, view=view, can_save=can_save, error=error,
            section_labels=SECTION_LABELS, held_until=self.held().remaining_seconds(record),
            blocking=[i for i in view["issues"] if i["severity"] == "blocking"], pdf_note=record.pdf,
            units_assumed=next((a for a in result.assumptions if a.id == "units"), None),
        )
        return make_response(html, status)

    def answers(self, record: Any) -> Any:
        options = self.options(record)
        view = to_dict(analyze_balance_sheet(record.data, options))
        asked = {q["id"]: q for q in view["questions"] + view["optional_questions"]}
        changes: dict[str, Any] = {}
        sections = dict(options.row_sections)
        for key in request.form.keys():
            if not key.startswith("ans:"):
                continue
            qid, value = key[4:], request.form.get(key, "").strip()
            if not value:
                continue
            question = asked.get(qid)
            # Units are no longer a question: whole units are an assumption shown on the page, which the owner may
            # change. So "units" is accepted without being asked, but only as one of the three offered values.
            if qid == "units" and question is None and value in ("1", "1000", "1000000"):
                changes["unit_scale"] = int(value)   # 2026-10-15: units are no longer asked, but the owner may still set them
                continue
            if question is None or value not in question["choices"]:
                return self.render_check(record, 400, "That answer could not be used. Choose one of the options shown. Nothing was changed.")
            if qid == "units":
                changes["unit_scale"] = int(value)
            elif qid == "currency":
                changes["currency"] = value
            elif qid == "date_order":
                changes["date_order"] = value
            elif qid == "complete":
                changes["sections_complete"] = value == "yes"
            elif qid.startswith("section:"):
                sections[int(qid.split(":", 1)[1])] = value
        if not changes and sections == dict(options.row_sections):
            return self.render_check(record, 400, "Choose an answer first, then press Save answers. Nothing was changed.")
        updated = replace(options, row_sections=MappingProxyType(sections), **changes)
        self.held().update_fields(g.user.id, record.upload_id, sales_options=updated)
        return redirect(url_for("financial_check", upload_id=record.upload_id))

    def save(self, record: Any, checks: str | None = None) -> Any:
        view = to_dict(analyze_balance_sheet(record.data, self.options(record)))
        if view["status"] != "ready":
            return self.render_check(record, 400, "Answer the questions first. Nothing was saved.")
        if checks:
            view["checks"] = {"label": checks}
        label = record.business_label or view["entity"] or "Balance sheet"
        try:
            report_id = self.store().save(g.user.id, label, record.sha256, view)
        except BalanceLimitReached:
            return self.render_check(record, 400, "You have reached the limit of saved balance sheets. Delete one to add another.")
        analysis_saved()  # 2026-11-08: this request finished a new report (one analysis on the owner's plan)
        self.held().discard(g.user.id, record.upload_id)
        return redirect(url_for("financial_balance_report", report_id=report_id))

    # ---------------------------------------------------------------- report page

    def loaded(self, report_id: str) -> dict[str, Any]:
        saved = self.store().get(g.user.id, report_id) if _REPORT_ID.fullmatch(report_id) else None
        if saved is None:
            abort(404)
        return saved

    def report(self, report_id: str) -> Any:
        self.ensure_csrf()
        saved = self.loaded(report_id)
        view = saved["report"]
        currency = view["currency"] or ""
        dates = sorted((date_view(d, currency) for d in view["dates"]), key=lambda d: d["as_at"], reverse=True)  # newest first
        return make_response(render_template("balance_report.html", page="financials", saved=saved, view=view, dates=dates,
                                             changes=change_rows(view, currency), scope_text=SCOPE_TEXT,
                                             notice=take_notice(report_id), checks=(view.get("checks") or {}).get("label"),
                                             headline=headline(dates, view)))

    def delete(self, report_id: str) -> Any:
        self.loaded(report_id)
        self.store().delete(g.user.id, report_id)
        session["dash_notice"] = "The balance sheet report was deleted."
        return redirect(url_for("workspace"))
