"""Check what the AI said against what the pages actually say.

The model's answer is treated as untrusted text. Nothing from it reaches a report unless:

* it parses as the expected JSON shape
* every quote is found, word for word, in the page it cites (whitespace and Unicode form are
  normalised; case is not)
* every category is one of the six consulting categories
* it makes no claim about money lost, churn, complaints, failures or similar, and any figure
  it mentions appears in one of its own quotes

A hypothesis with even one bad citation is dropped whole, and the reason is recorded so the
user can see what was rejected. Hypotheses are capped at three; zero is a valid result.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .pages import ResearchPage, normalize_text

# The six consulting categories (ids match the service_categories seed in the database).
CATEGORIES: dict[str, str] = {
    "marketing_customer_acquisition": "Marketing & Customer Acquisition",
    "customer_retention": "Customer Retention",
    "revenue_growth": "Revenue Growth",
    "operational_efficiency": "Operational Efficiency",
    "demand_forecasting": "Demand Forecasting",
    "pricing_optimization": "Pricing Optimization",
}

MAX_HYPOTHESES = 3
MAX_OBSERVED_SIGNALS = 6
MAX_QUESTIONS = 5
MAX_UNKNOWNS = 6
MAX_EVIDENCE_PER_HYPOTHESIS = 3
MIN_QUOTE_CHARS = 12
MAX_QUOTE_CHARS = 300
FIELD_LIMITS = {
    "description": 240,
    "why_it_might_matter": 400,
    "what_is_unverified": 300,
    "next_research_step": 240,
    "label": 160,
    "question": 200,
    "unknown": 200,
}

_CLAIM_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bchurn\w*",
        r"\bprofit\w*",
        r"\broi\b",
        r"\broas\b",
        r"\bcac\b",
        r"\bconversion rates?\b",
        r"\bbounce rates?\b",
        r"\blifetime value\b",
        r"\bmarket share\b",
        r"\bcomplain\w*",
        r"\b(?:lost|lose|loses|losing)\b[^.]{0,40}\b(?:customers?|clients?|sales|revenue|bookings?|members?|patients?|business)\b",
        r"\b(?:declin\w+|dropp\w+|plummet\w*|underperform\w*|struggl\w+|failing|failures?)\b",
    )
]
_NUMBER = r"\d(?:[\d,.]*\d)?"
_FIGURE = re.compile(rf"[$€£]\s?{_NUMBER}|{_NUMBER}\s?%|{_NUMBER}\s?(?:percent|per cent)\b", re.IGNORECASE)

STATUSES = ("completed", "completed_no_hypotheses", "no_supported_hypotheses", "insufficient_content")


class ModelOutputError(Exception):
    """The model's answer could not be used at all (not JSON, or not the expected shape)."""


@dataclass
class ValidatedOutput:
    observed_signals: list[dict[str, Any]] = field(default_factory=list)
    hypotheses: list[dict[str, Any]] = field(default_factory=list)
    verification_questions: list[str] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    proposed_hypotheses: int = 0

    @property
    def status(self) -> str:
        if self.hypotheses:
            return "completed"
        return "no_supported_hypotheses" if self.proposed_hypotheses else "completed_no_hypotheses"

    @property
    def suggested_service_categories(self) -> list[dict[str, str]]:
        seen: dict[str, str] = {}
        for hypothesis in self.hypotheses:
            seen.setdefault(hypothesis["category"], CATEGORIES[hypothesis["category"]])
        return [{"id": key, "label": label} for key, label in seen.items()]


def parse_model_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    try:
        data = json.loads(text)
    except ValueError:
        raise ModelOutputError("The AI's answer was not valid JSON.") from None
    if not isinstance(data, dict):
        raise ModelOutputError("The AI's answer was not a JSON object.")
    return data


def _text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned if cleaned and len(cleaned) <= limit else None


def _claim_problem(text: str, quotes: str) -> str | None:
    for pattern in _CLAIM_PATTERNS:
        match = pattern.search(text)
        if match:
            return f'makes a claim about performance or loss ("{match.group(0)[:40]}")'
    compact_quotes = "".join(quotes.split())
    for match in _FIGURE.finditer(text):
        if "".join(match.group(0).split()) not in compact_quotes:
            return f'mentions a figure ("{match.group(0)[:20]}") that is not in the cited text'
    return None


def check_quote(quote: Any, source_id: Any, pages: dict[str, str]) -> tuple[str | None, str | None]:
    """(normalised quote, None) when the quote is genuinely on the cited page, else (None, reason)."""
    if not isinstance(source_id, str) or source_id not in pages:
        return None, "cites a page that was not read"
    if not isinstance(quote, str):
        return None, "has no quote"
    cleaned = normalize_text(quote)
    if len(cleaned) < MIN_QUOTE_CHARS:
        return None, "quote is too short to be evidence"
    if len(cleaned) > MAX_QUOTE_CHARS:
        return None, "quote is too long"
    if cleaned not in pages[source_id]:
        return None, "quote is not found in the cited page"
    return cleaned, None


