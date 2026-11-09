"""CRM pipeline and sales-targets documents: the check page, the saved report and their actions (decisions 2026-10-13).

Both are read offline and deterministically (``gambit.crm_import``), get the same two-layer check as every other file, and are saved
in ``documents.db``. They are shown beside sales and never added to sales or profit. Rep names stay with the owner; the AI check sees
[Rep 1], [Rep 2]. Notes and start-date columns are never read."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from flask import abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.assumptions import Assumption
from gambit.crm_import.aging import KINDS as AGING_KINDS, AgingOptions, analyze_aging, read_aging
from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
from gambit.crm_import.pipeline import PipelineOptions, analyze_pipeline, read_pipeline
from gambit.crm_import.stock import STALE_AFTER_DAYS, StockOptions, analyze_stock, read_stock
from gambit.crm_import.targets import analyze_targets, read_targets, read_tiers
from gambit.documents_store import DocumentLimitReached
from gambit.spreadsheet import xlsx
from gambit.web.auto_save import NOTICE_KEY, take_notice
from gambit.web.balance_flow import money
from gambit.web.billing_routes import analysis_saved

CURRENCIES = {"USD": "US dollars (USD)", "GBP": "British pounds (GBP)", "EUR": "Euros (EUR)"}
DOC_NAMES = {"pipeline": "Sales pipeline", "targets": "Sales targets and commission", "cashflow": "Cash flow statement", "stock": "Stock report",
             "receivables": "Receivables aging", "payables": "Payables aging"}
SCOPE = {"pipeline": "A pipeline is hoped-for revenue, not sales. Solwise shows it beside your sales and never adds it to them. Amounts the file does not state are unknown, never zero.",
         "targets": "Targets and commission are about your team's plan and payouts, not your sales or profit. Solwise re-calculates what the sheet states and flags differences; it does not know your commission plan.",
         "cashflow": "A cash flow statement tracks money in and out, not profit. Solwise adds each month's opening cash and movements, checks them against the closing cash, and never guesses a missing figure.",
         "stock": "Stock is what you hold, not what you sold or earned. Solwise shows it beside your sales and never adds it to sales, profit, cash or a balance sheet. A blank or TBC figure is unknown, never zero.",
         "receivables": "An aging report lists what customers owe you on one date. It is not sales and not cash. Solwise checks every total row against the invoices, and only calls an invoice past due when the file shows its due date and the report date, or ages by due date.",
         "payables": "An aging report lists what you owe suppliers on one date. It is not your costs and not cash. Solwise checks every total row against the bills, and only calls a bill past due when the file shows its due date and the report date, or ages by due date."}
DIRECTION_CHOICES = (("receivables", "Money customers owe me (receivables)"), ("payables", "Money I owe suppliers (payables)"))
DATE_ORDER_CHOICES = (("unknown", "Leave them unknown"), ("DMY", "Day first (3 July)"), ("MDY", "Month first (March 7)"))
DUPLICATE_CHOICES = (("once", "Count it once"), ("each", "Count every copy"))
_DOC_ID = re.compile(r"[A-Za-z0-9_-]{16,40}")


def _ratio_text(value: str | None) -> str:
    return "Not available" if value is None else f"{Decimal(value):.0%}"


class DocsFlow:
    def __init__(self, *, held: Callable[[], Any], store: Callable[[], Any], ensure_csrf: Callable[[], str],
                 today: Callable[[], date] = date.today) -> None:
        self.held, self.store, self.ensure_csrf, self.today = held, store, ensure_csrf, today

    # ---------------------------------------------------------------- reading the held file

    def hold_options(self, owner_id: str, upload_id: str, kind: str) -> None:
        options = StockOptions() if kind == "stock" else AgingOptions() if kind in AGING_KINDS else PipelineOptions()
        self.held().update_fields(owner_id, upload_id, kind=kind, sales_options=options)

    def options(self, record: Any) -> Any:
        if record.kind == "stock":
            return record.sales_options if isinstance(record.sales_options, StockOptions) else StockOptions()
        if record.kind in AGING_KINDS:
            return record.sales_options if isinstance(record.sales_options, AgingOptions) else AgingOptions()
        return record.sales_options if isinstance(record.sales_options, PipelineOptions) else PipelineOptions()

    def reading_assumptions(self, kind: str, data: bytes) -> tuple[Assumption, ...]:
        """Choices a stock report only needs when the file makes them matter: a line copied exactly, or a date that reads two ways."""
        if kind != "stock":
            return ()
        result = read_stock(data, StockOptions())
        if result.status != "ready":
            return ()
        analysis = analyze_stock(result, self.today())
        out: list[Assumption] = []
        if analysis["repeats"]["identical"]:
            n = len(analysis["repeats"]["identical"])
            out.append(Assumption("duplicates", "Repeated lines", "once", f"{n} line{'s repeat' if n != 1 else ' repeats'} an earlier line exactly, so "
                                  f"{'it was' if n == 1 else 'each was'} counted once", DUPLICATE_CHOICES))
        if analysis["counts"]["two_way"]:
            n = len(analysis["counts"]["two_way"])
            out.append(Assumption("date_order", "Dates that can be read two ways", "unknown", f"{n} last-count date{'s' if n != 1 else ''} (like 09/02/2026) "
                                  "can mean two different days, so they are left unknown", DATE_ORDER_CHOICES))
        return tuple(out)

    @staticmethod
    def stock_options(assumptions: Any) -> StockOptions:
        values = {a.id: a.value for a in assumptions}
        order = values.get("date_order")
        return StockOptions(date_order=order if order in ("DMY", "MDY") else None, duplicates="each" if values.get("duplicates") == "each" else "once")

    def accelerators(self, record: Any) -> bytes | None:
        """The second sheet of a workbook, when it is an accelerator table (Tier, % attainment, Rate)."""
        if record.workbook is None:
            return None
        for index in range(len(record.sheets)):
            if index == record.sheet_index:
                continue
            try:
                data = xlsx.sheet_to_csv(record.workbook, index)
            except xlsx.XlsxError:
                continue
            if read_tiers(data):
                return data
        return None

    def result(self, record: Any) -> Any:
        if record.kind == "pipeline":
            return read_pipeline(record.data, replace(self.options(record), today=self.today()))
        if record.kind == "cashflow":
            return read_cashflow(record.data)
        if record.kind == "stock":
            return read_stock(record.data, self.options(record))
        if record.kind in AGING_KINDS:
            return read_aging(record.data, self.options(record), filename=record.filename)
        return read_targets(record.data, self.accelerators(record))

    def analysis(self, record: Any, result: Any) -> dict[str, Any]:
        if record.kind == "cashflow":
            return analyze_cashflow(result)
        if record.kind == "stock":
            return analyze_stock(result, self.today())
        if record.kind in AGING_KINDS:
            return analyze_aging(result)
        return analyze_pipeline(result, self.today()) if record.kind == "pipeline" else analyze_targets(result)

    # ---------------------------------------------------------------- the check page

    def render_check(self, record: Any, status: int = 200, error: str | None = None) -> Any:
        self.ensure_csrf()
        result = self.result(record)
        ready = result.status == "ready"
        analysis = self.analysis(record, result) if ready else None
        questions = []
        if ready and record.kind == "pipeline" and result.ambiguous_dates:
            questions.append({"id": "date_order", "prompt": f"{result.ambiguous_dates} dates (like 03/07/2026) can be read two ways. Are they day first or month first? If you do not choose, they stay unknown.",
                              "choices": (("DMY", "Day first (3 July)"), ("MDY", "Month first (March 7)"))})
        if ready and record.kind == "stock":
            for a in self.reading_assumptions(record.kind, record.data):
                questions.append({"id": a.id, "prompt": f"{a.evidence[0].upper()}{a.evidence[1:]}. What should Solwise do? If you do not choose, it keeps the default.",
                                  "choices": a.choices})
        direction_question = None
        if record.kind in AGING_KINDS and result.status == "needs_direction":
            direction_question = {"prompt": "This aging report does not say whose money it is. Is it money customers owe you, or money you owe suppliers?",
                                  "excerpt": ", ".join(b.heading for b in result.buckets[:6]), "choices": DIRECTION_CHOICES}
        html = render_template("check_docs.html", page="financials", record=record, result=result, analysis=analysis, ready=ready,
                               direction_question=direction_question,
                               kind_name=DOC_NAMES[record.kind], scope=SCOPE[record.kind], questions=questions, error=error,
                               currencies=CURRENCIES, held_until=self.held().remaining_seconds(record), pdf_note=record.pdf)
        return make_response(html, status)

    def answers(self, record: Any) -> Any:
        direction = request.form.get("ans:direction", "").strip()
        if direction and record.kind in AGING_KINDS:
            if direction not in AGING_KINDS:
                return self.render_check(record, 400, "Choose one of the options shown. Nothing was changed.")
            self.held().update_fields(g.user.id, record.upload_id, kind=direction,
                                      sales_options=replace(self.options(record), direction=direction))
            return redirect(url_for("financial_check", upload_id=record.upload_id))
        currency = request.form.get("currency", "")
        if currency:
            if currency not in CURRENCIES:
                return self.render_check(record, 400, "That currency is not one Solwise reads. Nothing was changed.")
            record = self.held().update_fields(g.user.id, record.upload_id, currency=currency) or record
        if record.kind == "stock":
            chosen, allowed = self.options(record), {"date_order": ("DMY", "MDY", "unknown"), "duplicates": ("once", "each")}
            changed = False
            for key, values in allowed.items():
                value = request.form.get(f"ans:{key}", "").strip()
                if value:
                    if value not in values:
                        return self.render_check(record, 400, "Choose one of the options shown. Nothing was changed.")
                    chosen = replace(chosen, **{key: None if value == "unknown" else value})
                    changed = True
            if changed:
                self.held().update_fields(g.user.id, record.upload_id, sales_options=chosen)
            elif not currency:
                return self.render_check(record, 400, "Choose an answer first, then press Save answers. Nothing was changed.")
            return redirect(url_for("financial_check", upload_id=record.upload_id))
        order = request.form.get("ans:date_order", "").strip()
        if order:
            if order not in ("DMY", "MDY"):
                return self.render_check(record, 400, "Choose one of the options shown. Nothing was changed.")
            self.held().update_fields(g.user.id, record.upload_id, sales_options=replace(self.options(record), date_order=order))
        elif not currency:
            return self.render_check(record, 400, "Choose an answer first, then press Save answers. Nothing was changed.")
        return redirect(url_for("financial_check", upload_id=record.upload_id))

    def save(self, record: Any, checks: str | None = None) -> Any:
        result = self.result(record)
        if result.status != "ready":
            return self.render_check(record, 400, "This file could not be read. Nothing was saved.")
        same = None if record.replaces else self.store().find_same(g.user.id, record.kind, record.sha256)
        if same is not None:
            # 2026-10-19: the same file again opens the report already saved from it; it is never saved (and counted) twice
            self.held().discard(g.user.id, record.upload_id)
            session[NOTICE_KEY] = {"report_id": same["doc_id"], "kind": "info", "message":
                                   f"You already saved this file on {same['created_at'][:10]}. It was not saved twice: this is that report."}
            return redirect(url_for("financial_document_report", doc_id=same["doc_id"], again=1))
        report = {"kind": record.kind, "currency": record.currency, "analysis": self.analysis(record, result), "unread": list(result.unread),
                  "checks": {"label": checks} if checks else None, "source_note": record.filename or ""}
        label = record.business_label or DOC_NAMES[record.kind]
        try:
            doc_id = self.store().save(g.user.id, record.kind, label, record.sha256, report)
        except DocumentLimitReached:
            return self.render_check(record, 400, "You have reached the limit of saved reports. Delete one to add another.")
        analysis_saved()  # 2026-11-08: this request finished a new report (one analysis on the owner's plan)
        self.held().discard(g.user.id, record.upload_id)
        return redirect(url_for("financial_document_report", doc_id=doc_id))

    # ---------------------------------------------------------------- the saved report

    def loaded(self, doc_id: str) -> dict[str, Any]:
        saved = self.store().get(g.user.id, doc_id) if _DOC_ID.fullmatch(doc_id) else None
        if saved is None:
            abort(404)
        return saved

    def report(self, doc_id: str) -> Any:
        self.ensure_csrf()
        saved = self.loaded(doc_id)
        report, kind, currency = saved["report"], saved["kind"], saved["report"]["currency"]
        analysis = report["analysis"]
        tiles = (pipeline_tiles(analysis, currency) if kind == "pipeline" else cashflow_tiles(analysis, currency) if kind == "cashflow"
                 else stock_tiles(analysis, currency) if kind == "stock" else aging_tiles(analysis, currency) if kind in AGING_KINDS
                 else targets_tiles(analysis, currency))
        view = {"months": cashflow_months(analysis, currency) if kind == "cashflow" else [], "tiles": tiles, "funnel": funnel(analysis, currency) if kind == "pipeline" else [], "reps": rep_rows(analysis, currency) if kind == "targets" else [],
                "owners": owner_rows(analysis, currency) if kind == "pipeline" else [], "team": team_rows(analysis, currency) if kind == "targets" else [],
                "sections": stock_sections(analysis, currency) if kind == "stock" else aging_sections(analysis, currency) if kind in AGING_KINDS else []}
        return make_response(render_template("document_report.html", page="financials", saved=saved, report=report, analysis=analysis, kind_name=DOC_NAMES[kind],
                                             scope=SCOPE[kind], v=view, money=lambda v: money(v, currency), checks=(report.get("checks") or {}).get("label"),
                                             notice=take_notice(doc_id)))

    def delete(self, doc_id: str) -> Any:
        self.loaded(doc_id)
        self.store().delete(g.user.id, doc_id)
        session["dash_notice"] = "The report was deleted."
        return redirect(url_for("workspace"))


# ---------------------------------------------------------------- view-models (display only; every number comes from the analysis)

def pipeline_tiles(a: dict[str, Any], currency: str) -> list[dict[str, str]]:
    g_, w = a["groups"], a["win_rate"]
    tiles = [{"label": "Deals in the file", "value": str(a["deal_count"]), "note": f"{g_['open']['count']} open, {g_['won']['count']} won, {g_['lost']['count']} lost, {g_['hold']['count']} on hold", "tone": ""},
             {"label": "Open pipeline (stated amounts)", "value": money(g_["open"]["known_amount"], currency),
              "note": f"{g_['open']['unknown_amount']} open deals have no amount and are not in this number", "tone": "warn" if g_["open"]["unknown_amount"] else ""},
             {"label": "Won (stated amounts)", "value": money(g_["won"]["known_amount"], currency),
              "note": f"{g_['won']['count']} deals{'; ' + str(g_['won']['unknown_amount'] + g_['won']['zero_amount']) + ' with no amount or 0' if g_['won']['unknown_amount'] + g_['won']['zero_amount'] else ''}", "tone": "good" if g_["won"]["count"] else ""},
             {"label": "Win rate (by count)", "value": _ratio_text(w["rate"]), "note": f"{w['won']} won of {w['won'] + w['lost']} closed", "tone": ""}]
    ow = a["open_weighted"]
    if ow["value"] is not None:
        tiles.append({"label": "Expected value of open deals", "value": money(ow["value"], currency),
                      "note": f"an expectation (amount x probability) from {ow['deals_included']} deals; not sales", "tone": ""})
    return tiles


def funnel(a: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    stages = a["stages"]
    top = max((s["count"] for s in stages), default=1) or 1
    return [{**s, "pct": f"{s['count'] / top * 100:.0f}", "amount": money(s["known_amount"], currency)} for s in stages]


def owner_rows(a: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    return [{**o, "open_known": money(o["open_known"], currency), "won_known": money(o["won_known"], currency),
             "win_rate": _ratio_text(o["win_rate"])} for o in a["owners"]]


def targets_tiles(a: dict[str, Any], currency: str) -> list[dict[str, str]]:
    team = a["team"]
    at = [r for r in a["reps"] if r["attainment"] is not None]
    met = [r for r in at if Decimal(r["attainment"]) >= 1]
    tone = "good" if team["attainment"] and Decimal(team["attainment"]) >= 1 else "warn"
    return [{"label": "Team attainment (year to date)", "value": _ratio_text(team["attainment"]), "note": f"{money(team['actual_ytd'], currency)} of {money(team['ytd_target'], currency)}", "tone": tone if team["attainment"] else ""},
            {"label": "Reps at or above target", "value": f"{len(met)} of {len(at)}", "note": "year-to-date, from the quarters stated", "tone": "good" if at and len(met) == len(at) else "warn" if at else ""},
            {"label": "Sheet's own arithmetic", "value": "Matches" if not team["mismatches"] else f"{len(team['mismatches'])} difference{'s' if len(team['mismatches']) != 1 else ''}",
             "note": "team total row against the rep rows", "tone": "good" if not team["mismatches"] else "bad"},
            {"label": "Items to check", "value": str(len(a["flags"])), "note": "flags on individual reps, below", "tone": "warn" if a["flags"] else "good"}]


def rep_rows(a: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    out = []
    for i, r in enumerate(a["reps"], 1):
        att = Decimal(r["attainment"]) if r["attainment"] is not None else None
        out.append({**r, "n": i, "attainment_text": _ratio_text(r["attainment"]), "bar": f"{min(att, Decimal('1.5')) / Decimal('1.5') * 100:.0f}" if att is not None else "0",
                    "tone": "good" if att is not None and att >= 1 else "warn" if att is not None else "",
                    "actual": money(r["actual_ytd"], currency) if r["actual_ytd"] else "Not available",
                    "target": money(r["annual_target"], currency) if r["annual_target"] else "Not available",
                    "comm_stated": money(r["commission_stated"], currency) if r["commission_stated"] else "Not stated",
                    "comm_calc": money(r["commission_calculated"], currency) if r["commission_calculated"] else "Not available"})
    return out


def team_rows(a: dict[str, Any], currency: str) -> list[dict[str, str]]:
    t = a["team"]
    return [{"label": "Annual target" if k == "target" else f"{k.upper()} actuals", "stated": money(t["stated"][k], currency) if t["stated"].get(k) else "Not stated",
             "calculated": money(t["calculated"][k], currency) if t["calculated"].get(k) else "Not available",
             "ok": k not in {m["field"] for m in t["mismatches"]}} for k in t["calculated"]]


def cashflow_tiles(a: dict[str, Any], currency: str) -> list[dict[str, str]]:
    months = a["months"]
    ok = [m for m in months if m["status"] == "balanced"]
    bad = [m for m in months if m["status"] == "difference"]
    stuck = [m for m in months if m["status"] == "incomplete"]
    moved = None
    if a["opening_cash"] is not None and a["closing_cash"] is not None:
        moved = Decimal(a["closing_cash"]) - Decimal(a["opening_cash"])
    return [{"label": "Latest closing cash", "value": money(a["closing_cash"], currency) if a["closing_cash"] is not None else "Not stated",
             "note": f"as stated for {a['as_of']}" if a["as_of"] else "", "tone": ""},
            {"label": "Change over the file", "value": money(str(moved), currency) if moved is not None else "Not available",
             "note": "first opening to last closing, as stated", "tone": "good" if moved is not None and moved > 0 else "warn" if moved is not None else ""},
            {"label": "Periods that add up", "value": f"{len(ok)} of {len(months)}",
             "note": f"{len(bad)} do not add up, {len(stuck)} could not be checked", "tone": "good" if months and len(ok) == len(months) else "bad" if bad else "warn"},
            {"label": "Items to check", "value": str(len(a["flags"])), "note": "listed below", "tone": "warn" if a["flags"] else "good"}]


def cashflow_months(a: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    top = max((abs(Decimal(v)) for m in a["months"] for v in (m["opening"], m["closing"]) if v is not None), default=Decimal(1)) or Decimal(1)
    words = {"balanced": "adds up", "difference": "does not add up", "incomplete": "could not be checked",
             "partial_check": "sections add up; no opening or closing cash"}
    out = []
    for m in a["months"]:
        line = next((f["text"] for f in a["flags"] if f["period"] == m["period"] and f["code"] in ("does_not_add_up", "subtotal_mismatch", "net_mismatch", "chain_break", "amount_unknown", "other_currency")), "")
        show = lambda key: money(m[key], currency) if m[key] is not None else "unknown"
        out.append({**{k: show(k) for k in ("opening", "closing", "operating", "investing", "financing")}, "fx": show("fx") if m.get("fx") is not None else "",
                    "period": m["period"], "status": m["status"],
                    "status_text": words[m["status"]], "tone": "good" if m["status"] == "balanced" else "warn",
                    "bar": f"{abs(Decimal(m['closing'])) / top * 100:.0f}" if m["closing"] is not None else "0", "line": line})
    return out


def stock_tiles(a: dict[str, Any], currency: str) -> list[dict[str, str]]:
    v, c = a["value"], a["counts"]
    stale = len(c["stale"]) if c["present"] else None
    return [{"label": "Stock value at cost", "value": money(v["total"], currency),
             "note": f"{v['lines_counted']} of {a['lines_read']} lines counted (quantity times unit cost); {len(v['left_out'])} left out, listed below", "tone": ""},
            {"label": "Units on hand", "value": f"{Decimal(a['units_on_hand']):,}", "note": "stated, zero or more, repeated lines counted as chosen", "tone": ""},
            {"label": "At or below reorder point", "value": str(len(a["below_reorder"])), "note": "lines, where both figures are stated",
             "tone": "warn" if a["below_reorder"] else "good"},
            {"label": "Allocated more than on hand", "value": str(len(a["over_allocated"])), "note": "lines, where both figures are stated",
             "tone": "warn" if a["over_allocated"] else "good"},
            {"label": f"Counts older than {STALE_AFTER_DAYS} days", "value": str(stale) if stale is not None else "Not in file",
             "note": (f"as of {c['as_of']}; {len(c['two_way'])} dates read two ways, {len(c['no_date'])} with no date" if stale is not None
                      else "the file has no last-count column"),
             "tone": "warn" if stale else "good" if stale == 0 else ""}]


_LEFT_OUT = {"negative": "negative quantity (shown separately, not counted as stock held)", "no_cost": "no unit cost stated",
             "no_quantity": "no quantity stated", "repeat": "repeats an earlier line exactly (counted once)"}


def stock_sections(a: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    """Tables for the stock report, each capped for display; the full count is always shown. Display only: every figure is from the analysis."""
    cap, c = a["list_cap"], a["counts"]
    spec = [
        ("below", "At or below reorder point", "Quantity on hand is not above the reorder point in the file. Lines with a blank figure, or on more than one line, are not tested.",
         ["SKU", "Description", "On hand", "Reorder point", "Short by"], [[r["sku"], r["description"], r["on_hand"], r["reorder"], r["gap"]] for r in a["below_reorder"]]),
        ("over", "Allocated more than on hand", "More is promised to orders than the file says is on the shelf.",
         ["SKU", "Description", "On hand", "Allocated", "Short by"], [[r["sku"], r["description"], r["on_hand"], r["allocated"], r["short"]] for r in a["over_allocated"]]),
        ("negative", "Negative stock", "Stated as less than zero. Shown with its value at cost, but not counted as stock held.",
         ["SKU", "Description", "On hand", "Value at cost"],
         [[r["sku"], r["description"], r["on_hand"], money(r["value_at_cost"], currency) if r["value_at_cost"] else "Not available"] for r in a["negative"]]),
        ("variance", "Counted at a different quantity", "The physical count differs from the book quantity. The stock value uses the book quantity, as the file does.",
         ["SKU", "Description", "Book", "Counted", "Difference", "At unit cost"],
         [[r["sku"], r["description"], r["book"], r["counted"], r["difference"], money(r["value_at_cost"], currency) if r["value_at_cost"] else "Not available"]
          for r in a.get("count_variances", [])]),
        ("not_counted", "Not physically counted", "No physical count in the file, so the book quantity is not verified.",
         ["SKU", "Description"], [[r["sku"], r["description"]] for r in a.get("not_counted", [])]),
        ("value_differs", "Stated value is not quantity x unit cost", "Solwise values stock as quantity x unit cost; the stated value is not used.",
         ["SKU", "Stated", "Quantity x cost"], [[r["sku"], money(r["stated"], currency), money(r["calculated"], currency)] for r in a.get("value_differs", [])]),
        ("left_out", "Lines left out of the stock value", "Each line is in the file but cannot be valued as stated. A missing figure is not zero.",
         ["Row", "SKU", "Why"], [[str(r["row"]), r["sku"], _LEFT_OUT[r["reason"]]] for r in a["value"]["left_out"]]),
        ("stale", f"Counts older than {STALE_AFTER_DAYS} days", f"Last count more than {STALE_AFTER_DAYS} days before {c['as_of']}, the day this report was saved.",
         ["SKU", "Last count", "Days ago"], [[r["sku"], r["last_count"], str(r["days"]) if r["days"] is not None else "year only"] for r in c["stale"]]),
        ("two_way", "Count dates that read two ways", "Left unknown. Choose day first or month first under How we read your file.",
         ["SKU", "As written"], [[r["sku"], r["last_count"]] for r in c["two_way"]]),
        ("no_date", "No count date", "Blank or not a date, so the count's age is unknown.", ["SKU"], [[r["sku"]] for r in c["no_date"]]),
        ("unreadable", "Count dates that could not be read", "Not a date Solwise understands, so unknown.",
         ["SKU", "As written"], [[r["sku"], r["last_count"]] for r in c["unreadable"]]),
        ("same_sku", "SKU on more than one line", "Different figures on each line. Both count as stated; neither is merged or dropped.",
         ["SKU", "Rows"], [[r["sku"], ", ".join(map(str, r["rows"]))] for r in a["repeats"]["same_sku"]]),
        ("identical", "Identical repeated lines", "Every figure the same as an earlier line.",
         ["SKU", "Rows", "Counted"],
         [[r["sku"], ", ".join(map(str, r["rows"])), f"{r['counted']} time{'s' if r['counted'] != 1 else ''}"] for r in a["repeats"]["identical"]]),
        ("skipped", "Rows not read as stock lines", "A heading, a note, a label with no figures or the sheet's own total row.",
         ["Row", "Why"], [[str(r["row"]), r["why"]] for r in a["skipped_rows"]]),
    ]
    return [{"id": i, "title": t, "note": n, "headers": h, "rows": rows[:cap], "count": len(rows), "more": max(0, len(rows) - cap)}
            for i, t, n, h, rows in spec if rows]


def aging_tiles(a: dict[str, Any], currency: str) -> list[dict[str, str]]:
    """Display only: every figure is from the aging analysis."""
    ar = a["direction"] == "receivables"
    od = a["overdue"]
    basis = {"due_dates": "from due dates and the report date", "days_column": "from the days-past-due column",
             "report_buckets": "from the report's own buckets", "mixed": "from due dates and the report's buckets"}.get(od["basis"] or "", "")
    return [{"label": "Customers owe you" if ar else "You owe suppliers", "value": money(a["outstanding"], currency),
             "note": f"{a['items_counted']} of {a['items_read']} rows counted{', as of ' + a['as_of'] if a['as_of'] else ''}", "tone": ""},
            {"label": "Past due", "value": money(od["amount"], currency) if od["amount"] is not None else "Not shown by the file",
             "note": basis or "needs due dates and the report date, or a report aged by due date",
             "tone": "warn" if od["amount"] is not None and Decimal(od["amount"]) > 0 else "good" if od["amount"] is not None else ""},
            {"label": "Over 90 days past due", "value": money(a["over_90"], currency) if a["over_90"] is not None else "Not shown by the file",
             "note": "", "tone": "bad" if a["over_90"] is not None and Decimal(a["over_90"]) > 0 else ""},
            {"label": "Credits shown apart", "value": money(a["credits"], currency), "note": f"{len(a['credit_items'])} credit rows, not taken off the total",
             "tone": ""},
            {"label": "Report's own totals", "value": {"agrees": "Match", "differs": "Do not match", "unverifiable": "Cannot be checked",
                                                       "absent": "No total row"}[a["total_row"]["status"]],
             "note": "total row against the rows", "tone": "good" if a["total_row"]["status"] == "agrees" else "bad" if a["total_row"]["status"] == "differs" else ""}]


def aging_sections(a: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    cap = a["list_cap"]
    who = "Customer" if a["direction"] == "receivables" else "Supplier"
    spec = [
        ("largest", "Largest past-due balances", "Past due by the evidence named above.", [who, "Invoice", "Past due", "Days"],
         [[r["party"], r["invoice"], money(r["amount"], currency), str(r["days_past_due"]) if r["days_past_due"] is not None else "per bucket"]
          for r in a["largest_overdue"]]),
        ("concentration", f"Largest {who.lower()} balances", "Share of the total owed, open balances only.", [who, "Owed", "Share"],
         [[r["party"], money(r["amount"], currency), f"{Decimal(r['share']):.0%}" if r["share"] is not None else ""] for r in a["concentration"]]),
        ("buckets", "By aging bucket", "As the report states them, added from the rows (never from the printed total).", ["Bucket", "Amount"],
         [[r["bucket"], money(r["amount"], currency)] for r in a["by_bucket"]]),
        ("credits", "Credit balances", "Negative balances, shown apart and not taken off what is owed.", [who, "Invoice", "Amount"],
         [[r["party"], r["invoice"], money(r["amount"], currency)] for r in a["credit_items"]]),
        ("excluded", "Rows left out", "In the file but not counted. A missing figure is not zero.", ["Row", "Why"],
         [[str(r["row"]), r["why"]] for r in a["excluded"]]),
        ("subtotals", "Subtotal rows checked", "Each printed subtotal against the rows above it; never added.",
         ["Row", "Label", "Stated", "Rows add up to", "Result"],
         [[str(s["row"]), s["label"], money(s["stated"], currency) if s["stated"] else "", money(s["computed"], currency) if s["computed"] else "",
           s["status"]] for s in a["subtotals"]]),
    ]
    return [{"id": i, "title": t, "note": n, "headers": h, "rows": rows[:cap], "count": len(rows), "more": max(0, len(rows) - cap)}
            for i, t, n, h, rows in spec if rows]
