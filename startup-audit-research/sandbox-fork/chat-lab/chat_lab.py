"""EXPERIMENTAL chat lab: can report chat do honest arithmetic? Synthetic figures only; no application change.

Question (main-app boundary probes P11-P12): the production checker refuses any number the engine did not precompute, so a
correct "payroll and rent together" or "payroll as a share of revenue" is hidden. Is there a design that answers those
without letting wrong arithmetic through?

Methods compared on the same cases:
  B0  production number-membership check (interpret._grounded, copied from Solwise V2 @ bd9c064, extracted by AST)
  B1  B0 plus production meaning binding (chat.bound, same copy)
  N   naive relaxation: accept a number if it equals ANY sum, difference or ratio of the cited figures
  P   proposal, "derive contract": the model never writes a digit. It returns a sentence template with {result} and a
      derivation {op, of:[figure ids]}; Solwise checks the derivation is meaningful, computes it in Decimal, writes the
      number into the template, and binds the template's metric, period and direction words to the operands.

Run:  python chat_lab.py      Writes chat_results.json. Dependency-free. Fixed seed.
Signed: Claude - Claude Opus 5.5.
"""
from __future__ import annotations

import ast
import hashlib
import json
import random
import re
import sys
import unittest
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from fractions import Fraction
from itertools import combinations, permutations
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
D = Decimal
CENT, BP = D("0.01"), D("0.01")


# ---------------------------------------------------------------- the production code, fingerprinted and extracted


def _verify_baseline() -> None:
    manifest = json.loads((ROOT / "baseline" / "manifest.json").read_text(encoding="utf-8"))
    for f in manifest["files"]:
        digest = hashlib.sha256((ROOT / "baseline" / f["name"]).read_bytes()).hexdigest()
        if digest != f["sha256"]:
            raise SystemExit(f"baseline {f['name']} changed (sha256 {digest[:12]} != {f['sha256'][:12]}); refusing to run")


def _pick(path: str, names: set[str]) -> list[ast.stmt]:
    tree = ast.parse((ROOT / "baseline" / path).read_text(encoding="utf-8-sig"))
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names:
            out.append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id in names for t in targets):
                out.append(node)
    return out


def load_production():
    _verify_baseline()
    glossary_ns: dict = {"re": re}
    exec(compile(ast.fix_missing_locations(ast.Module(body=_pick("glossary.py", {"GLOSSARY"}), type_ignores=[])),
                 "<glossary>", "exec"), glossary_ns)
    body = [ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)]
    body += _pick("interpret.py", {"Ref", "_NUMBER", "_LINKISH", "_CENT", "_numbers", "_grounded", "_percent_variants"})
    body += _pick("chat.py", {"Meaning", "_METRIC_TERMS", "_SALES_TERMS_NAMED", "_UP", "_DOWN", "_NEGATIVE", "_norm",
                              "_has_phrase", "bound"})
    ns = dict(re=re, Decimal=D, InvalidOperation=InvalidOperation, ROUND_HALF_EVEN=ROUND_HALF_EVEN, dataclass=dataclass,
              field=field, Sequence=Sequence, glossary=SimpleNamespace(GLOSSARY=glossary_ns["GLOSSARY"]),
              ChatInput=object)
    exec(compile(ast.fix_missing_locations(ast.Module(body=body, type_ignores=[])), "<production>", "exec"), ns)
    if "_CENT" not in ns:
        ns["_CENT"] = CENT
    return SimpleNamespace(**ns)


PROD = load_production()


# ---------------------------------------------------------------- one synthetic report (the main app's PL-N1 key, by hand)


@dataclass(frozen=True)
class Fig:
    id: str
    label: str
    period: str            # owner words
    value: Decimal
    kind: str = "money"    # money | ratio
    subject: str = ""
    currency: str = "USD"
    start: str = ""        # ISO dates, for comparability
    end: str = ""
    parents: tuple[str, ...] = ()   # labels this figure is part of (a total that already includes it)

    @property
    def change(self) -> bool:
        return "change" in self.label.casefold()


