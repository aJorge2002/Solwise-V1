"""The dashboard's data, built from a verified report: KPI cards, chart geometry, ranked findings with
their calculations and source rows, and warnings.

A pure function of the report, the rule-based patterns and (optionally) a saved AI interpretation.
Nothing here calculates money: figures are the engine's own strings. Chart geometry is integer
arithmetic on minor units (cents), with no floats and no true division, so a bar can never
disagree with the figure printed beside it.
"""

from __future__ import annotations

from decimal import Decimal

from gambit.insights.glossary import terms_in
from gambit.insights.patterns import Pattern, currency_context, money_text, percent_text, report_currency


def _words(period: dict) -> str:
    """A period in the owner's words ("2024", "June 2026"); the engine label otherwise (insights.chat.period_words, imported
    lazily because chat imports this package's neighbours)."""
    from gambit.insights.chat import period_words
    return period_words(period)

CHART_WIDTH = 420
PLOT_HEIGHT = 200
PLOT_TOP = 16
MAX_EVIDENCE_LINES = 40
MAX_FINDING_CALCULATIONS = 12

KPI_SPECS = (
    ("net_revenue", "Net revenue"),
    ("total_expenses", "Total expenses (before tax)"),
    ("gross_profit", "Gross profit"),
    ("operating_profit", "Operating profit"),
    ("net_profit", "Net profit"),
    ("gross_margin", "Gross margin"),
    ("net_margin", "Net margin"),
)
SERIES = (("net_revenue", "Net revenue", "revenue"), ("total_expenses", "Total expenses", "expenses"), ("net_profit", "Net profit", "profit"))
FINDING_ORDER = ("pattern", "HYPOTHESIS", "MISSING_INFORMATION", "CALCULATION", "VERIFIED_FACT")
CLASS_LABELS = {
    "pattern": "Pattern flagged by a rule", "HYPOTHESIS": "Hypothesis to check", "MISSING_INFORMATION": "Missing information",
    "CALCULATION": "Calculated", "VERIFIED_FACT": "Checked against the file",
}


# V1 2A (2026-10-12): every finding shows five parts: finding, evidence, business impact, next action, uncertainty.
# Impact is money only when the engine already holds the figure; nothing is estimated or derived here.
IMPACT_UNKNOWN = "The impact in money is not known from this file. Solwise does not estimate one."
NO_EVIDENCE = "No figures or rows sit behind this: it is about something the file does not say."
NEXT_ACTIONS = {  # worded as something to check, never as a cause
    "net_loss": "Check your records for this period line by line, starting with the largest expense groups, to see "
                "where costs were higher than net revenue.",
    "revenue_decline": "Check your sales by month, and by product or customer, for both periods to see where the fall "
                       "happened.",
    "margin_compression": "Check whether prices, costs or the mix of what you sold changed between the two periods. "
                          "This file does not say which one moved the margin.",
    "expenses_outpace_revenue": "Check which expense groups grew most between the two periods, and whether each "
                                "increase was planned.",
    "expense_group_increase": "Check the bills and entries behind this expense group in both periods to see what "
                              "changed.",
    "HYPOTHESIS": "Check the bills and entries behind this expense group in both periods to see what changed.",
    "MISSING_INFORMATION": "Check your records for the missing information named here, and upload the file again with "
                           "it (an explicit 0 where there is none).",
    "CALCULATION": "Check this figure against your own accounts or bank records.",
    "VERIFIED_FACT": "Check that these totals are the same ones you report elsewhere, for example to your accountant.",
}
# The engine metric that IS a pattern's impact in money, found from the pattern's own metric ids.
_PATTERN_IMPACT = {"net_loss": "net_profit", "revenue_decline": "revenue_absolute_change",
                   "expense_group_increase": "expense_category_change"}
_ENGINE_IMPACT = ("revenue_absolute_change.v1", "expense_category_change.v1")  # change figures an engine finding cites


