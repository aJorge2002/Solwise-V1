"""Builders for synthetic financial statements and fake AI models used by the insights and upload tests.
Everything here is fictional; no real business or customer data."""

from __future__ import annotations

import json

from gambit.books.report import analyze_to_report

HEADER = "period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis"


def statement(*years: tuple[int, str, str, dict[str, str]], extra_rows: tuple[str, ...] = ()) -> bytes:
    """A long-format P&L: one (year, revenue, cogs, {opex group: amount}) tuple per period.
    Amounts are decimal text such as "100000.00"; a cogs of "" leaves the line out (missing, not zero)."""
    rows = [HEADER]
    for year, revenue, cogs, opex in years:
        start, end = f"{year}-01-01", f"{year}-12-31"
        rows.append(f"{start},{end},Sales,Revenue,Sales,{revenue},USD,1,detail,accrual")
        # The engine never treats a missing line as zero, so a statement that wants net revenue and net
        # profit must state these as explicit zeros.
        rows.append(f"{start},{end},Refunds,Revenue adjustments,Refunds,0.00,USD,1,detail,accrual")
        rows.append(f"{start},{end},Other income,Other income,Other income,0.00,USD,1,detail,accrual")
        rows.append(f"{start},{end},Other expenses,Other expenses,Other expenses,0.00,USD,1,detail,accrual")
        rows.append(f"{start},{end},Income tax,Tax,Income tax,0.00,USD,1,detail,accrual")
        if cogs:
            rows.append(f"{start},{end},Materials,Cost of goods sold,Materials,{cogs},USD,1,detail,accrual")
        for group, amount in opex.items():
            rows.append(f"{start},{end},{group},Operating expenses,{group},{amount},USD,1,detail,accrual")
    rows.extend(extra_rows)
    return ("\n".join(rows) + "\n").encode("utf-8")


# A declining, margin-squeezed business: net revenue -10%, payroll +50%.
DECLINING = statement(
    (2023, "100000.00", "40000.00", {"Payroll": "20000.00", "Marketing": "10000.00"}),
    (2024, "90000.00", "45000.00", {"Payroll": "30000.00", "Marketing": "10000.00"}),
)

# A steady business: nothing here should be flagged.
STEADY = statement(
    (2023, "100000.00", "40000.00", {"Payroll": "20000.00", "Marketing": "10000.00"}),
    (2024, "104000.00", "41600.00", {"Payroll": "20800.00", "Marketing": "10400.00"}),
)

LOSS = statement(
    (2023, "100000.00", "40000.00", {"Payroll": "20000.00"}),
    (2024, "60000.00", "40000.00", {"Payroll": "30000.00"}),
)

SINGLE_PERIOD = statement((2024, "104000.00", "41600.00", {"Payroll": "20800.00"}))

NO_COGS = statement((2023, "100000.00", "", {"Payroll": "20000.00"}), (2024, "110000.00", "", {"Payroll": "21000.00"}))


def report_for(data: bytes, label: str = "Fictional Co") -> dict[str, object]:
    return analyze_to_report(data, business_label=label, generated_at="2026-01-01T00:00:00+00:00")


def metric(report: dict[str, object], metric_id: str) -> dict[str, object]:
    return next(m for m in report["metrics"] if m["id"] == metric_id)  # type: ignore[index, union-attr]


class FakeInsightModel:
    """Stands in for GroqClient: returns a scripted reply, records every call, and reports token usage."""

    def __init__(self, reply=None, *, error: Exception | None = None, usage=None):
        self.reply = reply
        self.error = error
        self.usage = None
        self._usage = usage if usage is not None else {"prompt_tokens": 1500, "completion_tokens": 500, "total_tokens": 2000}
        self.calls: list[dict[str, object]] = []

    def generate_json(self, system_instruction, prompt, *, schema=None, schema_name="x", max_completion_tokens=None):
        self.calls.append({"system": system_instruction, "prompt": prompt, "schema": schema, "name": schema_name,
                           "max": max_completion_tokens})
        self.usage = None
        if self.error:
            raise self.error
        self.usage = self._usage
        reply = self.reply(prompt) if callable(self.reply) else self.reply
        return reply if isinstance(reply, str) else json.dumps(reply)


def prompt_refs(prompt: str) -> dict:
    """(label, period label, subject) -> ref, read back from the prompt the model was given."""
    return {(m["label"], m["period"], m.get("subject")): m["ref"] for m in json.loads(prompt)["metrics"]}


def grounded_reply(prompt: str) -> dict:
    """A well-behaved model answer about the DECLINING statement: every figure is quoted from the data."""
    r = prompt_refs(prompt)
    old, new = "2023-01-01 to 2023-12-31", "2024-01-01 to 2024-12-31"
    return {
        "summary": "Net revenue fell while expenses rose, so profit margins narrowed.",
        "items": [
            {"kind": "trend", "certainty": "calculated", "cites": [r[("Net revenue", old, None)], r[("Net revenue", new, None)]],
             "text": "Net revenue went from $100,000.00 to $90,000.00."},
            {"kind": "concern", "certainty": "hypothesis", "cites": [r[("Net margin", new, None)]],
             "text": "Net margin was 5.56% in the later period, which may be worth investigating."},
            {"kind": "recommendation", "certainty": "calculated", "cites": [r[("Net margin", new, None)]],
             "text": "Check what drove the lower margin before changing prices."},
        ],
    }