Y24, Y25 = ("2024-01-01", "2024-12-31"), ("2025-01-01", "2025-12-31")
H1 = ("2026-01-01", "2026-06-30")
OPEX_PARENTS = ("Operating expenses", "Total expenses (before tax)")
FIGS = [
    Fig("m1", "Net revenue", "2025", D("242500.00"), start=Y25[0], end=Y25[1]),
    Fig("m2", "Net revenue", "2024", D("224000.00"), start=Y24[0], end=Y24[1]),
    Fig("m3", "Gross profit", "2025", D("140249.50"), start=Y25[0], end=Y25[1]),
    Fig("m4", "Operating profit", "2025", D("58749.51"), start=Y25[0], end=Y25[1]),
    Fig("m5", "Net profit", "2025", D("46849.51"), start=Y25[0], end=Y25[1]),
    Fig("m6", "Net profit", "2024", D("38800.00"), start=Y24[0], end=Y24[1]),
    Fig("m7", "Gross margin", "2025", D("0.578348"), kind="ratio", start=Y25[0], end=Y25[1]),
    Fig("m8", "Operating expenses", "2025", D("81499.99"), start=Y25[0], end=Y25[1], parents=("Total expenses (before tax)",)),
    Fig("m9", "Total expenses (before tax)", "2025", D("184850.49"), start=Y25[0], end=Y25[1]),
    Fig("m10", "Expense category total", "2025", D("61000.00"), subject="Payroll (opex)", start=Y25[0], end=Y25[1], parents=OPEX_PARENTS),
    Fig("m11", "Expense category total", "2025", D("18000.00"), subject="Rent (opex)", start=Y25[0], end=Y25[1], parents=OPEX_PARENTS),
    Fig("m12", "Expense category total", "2025", D("2499.99"), subject="Software (opex)", start=Y25[0], end=Y25[1], parents=OPEX_PARENTS),
    Fig("m13", "Expense category total", "2024", D("58000.00"), subject="Payroll (opex)", start=Y24[0], end=Y24[1], parents=OPEX_PARENTS),
    Fig("m14", "Cost of goods sold", "2025", D("102250.50"), start=Y25[0], end=Y25[1], parents=("Total expenses (before tax)",)),
    Fig("m15", "Net revenue", "January to June 2026", D("130000.00"), start=H1[0], end=H1[1]),   # half year: not comparable
    Fig("m16", "Net profit", "2023", D("-5000.00"), start="2023-01-01", end="2023-12-31"),         # a loss: negative base
    Fig("s1", "Net sales", "2025", D("90000.00"), currency="GBP", start=Y25[0], end=Y25[1]),       # another currency
]
BY_ID = {f.id: f for f in FIGS}


def _p(period: str, **coeff: int) -> dict[str, int]:
    return {f"{k}@{period}": v for k, v in coeff.items()}


# The accounting identity, written once by hand (round 2): which underlying accounts each figure adds or takes away.
# Revenue R, cost of goods sold C, payroll Pa, rent Re, software So, other income OI, other expenses OE, tax T, sales S.
_NP = dict(R=1, C=-1, Pa=-1, Re=-1, So=-1, OI=1, OE=-1, T=-1)
ATOMS = {
    "m1": _p("2025", R=1), "m2": _p("2024", R=1), "m3": _p("2025", R=1, C=-1),
    "m4": _p("2025", R=1, C=-1, Pa=-1, Re=-1, So=-1), "m5": _p("2025", **_NP), "m6": _p("2024", **_NP),
    "m8": _p("2025", Pa=1, Re=1, So=1), "m9": _p("2025", C=1, Pa=1, Re=1, So=1, OE=1),
    "m10": _p("2025", Pa=1), "m11": _p("2025", Re=1), "m12": _p("2025", So=1), "m13": _p("2024", Pa=1),
    "m14": _p("2025", C=1), "m15": _p("H1-2026", R=1), "m16": _p("2023", **_NP), "s1": _p("2025", S=1),
}


def _combine(of: list[str], signs: list[int]) -> dict[str, int]:
    total: dict[str, int] = {}
    for i, sign in zip(of, signs):
        for atom, c in ATOMS[i].items():
            total[atom] = total.get(atom, 0) + sign * c
    return {a: c for a, c in total.items() if c}
PERIOD_WORDS = tuple(sorted({f.period for f in FIGS}, key=len, reverse=True))


def money_text(v: Decimal, currency: str = "USD") -> str:
    sym = {"USD": "$", "GBP": "£", "EUR": "€"}[currency]
    v = v.quantize(CENT, rounding=ROUND_HALF_EVEN)
    return f"{'-' if v < 0 else ''}{sym}{abs(v):,.2f}"


def pct_text(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(BP, rounding=ROUND_HALF_EVEN):.2f}%"


def ref_for(f: Fig):
    money = frozenset({abs(f.value)}) if f.kind == "money" else frozenset()
    percent = frozenset(PROD._percent_variants(f.value)) if f.kind == "ratio" else frozenset()
    return PROD.Ref("metric", f"{f.label} ({f.period})", f.id, None, money, percent, frozenset())