def _pattern_impact_id(pattern: Pattern) -> str | None:
    formula = _PATTERN_IMPACT.get(pattern.rule)
    ids = pattern.metric_ids
    if formula is None or not ids:
        return None
    if pattern.rule == "net_loss":
        return ids[0]  # the period's own net profit (the loss)
    if pattern.rule == "revenue_decline":  # ids: percentage change, earlier and later net revenue
        return ids[0].replace("revenue_percentage_change.v1:", "revenue_absolute_change.v1:", 1)
    # expense_group_increase: ids are the earlier and later group totals "expense_category_total.v1:<period>:<group>"
    _, older, group = ids[0].split(":", 2)
    newer = ids[1].split(":", 2)[1]
    return f"expense_category_change.v1:{older}:{newer}:{group}"


def _impact(metrics, labels, metric_id: str | None) -> dict[str, object]:
    """The business impact: the engine's own money figure when it holds one (status ok), else a plain 'not known'."""
    held = metrics.get(metric_id) if metric_id else None
    if held is None or held["status"] != "ok" or held["value_kind"] != "money":
        return {"text": IMPACT_UNKNOWN, "money": None, "metric_id": None}
    money = money_text(Decimal(str(held["value"])))
    later = labels.get(held["period_id"], held["period_id"])
    earlier = held.get("comparison_period_id")
    when = f"between {labels.get(earlier, earlier)} and {later}" if earlier else f"in {later}"
    subject = f" ({held['subject']})" if held.get("subject") else ""
    loss = " (a loss)" if held["formula_id"] == "net_profit.v1" and Decimal(str(held["value"])) < 0 else ""
    return {"text": f"{held['label']}{subject} {when}: {money}{loss}, as calculated from your file.",
            "money": money, "metric_id": held["id"]}


def pattern_parts(report: dict[str, object], pattern: Pattern) -> dict[str, object]:
    """Impact, next action and uncertainty of one rule-based pattern (shared by the report and the dashboard)."""
    with currency_context(report_currency(report)):
        metrics = {m["id"]: m for m in report["metrics"]}  # type: ignore[index, union-attr]
        labels = {p["period_id"]: p["label"] for p in report["reporting_periods"]}  # type: ignore[union-attr, index]
        return {"impact": _impact(metrics, labels, _pattern_impact_id(pattern)),
                "next_action": NEXT_ACTIONS[pattern.rule], "uncertainty": pattern.rule_text}


UNIT_WORDS = {1: ("exact amounts", None), 1_000: ("thousands", "1,000"), 1_000_000: ("millions", "1,000,000")}
MAX_KNOWN_FIGURES = 40
MAX_KNOWN_SOURCES = 6


def units_disclosure(report: dict[str, object] | None) -> dict[str, object]:
    """The units this report's amounts were read in, only when the saved report reliably records them.

    ``snapshot.unit_scale`` is the scale the engine applied to every amount (it is part of the verified report). Anything
    else there (absent, not an integer, not 1, 1,000 or 1,000,000, a bool or a string) is treated as not recorded. The
    answer is never inferred from the size of the numbers. Whether the owner chose the scale or the file declared it is
    not saved, so this says only what the amounts were read as.
    """
    snapshot = report.get("snapshot") if isinstance(report, dict) else None
    scale = snapshot.get("unit_scale") if isinstance(snapshot, dict) else None
    if isinstance(scale, bool) or not isinstance(scale, int) or scale not in UNIT_WORDS:
        return {"known": False, "scale": None, "name": "", "short": "Original units not recorded",
                "text": "The units this file was read in are not recorded with this report, and Solwise does not infer them from the "
                        "size of the numbers. Figures are shown as stored."}
    name, factor = UNIT_WORDS[scale]
    if factor is None:
        text = "Amounts in your file were read as exact amounts: no scaling was applied. Every figure here is in whole dollars."
        short = "Read as exact amounts"
    else:
        text = (f"Amounts in your file were read as {name}: each value in the file was multiplied by {factor}, and every figure here "
                "is in whole dollars after that.")
        short = f"Read as {name} (\u00d7{factor})"
    return {"known": True, "scale": scale, "name": name, "short": short, "text": text}


