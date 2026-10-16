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

from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
from gambit.crm_import.pipeline import PipelineOptions, analyze_pipeline, read_pipeline
from gambit.crm_import.targets import analyze_targets, read_targets, read_tiers
from gambit.documents_store import DocumentLimitReached
from gambit.spreadsheet import xlsx
from gambit.web.auto_save import take_notice
from gambit.web.balance_flow import money

CURRENCIES = {"USD": "US dollars (USD)", "GBP": "British pounds (GBP)", "EUR": "Euros (EUR)"}
DOC_NAMES = {"pipeline": "Sales pipeline", "targets": "Sales targets and commission", "cashflow": "Cash flow statement"}
SCOPE = {"pipeline": "A pipeline is hoped-for revenue, not sales. Solwise shows it beside your sales and never adds it to them. Amounts the file does not state are unknown, never zero.",
         "targets": "Targets and commission are about your team's plan and payouts, not your sales or profit. Solwise re-calculates what the sheet states and flags differences; it does not know your commission plan.",
         "cashflow": "A cash flow statement tracks money in and out, not profit. Solwise adds each month's opening cash and movements, checks them against the closing cash, and never guesses a missing figure."}
_DOC_ID = re.compile(r"[A-Za-z0-9_-]{16,40}")


def _ratio_text(value: str | None) -> str:
    return "Not available" if value is None else f"{Decimal(value):.0%}"


class DocsFlow:
    def __init__(self, *, held: Callable[[], Any], store: Callable[[], Any], ensure_csrf: Callable[[], str],
                 today: Callable[[], date] = date.today) -> None:
        self.held, self.store, self.ensure_csrf, self.today = held, store, ensure_csrf, today

    # ---------------------------------------------------------------- reading the held file

    def hold_options(self, owner_id: str, upload_id: str, kind: str) -> None:
        self.held().update_fields(owner_id, upload_id, kind=kind, sales_options=PipelineOptions())

    def options(self, record: Any) -> PipelineOptions:
        return record.sales_options if isinstance(record.sales_options, PipelineOptions) else PipelineOptions()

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
        return read_targets(record.data, self.accelerators(record))

    def analysis(self, record: Any, result: Any) -> dict[str, Any]:
        if record.kind == "cashflow":
            return analyze_cashflow(result)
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
        html = render_template("check_docs.html", page="financials", record=record, result=result, analysis=analysis, ready=ready,
                               kind_name=DOC_NAMES[record.kind], scope=SCOPE[record.kind], questions=questions, error=error,
                               currencies=CURRENCIES, held_until=self.held().remaining_seconds(record), pdf_note=record.pdf)
        return make_response(html, status)

    def answers(self, record: Any) -> Any:
        currency = request.form.get("currency", "")
        if currency:
            if currency not in CURRENCIES:
                return self.render_check(record, 400, "That currency is not one Solwise reads. Nothing was changed.")
            record = self.held().update_fields(g.user.id, record.upload_id, currency=currency) or record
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
        report = {"kind": record.kind, "currency": record.currency, "analysis": self.analysis(record, result), "unread": list(result.unread),
                  "checks": {"label": checks} if checks else None, "source_note": record.filename or ""}
        label = record.business_label or DOC_NAMES[record.kind]
        try:
            doc_id = self.store().save(g.user.id, record.kind, label, record.sha256, report)
        except DocumentLimitReached:
            return self.render_check(record, 400, "You have reached the limit of saved reports. Delete one to add another.")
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
                 else targets_tiles(analysis, currency))
        view = {"months": cashflow_months(analysis, currency) if kind == "cashflow" else [], "tiles": tiles, "funnel": funnel(analysis, currency) if kind == "pipeline" else [], "reps": rep_rows(analysis, currency) if kind == "targets" else [],
                "owners": owner_rows(analysis, currency) if kind == "pipeline" else [], "team": team_rows(analysis, currency) if kind == "targets" else []}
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
            {"label": "Months that add up", "value": f"{len(ok)} of {len(months)}",
             "note": f"{len(bad)} do not add up, {len(stuck)} could not be checked", "tone": "good" if months and len(ok) == len(months) else "bad" if bad else "warn"},
            {"label": "Items to check", "value": str(len(a["flags"])), "note": "listed below", "tone": "warn" if a["flags"] else "good"}]


def cashflow_months(a: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    top = max((abs(Decimal(v)) for m in a["months"] for v in (m["opening"], m["closing"]) if v is not None), default=Decimal(1)) or Decimal(1)
    words = {"balanced": "adds up", "difference": "does not add up", "incomplete": "could not be checked"}
    out = []
    for m in a["months"]:
        line = next((f["text"] for f in a["flags"] if f["period"] == m["period"] and f["code"] in ("does_not_add_up", "chain_break", "amount_unknown", "other_currency")), "")
        show = lambda key: money(m[key], currency) if m[key] is not None else "unknown"
        out.append({**{k: show(k) for k in ("opening", "closing", "operating", "investing", "financing")}, "period": m["period"], "status": m["status"],
                    "status_text": words[m["status"]], "tone": "good" if m["status"] == "balanced" else "warn",
                    "bar": f"{abs(Decimal(m['closing'])) / top * 100:.0f}" if m["closing"] is not None else "0", "line": line})
    return out