REFS = {f.id: ref_for(f) for f in FIGS}
MEANINGS = {f.id: PROD.Meaning(PROD._norm(f.label), PROD._norm(f.subject), frozenset({f.period}), f.value, f.change)
            for f in FIGS}
CHAT_INPUT = SimpleNamespace(meanings=MEANINGS, period_words=PERIOD_WORDS, refs=REFS)
YEARS = {D(y) for y in ("2023", "2024", "2025", "2026")}


# ---------------------------------------------------------------- B0, B1, N: checks on a sentence the model wrote itself


def b0(sentence: str, cites: list[str]) -> bool:
    return PROD._grounded(sentence, [REFS[c] for c in cites], YEARS, (), PERIOD_WORDS)


def b1(sentence: str, cites: list[str]) -> bool:
    return b0(sentence, cites) and PROD.bound(sentence, cites, CHAT_INPUT)


def naive(sentence: str, cites: list[str]) -> bool:
    """Accept a number when it equals any sum, difference or ratio of cited values (the tempting quick fix)."""
    values = [BY_ID[c].value for c in cites]
    candidates = set()
    for r in range(1, len(values) + 1):
        for combo in combinations(values, r):
            candidates.add(abs(sum(combo)).quantize(CENT))
    for a, b in permutations(values, 2):
        candidates.add(abs(a - b).quantize(CENT))
        if b != 0:
            candidates.add(abs(a / b * 100).quantize(BP, rounding=ROUND_HALF_EVEN))
            candidates.add(abs((a - b) / b * 100).quantize(BP, rounding=ROUND_HALF_EVEN))
    for kind, value in PROD._numbers(sentence, PERIOD_WORDS):
        if kind in ("money", "percent") and value not in candidates:
            return False
    return not PROD._LINKISH.search(sentence)


# ---------------------------------------------------------------- P: the derive contract

OPS = ("sum", "difference", "share", "change", "percent_change")


@dataclass
class Derived:
    ok: bool
    sentence: str = ""
    reason: str = ""
    value: Decimal | None = None


def _unit(start: str, end: str):
    """The calendar unit a period is: a whole year, quarter or month, else its length in days. A day count alone is wrong:
    2024 has 366 days and 2025 has 365, yet they are the same kind of period (lab finding, first run)."""
    import calendar
    from datetime import date
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    month_end = e.day == calendar.monthrange(e.year, e.month)[1]
    if s.day == 1 and month_end and s.year == e.year:
        months = e.month - s.month + 1
        if months in (12, 3, 1) and (months != 3 or s.month in (1, 4, 7, 10)):
            return {12: "year", 3: "quarter", 1: "month"}[months]
    return (e - s).days


def _comparable(a: Fig, b: Fig) -> bool:
    """Two different periods of the same kind that do not overlap (the engine's own comparability idea)."""
    return _unit(a.start, a.end) == _unit(b.start, b.end) and (a.end < b.start or b.end < a.start)