def _known_figures(report, metrics, labels, analysed_ids: set[str], owner_refs: dict[str, str] | None = None) -> list[dict[str, object]]:
    """Amounts the engine DID calculate that no summary card shows, so a partial statement still shows what it supports.

    Only metrics with status ok are listed, each as the engine's own value with its formula and source rows. Single-period
    money metrics only; nothing is recalculated here and nothing that is missing appears.
    """
    card_formulas = {formula for formula, _ in KPI_SPECS}
    out: list[dict[str, object]] = []
    for metric in report["metrics"]:  # type: ignore[union-attr]
        formula = str(metric["formula_id"]).removesuffix(".v1")
        if (metric["status"] != "ok" or metric.get("comparison_period_id") or metric["value_kind"] != "money"
                or formula in card_formulas or metric["period_id"] not in analysed_ids):
            continue
        calc = _calculations(report, metrics, [metric["id"]], labels)[0]
        rows = _line_evidence(report, metrics, [f"metric:{metric['id']}"])[:MAX_KNOWN_SOURCES]
        out.append({
            "label": metric["label"], "subject": metric["subject"] or "", "period": calc["period"], "value": calc["value"],
            "formula": calc["formula"], "metric_id": metric["id"],
            "sources": [{"source_ref": (owner_refs or {}).get(r["line_id"], r["source_ref"]), "period": labels.get(r["period_id"], r["period_id"]), "account": r["account"],
                         "category": r["category"], "amount": r["amount"]} for r in rows],
        })
    return out[:MAX_KNOWN_FIGURES]


def _minor(value: str) -> int:
    return int((Decimal(value) * 100).to_integral_value())


def _display(metric: dict[str, object]) -> str:
    if metric["value_kind"] == "flag":
        return "Yes" if metric["value"] else "No"
    value = Decimal(str(metric["value"]))
    return money_text(value) if metric["value_kind"] == "money" else percent_text(value)


def _metric(metrics: dict[str, dict[str, object]], formula: str, period: str, cmp: str | None = None) -> dict[str, object] | None:
    return metrics.get(f"{formula}.v1:{cmp}:{period}" if cmp else f"{formula}.v1:{period}")


def _kpis(report, metrics, periods, latest) -> list[dict[str, object]]:
    cards = []
    previous = periods[-2] if len(periods) > 1 else None
    for formula, label in KPI_SPECS:
        metric = _metric(metrics, formula, latest["period_id"])
        card: dict[str, object] = {"label": label, "available": False, "display": "Not available", "reason": "", "change": "",
                                   "metric_id": metric["id"] if metric else None}
        if metric is not None and metric["status"] == "ok":
            card.update(available=True, display=_display(metric))
            if formula == "net_revenue" and previous is not None:
                pct = _metric(metrics, "revenue_percentage_change", latest["period_id"], previous["period_id"])
                if pct is not None and pct["status"] == "ok":
                    value = Decimal(str(pct["value"]))
                    sign = "+" if value >= 0 else "-"
                    card["change"] = f"{sign}{percent_text(abs(value))} vs {_words(previous)}"
        elif metric is not None:
            card["reason"] = str(metric.get("reason") or "This figure could not be calculated from the file.")
        else:
            card["reason"] = "This figure is not part of the report."
        cards.append(card)
    return cards


