"""Build what the AI second check may see, from results Python already produced. Source rows are masked cell by cell: emails,
phones, addresses and card numbers become [email] [phone] [address] [card]; in a sales file only columns mapped to a field are
sent, a customer name is [name], and every other column is [not sent]. Nothing here makes a call or reads a file again."""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from gambit.pdf_import.mask import mask_line

MAX_FIGURES = 300
SAMPLE_EDGE = 30
SAMPLE_MIDDLE = 60


@dataclass(frozen=True, slots=True)
class Facts:
    kind: str
    figures: tuple[dict[str, Any], ...]
    rows: dict[str, list[str]]      # "12" -> masked cells of file row 12
    checks: tuple[dict[str, Any], ...]
    counts: dict[str, Any]
    sampled: str                    # plain words: "all 40 lines" or "a sample of 120 of 9,000 lines"
    valid_refs: frozenset[str] = field(default_factory=frozenset)

    def to_prompt(self) -> str:
        return json.dumps({"file_kind": self.kind, "figures": list(self.figures), "source_rows": self.rows,
                           "checks": list(self.checks), "counts": self.counts, "coverage": self.sampled},
                          ensure_ascii=False, separators=(",", ":"))

    def fitted(self, max_chars: int) -> "Facts":
        """The same view, thinned until its prompt is at most ``max_chars`` (the provider's free plan takes small requests). Totals and
        column figures always stay; the bulk lines are halved evenly and the coverage sentence says it was trimmed. Unchanged if it fits."""
        if len(self.to_prompt()) <= max_chars:
            return self
        figures, rows = list(self.figures), dict(self.rows)
        room = max_chars - 160                                    # the added coverage sentence
        total_bulk = sum(1 for f in figures if f.get("category") not in _KEEP_ALWAYS)
        while True:
            bulk = [i for i, f in enumerate(figures) if f.get("category") not in _KEEP_ALWAYS]
            if len(bulk) <= 1:
                break
            drop = set(bulk[1::2])
            figures = [f for i, f in enumerate(figures) if i not in drop]
            cited = {n for f in figures for n in f.get("rows", [])}
            rows = {k: v for k, v in self.rows.items() if int(k) in cited}
            if len(Facts(self.kind, tuple(figures), rows, self.checks, self.counts, self.sampled).to_prompt()) <= room:
                break
        sent = sum(1 for f in figures if f.get("category") not in _KEEP_ALWAYS)
        note = f"{self.sampled}; trimmed to fit the AI's size limit, {sent} of {total_bulk} detail figures sent"
        refs = frozenset({f["id"] for f in figures} | {f"r{n}" for n in rows})
        return Facts(self.kind, tuple(figures), rows, self.checks, self.counts, note, refs)


_KEEP_ALWAYS = ("total", "column")


def _cells(grid_rows: Sequence[Sequence[str]], number: int, hide: dict[int, str] | None = None, only: set[int] | None = None) -> list[str]:
    if not 1 <= number <= len(grid_rows):
        return []
    out = []
    for index, cell in enumerate(grid_rows[number - 1]):
        if hide and index in hide:
            out.append(hide[index])
        elif only is not None and index not in only:
            out.append("[not sent]")
        else:
            out.append(mask_line(cell.strip())[:80])
    return out


def _finish(kind: str, figures: list[dict[str, Any]], rows: dict[str, list[str]], checks: list[dict[str, Any]],
            counts: dict[str, Any], sampled: str) -> Facts:
    refs = frozenset({f["id"] for f in figures} | {f"r{n}" for n in rows})
    return Facts(kind, tuple(figures), rows, tuple(checks), counts, sampled, refs)