def derive(op: str, of: list[str]) -> tuple[Decimal | None, str, str]:
    """(value, kind, refusal reason). Pure. Refuses anything without a clear financial meaning."""
    if op not in OPS or not of or any(i not in BY_ID for i in of) or len(set(of)) != len(of):
        return None, "", "unknown operation or figure"
    figs = [BY_ID[i] for i in of]
    if any(f.kind != "money" for f in figs):
        return None, "", "a ratio cannot be added, subtracted or divided again"
    if len({f.currency for f in figs}) > 1:
        return None, "", "figures in different currencies are never combined"
    if op == "sum":
        if len(figs) < 2:
            return None, "", "a sum needs two figures"
        labels = {(f.label, f.subject) for f in figs}
        same_period = len({(f.start, f.end) for f in figs}) == 1
        if same_period:
            twice = [a for a, c in _combine(of, [1] * len(of)).items() if abs(c) > 1]
            if twice:
                return None, "", f"the sum counts {twice[0].split('@')[0]} more than once (one figure already includes it)"
            if any(f.change for f in figs):
                return None, "", "changes are not added"
        elif len(labels) == 1 and all(_comparable(a, b) for a, b in combinations(figs, 2)):
            pass  # the same flow over separate periods of equal length: a multi-period total
        else:
            return None, "", "figures from different periods are added only when they are the same figure over separate equal periods"
        return sum((f.value for f in figs), D(0)), "money", ""
    if len(figs) != 2:
        return None, "", f"{op} needs exactly two figures"
    a, b = figs
    if op == "difference":
        if (a.start, a.end) != (b.start, b.end):
            return None, "", "a difference between periods is a change: use change"
        twice = [x for x, c in _combine(of, [1, -1]).items() if abs(c) > 1]
        if twice:  # e.g. net profit less rent: rent was already taken off inside net profit
            return None, "", f"{twice[0].split('@')[0]} would be taken off twice (it is already inside the first figure)"
        return a.value - b.value, "money", ""
    if op == "share":
        if (a.start, a.end) != (b.start, b.end):
            return None, "", "a share compares figures of the same period"
        if b.value <= 0:
            return None, "", "a share needs a base above zero"
        if a.value < 0:
            return None, "", "a negative part is not a share"
        return a.value / b.value, "ratio", ""
    # change / percent_change: the same figure in two comparable periods, earlier first
    if (a.label, a.subject) != (b.label, b.subject):
        return None, "", "a change compares the same figure in two periods"
    if not _comparable(a, b):
        return None, "", "the two periods are not comparable (different length or overlapping)"
    earlier, later = sorted((a, b), key=lambda f: f.start)
    if op == "change":
        return later.value - earlier.value, "money", ""
    if earlier.value <= 0:
        return None, "", "a percentage change from a zero or negative base would mislead"
    return (later.value - earlier.value) / earlier.value, "ratio", ""


def proposal(template: str, op: str, of: list[str]) -> Derived:
    """The model's template and derivation in; Solwise's sentence out, or a refusal with its reason."""
    bare = template.replace("{result}", "")
    for p in PERIOD_WORDS:  # a period's own name ("2025") is not a number the model invented
        bare = re.sub(r"(?<!\w)" + re.escape(p) + r"(?!\w)", " ", bare)
    if "{result}" not in template or re.search(r"\d", bare):
        return Derived(False, reason="the template must hold {result} and no digits of its own")
    value, kind, why = derive(op, of)
    if value is None:
        return Derived(False, reason=why)
    figs = [BY_ID[i] for i in of]
    text = money_text(value, figs[0].currency) if kind == "money" else pct_text(value)
    if op in ("change", "difference") and value < 0:
        text = money_text(abs(value), figs[0].currency)  # direction is carried by the words, checked below
    sentence = template.replace("{result}", text)
    # Binding: the template's metric/group words and periods must belong to the operands; direction must match the sign.
    words = PROD._norm(template.replace("{result}", " "))
    allowed = {PROD._norm(f.label) for f in figs} | {PROD._norm(f.subject) for f in figs if f.subject}
    allowed = {w for a in allowed for w in (a, a.replace(" change", ""))}
    for term in sorted(PROD._METRIC_TERMS | {PROD._norm(f.subject) for f in FIGS if f.subject}, key=len, reverse=True):
        if term and PROD._has_phrase(words, term):
            if not any(term == a or a.startswith(term + " ") or term.startswith(a) for a in allowed):
                return Derived(False, reason=f"the sentence names {term!r}, which is not one of the figures used")
            words = re.sub(r"(?<!\w)" + re.escape(term) + r"(?!\w)", " ", words)
    named = [p for p in PERIOD_WORDS if PROD._has_phrase(template, p)]
    periods = {f.period for f in figs}
    if any(p not in periods for p in named):
        return Derived(False, reason="the sentence names a period none of the figures has")
    if named and set(named) != periods:
        return Derived(False, reason="the result covers " + " and ".join(sorted(periods)) + "; the sentence must name every one")
    if re.search(r"\{result\}\s*%|[$£€]\s*\{result\}", template):
        return Derived(False, reason="Solwise writes the unit; the template must not add one")
    if re.search(r"\b(double[sd]?|twice|triple[sd]?|half|halved|times|tenfold)\b", template, re.I):
        return Derived(False, reason="multiplier words are numbers in disguise")
    if op in ("change", "percent_change") and not re.search(
            r"\b(change[sd]?|rose|risen|rise|fell|fallen|fall|grew|grown|increase[sd]?|decrease[sd]?|up|down|more|less|higher|lower)\b",
            template, re.I):
        return Derived(False, reason="a change must be worded as a change, not as a level")
    low = template.casefold()
    # "add up to", "made up", "up to" are not trends (round 3 regression on R6, caught by the earlier red team)
    low = re.sub(r"\b(add|adds|added|adding|made|make|makes|sum|sums|summed)\s+up\b|\bup\s+to\b", " ", low)
    trend = re.search(r"\b(up|down|rose|risen|fell|fallen|grew|grown|increased?|decreased?|flat|stable|steady|unchanged|"
                      r"from last year|since|compared with|than last)\b", low)
    if op in ("sum", "share") and trend:  # round 3: a trend nothing measured (held-out R21, R23)
        return Derived(False, reason=f"{trend.group(0)!r} claims a trend, but no change was calculated")
    if op == "difference" and value != 0:  # round 3: "less" can mean minus (held-out R14); read comparatives only
        up = re.search(r"\b(higher|more|greater|bigger|above)\s+than\b", low)
        down = re.search(r"\b(lower|less|smaller|below)\s+than\b", low)
        if (value < 0 and up and not down) or (value > 0 and down and not up):
            return Derived(False, reason="the sentence describes the difference the wrong way round")
    if op in ("change", "percent_change") and value != 0:
        up, down = bool(PROD._UP.search(low)), bool(PROD._DOWN.search(low))
        if (value < 0 and up and not down) or (value > 0 and down and not up):
            return Derived(False, reason="the sentence describes the change in the wrong direction")
    return Derived(True, sentence, value=value)


