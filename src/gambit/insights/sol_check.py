"""Checks on Sol's answers (spec 2026-10-13, section 3.3 step 5). Pure: no I/O.

Sol may say only numbers it was given: the owner's figures, the findings, the guide, and the results of its tools (its own
calculations included). ``Evidence`` collects all of that as it is shown to the model. ``check_text`` refuses a reply whose
numbers are not in it, that holds a link or an address, or that is too long, and labels any cause as possible, not proven.
It decides nothing about what is true; it only refuses what Sol was not given."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from gambit.insights.interpret import _CAUSAL, _CONTROL, _LINKISH, Ref, _grounded, _numbers

MAX_ANSWER_CHARS = 700
MAX_NEXT_CHARS = 160
MAX_FIGURES_SHOWN = 8
REASON_LABEL = "Possible reason, not proven:"
_TENTH, _WHOLE = Decimal("0.1"), Decimal("1")
_LINE = re.compile(r"^\s*(USES|NEXT)\s*:\s*(.*)$", re.IGNORECASE)
_HANDLE = re.compile(r"\bf\d{1,3}\b", re.IGNORECASE)
_MARKUP = re.compile(r"[*_`#>|]+")


def clean(text: object) -> str:
    """Control characters and markup removed, whitespace collapsed."""
    return re.sub(r"\s+", " ", _MARKUP.sub("", _CONTROL.sub(" ", str(text or "")))).strip()


def _rounded(value: Decimal, places: Decimal) -> Decimal | None:
    try:
        return value.quantize(places)
    except InvalidOperation:  # a number too long to round (for example inside a business name): no variant
        return None


class Evidence:
    """Everything Sol was shown in one question, and the figures it may cite."""

    def __init__(self, labels: Iterable[str] = (), years: Iterable[Decimal] = (), dates: Iterable[str] = ()) -> None:
        self.labels = tuple(label for label in labels if label)  # an empty label would blank the whole text when removed
        self.years = set(years)
        self.dates = tuple(date for date in dates if date)
        self._texts: list[str] = []
        self._figures: dict[str, dict[str, str]] = {}
        self._handles: dict[str, str] = {}
        self._source: Ref | None = None

    def add_text(self, text: object) -> None:
        if text:
            self._texts.append(str(text))
            self._source = None

    def add_figure(self, engine_id: str, figure: dict[str, str]) -> str:
        handle = self._handles.get(engine_id)
        if handle is None:
            handle = f"f{len(self._handles) + 1}"
            self._handles[engine_id] = handle
            self._figures[handle] = dict(figure)
            self.add_text(f"{figure.get('label', '')} {figure.get('period', '')} {figure.get('value', '')}")
        return handle

    def figures_for(self, handles: Iterable[str]) -> list[dict[str, str]]:
        found = [self._figures[h] for h in dict.fromkeys(handles) if h in self._figures]
        return [dict(f) for f in found[:MAX_FIGURES_SHOWN]]

    def source(self) -> Ref:
        if self._source is None:
            money: set[Decimal] = set()
            percent: set[Decimal] = set()
            plain: set[Decimal] = set()
            for kind, value in _numbers(" ".join(self._texts)):
                if value < 0:  # _numbers marks a token it could not read with -1
                    continue
                plain.add(value)
                if kind == "money":
                    money |= {value} | {v for v in (_rounded(value, _WHOLE),) if v is not None}
                elif kind == "percent":
                    percent |= {value} | {v for v in (_rounded(value, _TENTH), _rounded(value, _WHOLE)) if v is not None}
            self._source = Ref("context", "everything Sol was given", None, None, frozenset(money), frozenset(percent),
                               frozenset(plain | money | percent))
        return self._source

    def has_number(self, kind: str, value: Decimal) -> bool:
        ref = self.source()
        pool = ref.money if kind == "money" else ref.percent if kind == "percent" else ref.plain
        return abs(value) in pool


def check_text(text: str, evidence: Evidence) -> str | None:
    """The cleaned text, or None when it must not be shown."""
    cleaned = clean(text)
    if not cleaned or len(cleaned) > MAX_ANSWER_CHARS or _LINKISH.search(cleaned):
        return None
    if not _grounded(cleaned, [evidence.source()], evidence.years, evidence.dates, evidence.labels):
        return None
    if _CAUSAL.search(cleaned) and "not proven" not in cleaned.casefold():
        cleaned = f"{REASON_LABEL} {cleaned}"
    return cleaned


@dataclass(frozen=True, slots=True)
class ParsedReply:
    text: str
    uses: tuple[str, ...]
    next_step: str


def parse_reply(content: str) -> ParsedReply:
    """Sol's plain-text reply: the answer, then optional ``USES:`` (figure handles) and ``NEXT:`` lines."""
    body: list[str] = []
    uses: list[str] = []
    next_step = ""
    for line in str(content or "").splitlines():
        found = _LINE.match(line)
        if found is None:
            body.append(line)
        elif found.group(1).upper() == "USES":
            uses += [h.lower() for h in _HANDLE.findall(found.group(2))]
        else:
            next_step = found.group(2)
    return ParsedReply(clean(" ".join(body)), tuple(dict.fromkeys(uses)), clean(next_step)[:MAX_NEXT_CHARS])
