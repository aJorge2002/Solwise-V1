"""What is left to do on the sales check page, in order (G1, 2026-10-13). Built only from what the importer already worked
out (the result), so it never reads the file and quotes nothing from it. Each open step links to the control that fixes it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from gambit.sales_import import Field, SalesKind

KIND_HREF = "#sales-questions-title"
COLUMNS_HREF = "#check-columns"
PROBLEMS_HREF = "#sales-problems-title"


@dataclass(frozen=True, slots=True)
class CheckStep:
    label: str
    done: bool
    href: str


def sales_steps(result: Any, overlap_open: bool) -> list[CheckStep]:
    """Every step to analyse a sales file, done or open, in the order the owner should do them. The last is the button."""
    mapped = set(result.columns.values())
    steps: list[CheckStep] = []
    asked = {q.question_id: q for q in result.questions if q.blocking}
    steps.append(CheckStep("Say what kind of sales file this is (one row per sale, or per customer for a period)",
                           "kind" not in asked, KIND_HREF))
    # a role two headings named equally is one question below ("Answer: Which column..."), not a whole matching step
    if result.kind is not SalesKind.SUMMARY and "pick_sale_date" not in asked:
        steps.append(CheckStep("Match the column with the date of each sale", Field.SALE_DATE in mapped, COLUMNS_HREF))
    if "pick_amount" not in asked:
        steps.append(CheckStep("Match the column with the amount of each sale", Field.AMOUNT in mapped, COLUMNS_HREF))
    if "many_unreadable_rows" in result.hard_to_read:
        steps.append(CheckStep(f"Check the {result.counts.unreadable} rows that could not be read (usually a wrong date or "
                               "amount column, or a different date order)", False, PROBLEMS_HREF))
    for question_id, question in asked.items():
        if question_id != "kind":
            steps.append(CheckStep(f"Answer: {question.prompt}", False, KIND_HREF))
    if overlap_open:
        steps.append(CheckStep("Say what to do about the earlier upload with overlapping dates (overlap)", False, KIND_HREF))
    ready = all(step.done for step in steps)
    steps.append(CheckStep("Press \u201cLooks right, analyse\u201d", ready, "#sales-analyse-title"))
    return steps