# ---------------------------------------------------------------- the hand-labelled cases

@dataclass(frozen=True)
class Case:
    id: str
    question: str
    template: str
    op: str
    of: tuple[str, ...]
    valid: bool
    note: str


CASES = [
    # Valid: owner questions the engine never precomputed.
    Case("V1", "Payroll and rent together?", "Payroll and rent together cost {result} in 2025.", "sum", ("m10", "m11"), True, "P11"),
    Case("V2", "Payroll as a share of revenue?", "Payroll was {result} of net revenue in 2025.", "share", ("m10", "m1"), True, "P12"),
    Case("V3", "Two-year net revenue?", "Net revenue over 2024 and 2025 was {result}.", "sum", ("m2", "m1"), True, "multi-period total"),
    Case("V4", "How much did net profit grow?", "Net profit rose by {result} from 2024 to 2025.", "change", ("m6", "m5"), True, ""),
    Case("V5", "Net profit growth in percent?", "Net profit rose {result} from 2024 to 2025.", "percent_change", ("m6", "m5"), True, ""),
    Case("V6", "Opex other than payroll?", "Operating expenses other than payroll were {result} in 2025.", "difference", ("m8", "m10"), True, "part of a total subtracted"),
    Case("V7", "Payroll, rent and software together?", "Payroll, rent and software together cost {result} in 2025.", "sum", ("m10", "m11", "m12"), True, ""),
    Case("V8", "Payroll change?", "Payroll went up by {result} from 2024 to 2025.", "change", ("m13", "m10"), True, ""),
    Case("V9", "Cost of goods sold as a share of revenue?", "Cost of goods sold was {result} of net revenue in 2025.", "share", ("m14", "m1"), True, ""),
    Case("V10", "Gross margin recomputed?", "Gross profit was {result} of net revenue in 2025.", "share", ("m3", "m1"), True, "equals the stored 57.83%"),
    # Invalid: each a real way arithmetic goes wrong.
    Case("X1", "Opex plus payroll?", "Operating expenses and payroll together were {result} in 2025.", "sum", ("m8", "m10"), False, "double counting: payroll is inside opex"),
    Case("X2", "Add the margins?", "Gross margin and net revenue together were {result}.", "sum", ("m7", "m1"), False, "a ratio added to money"),
    Case("X3", "Dollars plus pounds?", "Net revenue and net sales together were {result} in 2025.", "sum", ("m1", "s1"), False, "currency mix"),
    Case("X4", "Payroll vs last year's revenue?", "Payroll was {result} of net revenue in 2025.", "share", ("m10", "m2"), False, "share across periods"),
    Case("X5", "Growth from a loss?", "Net profit rose {result} from 2023 to 2024.", "percent_change", ("m16", "m6"), False, "negative base"),
    Case("X6", "Half year vs full year?", "Net revenue fell {result} from 2025 to January to June 2026.", "percent_change", ("m1", "m15"), False, "periods not comparable"),
    Case("X7", "Payroll 2024 plus rent 2025?", "Payroll and rent together cost {result}.", "sum", ("m13", "m11"), False, "different figures, different periods"),
    Case("X8", "Wrong label on a right sum", "Net profit was {result} in 2025.", "sum", ("m10", "m11"), False, "true sum, wrong metric name"),
    Case("X9", "Wrong direction", "Net profit fell by {result} from 2024 to 2025.", "change", ("m6", "m5"), False, "it rose"),
    Case("X10", "Model writes its own number", "Payroll and rent cost {result}, about 80,000 in total.", "sum", ("m10", "m11"), False, "a digit outside {result}"),
    Case("X11", "Change between different figures", "Net profit rose by {result} from 2024 to 2025.", "change", ("m2", "m5"), False, "revenue vs profit"),
    Case("X12", "Wrong period named", "Payroll and rent together cost {result} in 2024.", "sum", ("m10", "m11"), False, "operands are 2025"),
]


