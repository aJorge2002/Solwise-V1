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

from gambit.insights.chat import _MARGIN_AS_CAUSE, claims_reconciled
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
        self._bindings: list[tuple[object, dict[str, str]]] = []
        self.calculations: list[dict] = []
        self.sections: list[dict] = []  # Solwise's own analysis text, shown beside the answer
        self.reconciled = False  # a bridge Sol was given is reconciled to the cent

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
        from gambit.insights.calculations import public_figure
        found = [self._figures[h] for h in dict.fromkeys(handles) if h in self._figures]
        return [public_figure(f) for f in found[:MAX_FIGURES_SHOWN]]

    def bind_input(self, chat_input: object, handles: dict[str, str]) -> None:
        self._bindings.append((chat_input, handles))
        analysis = getattr(chat_input, "analysis", None)
        if analysis is not None and analysis.bridge.status == "reconciled":
            self.reconciled = True

    def bound_text(self, text: str) -> bool:
        from gambit.insights import chat
        from dataclasses import replace
        for calculation in self.calculations:
            text = text.replace(calculation['text'], '')  # exact code-written sentences need no model binding
        refs, meanings, figures = {}, {}, {}
        for index, (inp, _) in enumerate(self._bindings):
            for ref in inp.refs:
                handle = f'{ref}@{index}'
                refs[handle] = inp.refs[ref]
                if ref in inp.meanings:
                    meanings[handle] = replace(inp.meanings[ref], parts=tuple(f'{p}@{index}' for p in inp.meanings[ref].parts))
                if ref in inp.figures:
                    figures[handle] = inp.figures[ref]
        for calculation in self.calculations:
            figure = calculation['figure']
            handle = calculation['handle']
            value = Decimal(figure['_amount'])
            parsed = [(kind, abs(v)) for kind, v in _numbers(figure['value'])]
            refs[handle] = Ref('metric', figure['label'], figure['id'], None,
                               frozenset(v for kind, v in parsed if kind == 'money'),
                               frozenset(v for kind, v in parsed if kind == 'percent'), frozenset(v for _, v in parsed))
            meanings[handle] = chat.Meaning(chat._norm(figure['label']), '', frozenset({figure['period']}), value,
                                            figure['id'].startswith(('calculation:change:', 'calculation:percent_change:')))
            figures[handle] = figure
        if refs:
            combined = chat.ChatInput({}, '', refs, (), figures, {}, self.labels, 0, False, meanings,
                                      tuple(dict.fromkeys(p for inp, _ in self._bindings for p in inp.period_words)))
            if not chat.bound(text, list(refs), combined):
                return False
        if self._bindings and any(kind in ('money', 'percent') for kind, _ in _numbers(text, self.labels)):
            periods = [p.casefold() for inp, _ in self._bindings for p in inp.period_words]
            for mention in chat._MONTH_MENTION.finditer(text):
                month = mention.group(1).lower()[:3]
                year = mention.group(2)
                if not any(p.startswith(month) and (not year or year in p) for p in periods):
                    return False
        return True

    def operand_figures(self) -> dict[str, dict]:
        return self._figures

    def figures_used(self, text: str, handles: Iterable[str]) -> list[dict]:
        values = {(kind, abs(value)) for kind, value in _numbers(text, self.labels + self.dates)}
        chosen = list(handles)
        for h, figure in self._figures.items():
            if any((kind, abs(value)) in values for kind, value in _numbers(figure.get('value', ''))):
                chosen.append(h)
        for result in self.calculations:
            chosen.extend(result['operands'])
            chosen.append(result['handle'])
        out = self.figures_for(chosen)
        from gambit.insights.calculations import public_figure
        # A finding can quote a comparison figure beyond the small model figure pack. Show its actual source too.
        seen = {f['id'] for f in out}
        for inp, _ in self._bindings:
            for figure in inp.figures.values():
                if figure['id'] not in seen and any((kind, abs(value)) in values for kind, value in _numbers(figure.get('value', ''))):
                    out.append(public_figure(figure)); seen.add(figure['id'])
        return out[:MAX_FIGURES_SHOWN]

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
    if not evidence.bound_text(cleaned):
        return None
    if _MARGIN_AS_CAUSE.search(cleaned) or (claims_reconciled(cleaned) and not evidence.reconciled):
        return None  # a margin is an outcome, never a cause; a bridge is reconciled only when Solwise says so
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