def validate_model_output(raw: str, pages: list[ResearchPage]) -> ValidatedOutput:
    """Parse and check the model's answer. Raises ModelOutputError if it is unusable."""
    data = parse_model_json(raw)
    page_text = {page.id: normalize_text(page.text) for page in pages}
    out = ValidatedOutput()

    def reject(kind: str, index: int, reason: str) -> None:
        out.rejected.append({"kind": kind, "index": index + 1, "reason": reason})

    signals = data.get("observed_signals", [])
    hypotheses = data.get("hypotheses", [])
    if not isinstance(signals, list) or not isinstance(hypotheses, list):
        raise ModelOutputError("The AI's answer did not have the expected structure.")

    for index, item in enumerate(signals):
        if len(out.observed_signals) >= MAX_OBSERVED_SIGNALS:
            break
        if not isinstance(item, dict):
            reject("observed_signal", index, "is not an object")
            continue
        quote, problem = check_quote(item.get("quote"), item.get("source_id"), page_text)
        label = _text(item.get("label"), FIELD_LIMITS["label"])
        if quote is None:
            reject("observed_signal", index, problem or "has a bad quote")
        elif label is None:
            reject("observed_signal", index, "has a missing or over-long label")
        elif (claim := _claim_problem(label, quote)) is not None:
            reject("observed_signal", index, claim)
        else:
            out.observed_signals.append(
                {"origin": "page_quote", "page_id": item["source_id"], "label": label, "quote": quote}
            )

    out.proposed_hypotheses = len(hypotheses)
    seen_descriptions: set[str] = set()
    for index, item in enumerate(hypotheses):
        if len(out.hypotheses) >= MAX_HYPOTHESES:
            reject("hypothesis", index, "more than three hypotheses were proposed")
            continue
        accepted, problem = _check_hypothesis(item, page_text)
        if accepted is None:
            reject("hypothesis", index, problem or "is not valid")
        elif accepted["description"].lower() in seen_descriptions:
            reject("hypothesis", index, "repeats an earlier hypothesis")
        else:
            seen_descriptions.add(accepted["description"].lower())
            out.hypotheses.append(accepted)

    for key, target, limit, cap in (
        ("verification_questions", out.verification_questions, FIELD_LIMITS["question"], MAX_QUESTIONS),
        ("unknowns", out.unknowns, FIELD_LIMITS["unknown"], MAX_UNKNOWNS),
    ):
        values = data.get(key, [])
        if not isinstance(values, list):
            raise ModelOutputError("The AI's answer did not have the expected structure.")
        for index, value in enumerate(values):
            cleaned = _text(value, limit)
            if cleaned is None:
                reject(key, index, "is empty, over-long or not text")
            elif (claim := _claim_problem(cleaned, "")) is not None:
                reject(key, index, claim)
            elif len(target) < cap and cleaned not in target:
                target.append(cleaned)
    return out


def _check_hypothesis(item: Any, page_text: dict[str, str]) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(item, dict):
        return None, "is not an object"
    category = item.get("category")
    if category not in CATEGORIES:
        return None, "uses a category that is not one of the six"
    fields: dict[str, str] = {}
    for name in ("description", "why_it_might_matter", "what_is_unverified", "next_research_step"):
        value = _text(item.get(name), FIELD_LIMITS[name])
        if value is None:
            return None, f"has a missing or over-long {name.replace('_', ' ')}"
        fields[name] = value
    evidence_in = item.get("evidence")
    if not isinstance(evidence_in, list) or not 1 <= len(evidence_in) <= MAX_EVIDENCE_PER_HYPOTHESIS:
        return None, "needs between one and three pieces of evidence"
    evidence = []
    for entry in evidence_in:
        if not isinstance(entry, dict):
            return None, "has evidence that is not an object"
        quote, problem = check_quote(entry.get("quote"), entry.get("source_id"), page_text)
        if quote is None:
            return None, f"has evidence that {problem}"
        evidence.append({"page_id": entry["source_id"], "quote": quote})
    quotes = " ".join(entry["quote"] for entry in evidence)
    for name, value in fields.items():
        claim = _claim_problem(value, quotes)
        if claim is not None:
            return None, f"{name.replace('_', ' ')} {claim}"
    return {
        "description": fields["description"],
        "category": category,
        "category_label": CATEGORIES[category],
        "evidence": evidence,
        "why_it_might_matter": fields["why_it_might_matter"],
        "what_is_unverified": fields["what_is_unverified"],
        "next_research_step": fields["next_research_step"],
    }, None