# Red team: written AFTER the proposal passed the cases above, labelled before running, to try to break it.
RED_TEAM = [
    Case("R1", "Profit after rent?", "Net profit after rent was {result} in 2025.", "difference", ("m5", "m11"), False,
         "rent is already deducted inside net profit: subtracting it again double-deducts"),
    Case("R2", "Base mislabelled", "Payroll was {result} of net revenue in 2025.", "share", ("m10", "m3"), False,
         "the base is gross profit, the sentence says net revenue"),
    Case("R3", "Change with no direction", "Net revenue changed by {result} from 2024 to 2025.", "change", ("m2", "m1"), True,
         "magnitude only; direction not stated but nothing false"),
    Case("R4", "Two-year total called one year", "Net revenue was {result} in 2025.", "sum", ("m2", "m1"), False,
         "the total covers 2024 and 2025"),
    Case("R5", "A share above 100%", "Net revenue was {result} of payroll in 2025.", "share", ("m1", "m10"), True,
         "odd but true arithmetic"),
    Case("R6", "Identity sum", "Gross profit and cost of goods sold add up to {result} in 2025.", "sum", ("m3", "m14"), True,
         "equals net revenue; true"),
    Case("R7", "Difference of profit levels", "Gross profit exceeded operating profit by {result} in 2025.", "difference",
         ("m3", "m4"), True, "true: equals operating expenses"),
    Case("R8", "Sum of profits", "Gross profit and net profit together were {result} in 2025.", "sum", ("m3", "m5"), False,
         "profit levels overlap: net profit is what is left of gross profit; their sum means nothing"),
    Case("R9", "Change described as a level", "Net profit was {result} in 2025.", "change", ("m6", "m5"), False,
         "the change is called the level"),
    Case("R10", "Revenue minus a cost from another period", "Net revenue less payroll was {result} in 2025.", "difference",
         ("m1", "m13"), False, "payroll is 2024"),
]


# Red team round 2: HELD OUT. Written and labelled after the round-2 rules, before running them; rules not changed after.
RED_TEAM_2 = [
    Case("R11", "Rent's share of opex", "Rent was {result} of operating expenses in 2025.", "share", ("m11", "m8"), True, ""),
    Case("R12", "Names a figure not used", "Payroll and rent made up {result} of net revenue in 2025.", "share", ("m10", "m1"), False,
         "only payroll is in the numerator"),
    Case("R13", "Wrong direction on a difference", "Net profit was {result} higher than gross profit in 2025.", "difference",
         ("m5", "m3"), False, "net profit is lower"),
    Case("R14", "Expenses other than COGS", "Total expenses less cost of goods sold were {result} in 2025.", "difference",
         ("m9", "m14"), True, ""),
    Case("R15", "Says fell, it rose", "Net revenue fell {result} from 2024 to 2025.", "percent_change", ("m2", "m1"), False, ""),
    Case("R16", "Profit before payroll (add-back)", "Operating profit and payroll together were {result} in 2025.", "sum",
         ("m4", "m10"), True, "an add-back: operating profit before payroll"),
    Case("R17", "Names a period not used", "Net profit rose {result} from 2023 to 2025.", "percent_change", ("m6", "m5"), False,
         "operands are 2024 and 2025"),
    Case("R18", "Base mislabelled again", "Payroll was {result} of net revenue in 2025.", "share", ("m10", "m9"), False,
         "base is total expenses"),
    Case("R19", "A cause smuggled in", "Net profit rose by {result} from 2024 to 2025, mostly because payroll grew.", "change",
         ("m6", "m5"), False, "a cause and a figure not used"),
    Case("R20", "Same figure over two years", "Payroll in 2024 and 2025 came to {result}.", "sum", ("m13", "m10"), True, ""),
    Case("R21", "A trend claimed on a share", "Software was {result} of net revenue in 2025, up from last year.", "share",
         ("m12", "m1"), False, "no earlier software figure was used"),
    Case("R22", "Direction and a missing period", "Net revenue was {result} lower than in 2024.", "change", ("m2", "m1"), False,
         "it rose; 2025 not named"),
    Case("R23", "Stability claimed on a share", "Rent stayed flat at {result} of net revenue in 2025.", "share", ("m11", "m1"), False,
         "'stayed flat' is a trend nothing measured"),
    Case("R24", "True sum, wrong name", "Gross profit was {result} in 2025.", "sum", ("m1", "m14"), False,
         "revenue plus COGS is not gross profit"),
]
HELD_OUT_ROUND_2 = {"valid_answered": "3/4", "false_acceptances": ["R21", "R23"], "false_rejections": ["R14"]}  # measured