def pl_facts(result: Any, grid_rows: Sequence[Sequence[str]]) -> Facts:
    records = [r for r in result.records if r.value_state in ("present", "explicit_zero")]
    total = len(records)
    if total > MAX_FIGURES:
        records = records[:MAX_FIGURES // 2] + records[-MAX_FIGURES // 2:]
    labels = {p.period_id: p.label for p in result.periods}
    figures, rows = [], {}
    for index, record in enumerate(records, 1):
        number = record.source.row if record.source is not None else None
        figures.append({"id": f"F{index}", "label": mask_line(record.original_label or record.account)[:80],
                        "category": record.category, "period": labels.get(record.period_id, record.period_id),
                        "value": record.amount, "rows": [number] if number else []})
        if number:
            rows[str(number)] = _cells(grid_rows, number)
    checks = [{"name": i.code, "passed": not i.blocking, "detail": i.message[:160]} for i in result.issues[:20]]
    counts = {"lines_read": total, "periods": len(result.periods), "currency": result.currency.value, "units": result.unit_scale.value}
    sampled = f"all {total} lines" if total <= MAX_FIGURES else f"a sample of {len(records)} of {total} lines"
    return _finish("profit_and_loss", figures, rows, checks, counts, sampled)


def sales_facts(result: Any, grid_rows: Sequence[Sequence[str]], seed: str) -> Facts:
    from gambit.sales_import.contracts import Field
    mapped = {index for index in result.columns}
    hide = {index: "[name]" for index, field_ in result.columns.items() if field_ is Field.CUSTOMER_NAME}
    figures: list[dict[str, Any]] = []
    rows: dict[str, list[str]] = {}
    header = result.header_row
    for index, field_ in sorted(result.columns.items()):
        heading = result.headings[index] if index < len(result.headings) else f"column {index + 1}"
        figures.append({"id": f"C{index}", "label": mask_line(heading.strip())[:60], "category": "column", "period": "",
                        "value": field_.value, "rows": [header] if header else []})
    if header:
        rows[str(header)] = _cells(grid_rows, header, hide, mapped)
    lines = list(result.lines)
    if len(lines) > 2 * SAMPLE_EDGE + SAMPLE_MIDDLE:
        middle = lines[SAMPLE_EDGE:-SAMPLE_EDGE]
        picked = random.Random(seed).sample(range(len(middle)), min(SAMPLE_MIDDLE, len(middle)))
        chosen = lines[:SAMPLE_EDGE] + [middle[i] for i in sorted(picked)] + lines[-SAMPLE_EDGE:]
    else:
        chosen = lines
    for line in chosen:
        figures.append({"id": f"S{line.source_row}{'_refund' if line.refund and result.layout == 'shopify_orders' else ''}",
                        "label": "refund line" if line.refund else "sale line", "category": "sale",
                        "period": str(line.sale_date or line.period_start or ""), "value": str(line.amount),
                        "rows": [line.source_row]})
        rows[str(line.source_row)] = _cells(grid_rows, line.source_row, hide, mapped)
    counts = result.counts
    figures += [
        {"id": "T1", "label": "net sales total", "category": "total", "period": "", "value": str(counts.net_sales), "rows": []},
        {"id": "T2", "label": "rows read", "category": "total", "period": "", "value": str(counts.rows_read), "rows": []},
    ]
    checks = [{"name": c.name, "passed": c.passed, "detail": c.detail[:160]} for c in result.checks[:20]]
    summary = {"rows_read": counts.rows_read, "rows_left_out": counts.rows_left_out, "date_from": str(counts.date_from or ""),
               "date_to": str(counts.date_to or "")}
    sampled = (f"all {len(lines)} sale lines" if len(chosen) == len(lines)
               else f"a sample of {len(chosen)} of {len(lines)} sale lines (Python checks every row)")
    return _finish("sales", figures, rows, checks, summary, sampled)


def balance_facts(view: dict[str, Any], grid_rows: Sequence[Sequence[str]]) -> Facts:
    figures, rows = [], {}
    for d, date in enumerate(view["dates"]):
        for key, metric in date["metrics"].items():
            if metric["status"] != "ok" or metric["value"] is None:
                continue
            figures.append({"id": f"B{d}_{key}", "label": key.replace("_", " "), "category": "balance", "period": date["as_at"],
                            "value": metric["value"], "rows": list(metric["evidence"])})
            for number in metric["evidence"]:
                rows.setdefault(str(number), _cells(grid_rows, number))
    checks = [{"name": f"balance_check_{d['as_at']}", "passed": d["balance_check"] == "balanced", "detail": d["balance_check"]}
              for d in view["dates"]]
    checks += [{"name": i["code"], "passed": i["severity"] != "blocking", "detail": i["message"][:160]} for i in view["issues"][:20]]
    counts = {"dates": len(view["dates"]), "currency": view["currency"], "unit_scale": view["unit_scale"]}
    return _finish("balance_sheet", figures, rows, checks, counts, f"all {len(rows)} source rows behind the figures")