def _period_chart(metrics, periods) -> dict[str, object]:
    values: dict[tuple[str, str], int | None] = {}
    for period in periods:
        for formula, _, _ in SERIES:
            metric = _metric(metrics, formula, period["period_id"])
            values[(period["period_id"], formula)] = _minor(metric["value"]) if metric and metric["status"] == "ok" else None
    present = [v for v in values.values() if v is not None]
    top = max([v for v in present if v > 0], default=0)
    bottom = max([-v for v in present if v < 0], default=0)
    span = top + bottom or 1  # one scale for every bar: the whole range from the biggest gain to the biggest loss
    baseline = PLOT_TOP + PLOT_HEIGHT * top // span
    group_w = CHART_WIDTH // max(1, len(periods))
    bar_w = max(8, min(56, (group_w - 24) // len(SERIES)))
    groups, header, rows = [], ["Period"] + [name for _, name, _ in SERIES], []
    for index, period in enumerate(periods):
        origin = index * group_w + (group_w - bar_w * len(SERIES)) // 2
        bars, row = [], [period["label"]]
        for position, (formula, name, css) in enumerate(SERIES):
            metric = _metric(metrics, formula, period["period_id"])
            minor = values[(period["period_id"], formula)]
            row.append(_display(metric) if minor is not None else "Not available")
            if minor is None:
                continue
            extent = PLOT_HEIGHT * abs(minor) // span
            negative = minor < 0
            bars.append({
                "series": name, "css": css, "period": period["label"], "display": _display(metric), "negative": negative,
                "x": origin + position * bar_w, "width": bar_w - 4, "height": extent,
                "y": baseline if negative else baseline - extent,
            })
        groups.append({"label": period["label"], "short": period["end_date"], "bars": bars, "center": index * group_w + group_w // 2})
        rows.append(row)
    return {"groups": groups, "baseline": baseline, "plot_height": PLOT_HEIGHT, "width": CHART_WIDTH,
            "height": PLOT_TOP + PLOT_HEIGHT + 40,
            "table": {"header": header, "rows": rows}, "series": [(name, css) for _, name, css in SERIES]}


def _plain_group(subject: object) -> str:
    """'Marketing Expense (opex)' -> 'Marketing Expense': the engine's grouping tag is internal, not the owner's word."""
    text = str(subject or "")
    return text[: text.rindex(" (")] if text.endswith(")") and " (" in text else text


def _expense_chart(metrics, latest) -> dict[str, object]:
    prefix = f"expense_category_total.v1:{latest['period_id']}:"
    groups = []
    for metric_id, metric in metrics.items():
        if metric_id.startswith(prefix) and metric["status"] == "ok" and _minor(metric["value"]) != 0:  # a zero group is an empty bar
            share = metrics.get(f"expense_category_contribution.v1:{latest['period_id']}:{metric_id[len(prefix):]}")
            groups.append((_minor(metric["value"]), metric, share))
    groups.sort(key=lambda g: (-g[0], str(g[1]["subject"])))
    biggest = groups[0][0] if groups and groups[0][0] > 0 else 1
    return {
        "period": _words(latest),
        "groups": [{
            "label": _plain_group(metric["subject"]), "display": _display(metric), "metric_id": metric["id"],
            "share": _display(share) if share is not None and share["status"] == "ok" else "",
            "percent_width": max(0, min(100, minor * 100 // biggest)),
        } for minor, metric, share in groups],
    }


def _line_evidence(report, metrics, refs: list[str]) -> list[dict[str, object]]:
    """Source rows behind a list of references: ``line:`` directly, ``metric:`` through its own references."""
    lines = report["provenance_summary"]["lines"]  # type: ignore[index]
    seen_metrics: set[str] = set()
    line_ids: list[str] = []

    def walk(ref: str) -> None:
        kind, _, value = ref.partition(":")
        if kind == "line":
            if value not in line_ids:
                line_ids.append(value)
        elif kind == "metric" and value not in seen_metrics and value in metrics:
            seen_metrics.add(value)
            for inner in metrics[value]["evidence_refs"]:
                walk(inner)

    for ref in refs:
        walk(ref)
    out = []
    for line_id in sorted(line_ids)[:MAX_EVIDENCE_LINES]:
        line = lines[line_id]
        out.append({"line_id": line_id, "source_ref": line["source_ref"], "period_id": line["period_id"],
                    "account": line["account"], "category": line["category"] or line["original_category"],
                    "role": line["line_role"], "amount": line["amount"] if line["amount"] is not None else "not provided"})
    return out


def line_evidence(report: dict[str, object], metric_ids: list[str], owner_refs: dict[str, str] | None = None) -> list[dict[str, object]]:
    """The source lines behind some engine figures, each named by its place in the owner's own file when ``owner_refs`` has it
    (the same rows a report finding shows). For the Overview's evidence panel (2026-10-20)."""
    metrics = {m["id"]: m for m in report["metrics"]}  # type: ignore[index, union-attr]
    with currency_context(report_currency(report)):
        rows = _line_evidence(report, metrics, [f"metric:{m}" for m in metric_ids])
    for row in rows:
        row["source_ref"] = (owner_refs or {}).get(row["line_id"], row["source_ref"])
    return rows


def _calculations(report, metrics, metric_ids, period_labels) -> list[dict[str, object]]:
    formulas = report["provenance_summary"]["formulas"]  # type: ignore[index]
    out = []
    for metric_id in metric_ids[:MAX_FINDING_CALCULATIONS]:
        metric = metrics.get(metric_id)
        if metric is None:
            continue
        formula = formulas.get(metric["formula_id"], {})
        out.append({
            "label": metric["label"], "subject": metric["subject"], "period": period_labels.get(metric["period_id"], metric["period_id"]),
            "value": _display(metric) if metric["status"] == "ok" else f"Not available ({metric['status']})",
            "formula": formula.get("expression", ""), "metric_id": metric_id,
        })
    return out


_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December")


def _span(periods: list) -> str | None:
    """The analysed periods in an owner's words: "2024 and 2025", "12 months, January to December 2025", "March 2025"."""
    if not periods:
        return None
    s, e = periods[0]["start_date"], periods[-1]["end_date"]
    whole_years = all(p["start_date"][5:] == "01-01" and p["end_date"][5:] == "12-31"
                      and p["start_date"][:4] == p["end_date"][:4] for p in periods)
    months = all(p["start_date"][8:] == "01" and p["start_date"][:7] == p["end_date"][:7] for p in periods)
    if whole_years:
        names = [p["start_date"][:4] for p in periods]
    elif months:
        first = f"{_MONTH_NAMES[int(s[5:7]) - 1]} {s[:4]}"
        last = f"{_MONTH_NAMES[int(e[5:7]) - 1]} {e[:4]}"
        if len(periods) == 1:
            return first
        if s[:4] == e[:4]:
            return f"{len(periods)} months, {_MONTH_NAMES[int(s[5:7]) - 1]} to {last}"
        return f"{len(periods)} months, {first} to {last}"
    else:
        names = [p["label"] for p in periods]
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return f"{names[0]} to {names[-1]}"


def build_dashboard(report: dict[str, object], patterns: list[Pattern], interpretation: dict[str, object] | None = None,
                    owner_refs: dict[str, str] | None = None) -> dict[str, object]:
    """``owner_refs`` (V1 2A): {line id: where it is in the owner's own file}, given by the web layer from the stored
    sources. With it, every evidence row names the owner's cell instead of the converted file's row."""
    with currency_context(report_currency(report)):  # 2026-10-12: figures in the report's own currency
        dashboard = _build_dashboard(report, patterns, interpretation, owner_refs)
    if owner_refs is not None:
        for row in (e for f in dashboard["findings"] for e in f["evidence"]):  # type: ignore[union-attr]
            row["source_ref"] = owner_refs.get(row["line_id"], row["source_ref"])
    return dashboard


def _build_dashboard(report: dict[str, object], patterns: list[Pattern], interpretation: dict[str, object] | None = None,
                     owner_refs: dict[str, str] | None = None) -> dict[str, object]:
    metrics = {m["id"]: m for m in report["metrics"]}  # type: ignore[index, union-attr]
    all_periods = sorted(report["reporting_periods"], key=lambda p: (p["start_date"], p["end_date"]))  # type: ignore[arg-type, index]
    periods = [p for p in all_periods if p["status"] == "analyzed"]
    labels = {p["period_id"]: p["label"] for p in all_periods}
    dashboard: dict[str, object] = {
        "business_label": report["business_label"], "status": report["result_status"], "generated_at": report["generated_at"],
        "periods": [{"label": p["label"], "type": p["period_type"], "basis": p["accounting_basis"], "status": p["status"],
                     "blocked_by": p["blocked_by"]} for p in all_periods],
        "span": _span(periods),
        "limitations": list(report["limitations"]), "explanation": list(report["explanation"]),  # type: ignore[arg-type]
        "kpis": [], "period_chart": None, "expense_chart": None, "latest_period": None,
        "interpretation": interpretation, "units": units_disclosure(report),
        "known_figures": _known_figures(report, metrics, labels, {p["period_id"] for p in periods}, owner_refs),
    }
    if periods:
        latest = periods[-1]
        dashboard.update(
            latest_period=_words(latest), kpis=_kpis(report, metrics, periods, latest),
            period_chart=_period_chart(metrics, periods), expense_chart=_expense_chart(metrics, latest),
        )

    findings: list[dict[str, object]] = []
    for pattern in patterns:
        findings.append({
            "id": pattern.id, "kind": "pattern", "rule": pattern.rule, "class_label": CLASS_LABELS["pattern"],
            "severity": pattern.severity, "text": pattern.text, "note": pattern.rule_text, "status": "rule",
            "calculations": _calculations(report, metrics, list(pattern.metric_ids), labels),
            "evidence": _line_evidence(report, metrics, [f"metric:{m}" for m in pattern.metric_ids]),
            "impact": _impact(metrics, labels, _pattern_impact_id(pattern)),
            "next_action": NEXT_ACTIONS[pattern.rule], "uncertainty": pattern.rule_text,
        })
    for finding in report["findings"]:  # type: ignore[union-attr]
        kind = finding["classification"]
        change = next((m for m in finding["metric_ids"] if m.startswith(_ENGINE_IMPACT)), None)
        findings.append({
            "id": finding["id"], "kind": kind, "rule": None, "class_label": CLASS_LABELS.get(kind, kind), "severity": "",
            "text": finding["text"], "note": " ".join(finding["limitations"]), "status": finding["status"],
            "calculations": _calculations(report, metrics, list(finding["metric_ids"]), labels),
            "evidence": _line_evidence(report, metrics, list(finding["evidence_refs"])),
            "impact": _impact(metrics, labels, change),
            "next_action": NEXT_ACTIONS.get(kind, NEXT_ACTIONS["CALCULATION"]), "uncertainty": " ".join(finding["limitations"]),
        })
    for f in findings:
        f["evidence_note"] = "" if f["calculations"] or f["evidence"] else NO_EVIDENCE
    rank = {name: i for i, name in enumerate(FINDING_ORDER)}
    findings = [f for _, f in sorted(enumerate(findings), key=lambda pair: (rank.get(pair[1]["kind"], 99), pair[0]))]
    dashboard["findings"] = findings

    warnings: list[dict[str, str]] = []
    for entry in report["missing_information"]:  # type: ignore[union-attr]
        period = labels.get(entry.get("period_id") or "", "")
        warnings.append({"level": "missing", "text": f"{period}: {entry['label']}. {entry['reason']}".strip(": "),
                         "period": period})
    for issue in report["validation_summary"]["issues"]:  # type: ignore[index]
        if issue["severity"] in ("warning", "info"):
            warnings.append({"level": issue["severity"], "text": issue["explanation"], "period": labels.get(issue["period_id"] or "", "")})
    dashboard["warnings"] = warnings
    dashboard["glossary"] = terms_in(_page_texts(dashboard))  # V1 2A: fixed explanations of the words this page uses
    return dashboard


def _page_texts(dashboard: dict[str, object]) -> list[object]:
    texts: list[object] = [dashboard["units"]["text"], *dashboard["limitations"], *dashboard["explanation"]]  # type: ignore[index, misc]
    texts += [card["label"] for card in dashboard["kpis"]] + [card["reason"] for card in dashboard["kpis"]]  # type: ignore[index, union-attr]
    texts += [k["label"] for k in dashboard["known_figures"]]  # type: ignore[index, union-attr]
    texts += [w["text"] for w in dashboard["warnings"]]  # type: ignore[index, union-attr]
    for f in dashboard["findings"]:  # type: ignore[union-attr]
        texts += [f["text"], f["impact"]["text"], f["next_action"], f["uncertainty"], f["evidence_note"]]
        texts += [c["label"] for c in f["calculations"]] + [e["account"] for e in f["evidence"]]
    for row in (dashboard["period_chart"] or {}).get("table", {}).get("header", []):  # type: ignore[union-attr]
        texts.append(row)
    return texts