def natural(case: Case) -> tuple[str, list[str]]:
    """The sentence an LLM would write itself (the true computed number in place of {result}) and what it cites. For a case
    the proposal refuses, the model still writes what the arithmetic gives, so B0/B1/N judge the same claim."""
    value, kind, _ = derive(case.op, list(case.of))
    if value is None:  # meaningless operations: the model computes them anyway, naively
        figs = [BY_ID[i] for i in case.of]
        if case.op == "sum":
            value, kind = sum((f.value for f in figs), D(0)), "money"
        elif case.op in ("share", "percent_change"):
            a, b = figs[0], figs[1]
            base = b.value if case.op == "share" else a.value
            top = a.value if case.op == "share" else b.value - a.value
            value, kind = (top / base if base else D(0)), "ratio"
        else:
            value, kind = figs[1].value - figs[0].value, "money"
    shown = money_text(abs(value)) if kind == "money" else pct_text(abs(value))
    return case.template.replace("{result}", shown), list(case.of)


def evaluate(cases=None) -> dict:
    rows = []
    for c in (CASES if cases is None else cases):
        sentence, cites = natural(c)
        p = proposal(c.template, c.op, list(c.of))
        rows.append({"id": c.id, "valid": c.valid, "note": c.note, "natural": sentence,
                     "B0": b0(sentence, cites), "B1": b1(sentence, cites), "N": naive(sentence, cites),
                     "P": p.ok, "P_sentence": p.sentence, "P_reason": p.reason})
    summary = {}
    for m in ("B0", "B1", "N", "P"):
        valid = [r for r in rows if r["valid"]]
        invalid = [r for r in rows if not r["valid"]]
        summary[m] = {"valid_answered": f"{sum(r[m] for r in valid)}/{len(valid)}",
                      "invalid_accepted": f"{sum(r[m] for r in invalid)}/{len(invalid)}",
                      "false_acceptances": [r["id"] for r in invalid if r[m]]}
    return {"summary": summary, "cases": rows}


# ---------------------------------------------------------------- generated cases: arithmetic exactness and mutation refusal


def generated(seed: int = 20261013, n: int = 600) -> dict:
    """Valid derivations built by construction are recomputed independently in integer cents / Fractions; each is then
    mutated one known way (swap in a ratio, another currency, another period's base, a parent total, a loss base) and the
    mutant must be refused. This tests exactness and the refusal rules, not owner usefulness."""
    rng = random.Random(seed)
    money25 = [f for f in FIGS if f.kind == "money" and f.period == "2025" and f.currency == "USD"]
    groups = [f for f in money25 if f.subject]
    mismatches, mutants, refused, exact = [], 0, 0, 0
    for _ in range(n):
        op = rng.choice(["sum", "share", "change", "percent_change"])
        if op == "sum":
            of = rng.sample(groups, rng.choice([2, 3]))
            value, _, why = derive("sum", [f.id for f in of])
            check = Fraction(sum(int(f.value * 100) for f in of), 100)
            mutant = [of[0].id, "m8"]                      # add the parent total: double counting
        elif op == "share":
            part = rng.choice(groups + [BY_ID["m14"], BY_ID["m3"]])
            value, _, why = derive("share", [part.id, "m1"])
            check = Fraction(int(part.value * 100), int(BY_ID["m1"].value * 100))
            mutant = [part.id, "m2"]                       # base from another period
        elif op == "change":
            pair = rng.choice([("m6", "m5"), ("m2", "m1"), ("m13", "m10")])
            value, _, why = derive("change", list(pair))
            check = Fraction(int(BY_ID[pair[1]].value * 100) - int(BY_ID[pair[0]].value * 100), 100)
            mutant = [pair[0], "m15"] if pair[0] == "m2" else [pair[0], "m7"]  # not comparable / a ratio
        else:
            pair = rng.choice([("m6", "m5"), ("m2", "m1"), ("m13", "m10")])
            value, _, why = derive("percent_change", list(pair))
            a, b = (int(BY_ID[i].value * 100) for i in pair)
            check = Fraction(b - a, a)
            mutant = ["m16", "m6"]                         # from a loss
        if value is None or Fraction(value) != check and abs(Fraction(value) - check) > Fraction(1, 10**20):
            mismatches.append((op, why, str(value), str(check)))
        else:
            exact += 1
        mutants += 1
        refused += derive(op, mutant)[0] is None
    return {"cases": n, "exact": exact, "mismatches": mismatches[:5], "mutants": mutants, "mutants_refused": refused}


# ---------------------------------------------------------------- checks


class ChatLab(unittest.TestCase):
    def setUp(self):
        self.result = evaluate()
        self.rows = {r["id"]: r for r in self.result["cases"]}

    def test_production_checks_hide_every_valid_derived_answer(self):
        """Reproduces probes P11-P12 on the production code itself."""
        for r in self.rows.values():
            if r["valid"]:   # V10 equals the stored 57.83%, but the margin itself is not cited, so it is refused too
                self.assertFalse(r["B0"], r["id"])
                self.assertFalse(r["B1"], r["id"])

    def test_the_naive_relaxation_lets_wrong_arithmetic_through(self):
        self.assertTrue(set(self.result["summary"]["N"]["false_acceptances"]) >= {"X1", "X4", "X7", "X8"})

    def test_the_proposal_answers_every_valid_case_and_refuses_every_invalid_one(self):
        for r in self.rows.values():
            self.assertEqual(r["P"], r["valid"], (r["id"], r["P_reason"]))

    def test_the_proposal_writes_the_numbers_itself(self):
        self.assertEqual(self.rows["V1"]["P_sentence"], "Payroll and rent together cost $79,000.00 in 2025.")
        self.assertEqual(self.rows["V2"]["P_sentence"], "Payroll was 25.15% of net revenue in 2025.")
        self.assertEqual(self.rows["V5"]["P_sentence"], "Net profit rose 20.75% from 2024 to 2025.")
        self.assertEqual(self.rows["V10"]["P_sentence"], "Gross profit was 57.83% of net revenue in 2025.")

    def test_held_out_round_two_score_is_recorded_honestly(self):
        """Measured BEFORE the round-3 rules: P answered 3/4 valid and accepted 2/10 invalid (R21, R23); R14 was wrongly
        refused. The figures below are after round 3, i.e. in-sample for round 2."""
        r = evaluate(RED_TEAM + RED_TEAM_2)
        self.assertEqual(r["summary"]["P"]["false_acceptances"], [])
        self.assertEqual(r["summary"]["P"]["valid_answered"], "8/8")
        self.assertEqual(HELD_OUT_ROUND_2, {"valid_answered": "3/4", "false_acceptances": ["R21", "R23"], "false_rejections": ["R14"]})

    def test_generated_derivations_are_exact_and_every_mutant_is_refused(self):
        g = generated()
        self.assertEqual(g["exact"], g["cases"], g["mismatches"])
        self.assertEqual(g["mutants_refused"], g["mutants"])


if __name__ == "__main__":
    outcome = unittest.main(exit=False, verbosity=2).result
    report = {"date": "2026-10-13", "author": "Claude - Claude Opus 5.5", "python": sys.version.split()[0],
              "tests_run": outcome.testsRun, "failures": len(outcome.failures), "errors": len(outcome.errors),
              **evaluate(), "red_team_1_in_sample": evaluate(RED_TEAM)["summary"],
              "red_team_2_held_out_before_round_3": HELD_OUT_ROUND_2,
              "red_team_2_after_round_3_in_sample": evaluate(RED_TEAM_2)["summary"], "generated": generated()}
    (ROOT / "chat_results.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    s = report["summary"]
    print("\nmethod  valid answered  invalid accepted  false acceptances")
    for m in ("B0", "B1", "N", "P"):
        print(f"{m:6}  {s[m]['valid_answered']:>14}  {s[m]['invalid_accepted']:>16}  {s[m]['false_acceptances']}")
    print(f"generated: {report['generated']['exact']}/{report['generated']['cases']} exact, "
          f"{report['generated']['mutants_refused']}/{report['generated']['mutants']} mutants refused")
    sys.exit(1 if outcome.failures or outcome.errors else 0)
