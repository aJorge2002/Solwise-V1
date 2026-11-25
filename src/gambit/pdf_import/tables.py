"""Tables from a PDF's text, with every row and cell traced to its page and line (2026-10-19). Pure: lines in, tables out.

A PDF is a container, not a document type. Its text is cut into sections at statement titles ("Balance Sheet", "Statement of Cash
Flows", "A/R Aging Summary" ...), each section becomes a grid, and the grid goes to the same readers as a spreadsheet. Nothing is added,
computed or filled in: a figure is copied exactly as printed, a blank stays blank.

Two methods, tried in order (a bounded set; neither is repeated):
1. "layout": pages read in layout mode keep each word's horizontal position as spacing. Columns are the runs of character positions
   that the section's multi-cell lines occupy; the gaps no line crosses are the gutters. Each word goes to the column holding its middle.
2. "figures": lines with no usable spacing (a row printed as one string, or text pypdf can only read without positions, such as a
   rotated page) are split by their trailing figures, aligned with a header line of period or date headings. A row with fewer figures
   than headings cannot be placed and makes the method fail rather than guess. Results of this method are only used when the
   statement's own arithmetic checks them (the caller decides; see ``document.validate``).

Running page headers and footers are dropped (page numbers everywhere; other repeated lines after their first appearance), and a
table that continues on the next page keeps its first header row only."""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass, field

# A statement title starts a new section. "(continued)" never does.
_TITLES = (
    ("pl", re.compile(r"\b(profit (and|&) loss|income statement|statement of (comprehensive )?(income|operations)|p ?& ?l\b|"
                      r"profit and loss account|statement of profit)")),
    ("balance", re.compile(r"\b(balance sheet|statement of financial position)")),
    ("cashflow", re.compile(r"\b(cash ?flows?|statement of cash)")),
    ("aging", re.compile(r"\b(ag(e)?ing (summary|detail|report)|aged (receivables|payables|debtors|creditors)|a ?/ ?[rp] ag(e)?ing)")),
    ("stock", re.compile(r"\b(stock (report|on hand|valuation)|inventory (report|valuation|on hand|summary))")),
    ("sales", re.compile(r"\b(sales (by|report|summary|detail|transactions?)|transaction list|invoice list)")),
)
_CONTINUED = re.compile(r"\(?\bcont(inued|'d|d)?\b\.?\)?", re.IGNORECASE)
_PAGE_ARTIFACT = re.compile(r"^(page\s*\d+(\s*(of|/)\s*\d+)?|\d+\s*(of|/)\s*\d+|-\s*\d+\s*-|\d{1,3})$", re.IGNORECASE)
_FIGURE = re.compile(r"^[-+(]?[$£€]?\s?-?\d[\d,]*(\.\d+)?\)?%?$|^[-–—]$")
_PERIOD_WORD = re.compile(
    r"^(FY ?\d{2,4}|\d{4}|Q[1-4] ?\d{4}|\d{4} ?Q[1-4]|\d{4}-\d{2}(-\d{2})?|\d{1,2}/\d{1,2}/\d{2,4}|"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?[ -]?\d{2,4}|total|ytd|budget|actual|variance|prior year|current year)$",
    re.IGNORECASE)
_DATE_HEADING = re.compile(r"\d{1,2} (jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]* \d{4}|"
                           r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]* \d{1,2},? \d{4}", re.IGNORECASE)
MAX_ROWS = 20_000
_DATED = re.compile(r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}$|^(fy|q[1-4])\s*\d{2,4}$|"
                    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}$|"
                    r"\b\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+\d{4}$|"
                    r"\b(as (at|of|on)|ended|ending)\b.*\d{4}$", re.IGNORECASE)
_NOT_A_HEADER = re.compile(r"^(as (at|of|on)|for the|year ended|period ended|month ended|ended|at)\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class SourceLine:
    page: int
    line: int          # 1-based line on the page as read
    text: str          # as read (phrases separated by at least two spaces)
    method: str = "layout"   # "positions" | "layout" | "plain" | "ocr"
    boxes: tuple[tuple[str, tuple[int, int, int, int]], ...] = ()   # OCR only: (word, (left, top, width, height))
    low_confidence: tuple[str, ...] = ()                               # OCR only: figures read below the confidence floor
    cells: tuple[tuple[float, float, str, bool], ...] = ()            # phrases: left and right x (points or pixels), text, measured?


@dataclass(frozen=True, slots=True)
class CellSource:
    page: int
    line: int
    column: str        # the column heading as printed ("FY2024"), or "" for the label column
    text: str          # the cell as printed


@dataclass(slots=True)
class Section:
    title: str                                 # the title line that started it ("" when the document starts with no title)
    title_kind: str | None                     # what the title says it is (a hint only: the content decides)
    lines: list[SourceLine] = field(default_factory=list)
    dropped: list[SourceLine] = field(default_factory=list)   # repeated headers / footers / continued header rows


@dataclass(frozen=True, slots=True)
class Table:
    rows: tuple[tuple[str, ...], ...]          # the grid as CSV rows
    sources: tuple[SourceLine, ...]            # sources[i] is the PDF line behind rows[i]
    method: str                                # "layout" | "figures"
    columns: int
    aligned: float                             # share of figures that sat cleanly inside one column (1.0 = all)
    figures: int                               # how many figures the grid holds

    def csv_bytes(self) -> bytes:
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows(self.rows)
        return out.getvalue().encode("utf-8")

    def cell_sources(self) -> list[CellSource]:
        """Where each non-empty figure cell came from (label column excluded)."""
        header = next((r for r in self.rows if sum(1 for c in r[1:] if c.strip()) >= 1 and not any(_FIGURE.match(c.strip()) for c in r[1:] if c.strip())), None)
        found = []
        for row, source in zip(self.rows, self.sources):
            for index, cell in enumerate(row[1:], 1):
                if cell.strip() and _FIGURE.match(cell.strip()):
                    found.append(CellSource(source.page, source.line, header[index] if header and index < len(header) else "", cell.strip()))
        return found


def title_kind(text: str) -> str | None:
    key = re.sub(r"\s+", " ", text.casefold()).strip()
    for kind, pattern in _TITLES:
        if pattern.search(key):
            return kind
    return None


def _phrases(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", text)]


def _is_title(line: str) -> bool:
    phrases = _phrases(line)
    return len(phrases) == 1 and len(phrases[0][2]) <= 90 and title_kind(phrases[0][2]) is not None and not any(
        _FIGURE.match(w) for w in phrases[0][2].split())


def _norm_repeat(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().casefold())


_PAGE_WORDS = re.compile(r"\bpage\s*\d+(\s*(of|/)\s*\d+)?\b", re.IGNORECASE)


def drop_running_lines(pages: list[list[SourceLine]]) -> tuple[list[list[SourceLine]], list[SourceLine]]:
    """Page numbers ("Page 2 of 3", a lone "2") are dropped everywhere. A line repeated word for word among the first or last three
    lines of two or more pages (a running header or footer, or a table's header row printed again on each page) is kept where it first
    appears and dropped after. Figures are compared exactly, so two different rows are never taken for a repeat."""
    dropped: list[SourceLine] = []
    counts: dict[str, int] = {}
    for lines in pages:
        for key in {_norm_repeat(x.text) for x in lines[:3] + lines[-3:]}:
            counts[key] = counts.get(key, 0) + 1
    repeated = {k for k, n in counts.items() if n >= 2 and k}
    seen: set[str] = set()
    headings_seen: set[str] = set()   # column-heading rows (words, no figures) already read on an earlier page
    out: list[list[SourceLine]] = []
    for page_index, lines in enumerate(pages):
        kept = []
        for position, x in enumerate(lines):
            key = _norm_repeat(x.text)
            words = _phrases(x.text)
            heading_row = len(words) >= 2 and not any(_FIGURE.match(w[2]) for w in words)
            if page_index and position < 6 and heading_row and key in headings_seen:
                dropped.append(x)   # a table's column headings printed again at the top of the next page
                continue
            if _PAGE_ARTIFACT.match(x.text.strip()) or (len(key) <= 80 and _PAGE_WORDS.search(key) and len(_phrases(x.text)) <= 3
                                                       and not any(_FIGURE.match(w) for w in key.split() if not _PAGE_WORDS.search(w))):
                dropped.append(x)
                continue
            if key in repeated:
                if key in seen:
                    dropped.append(x)
                    continue
                seen.add(key)
            if heading_row:
                headings_seen.add(key)
            kept.append(x)
        out.append(kept)
    return out, dropped


def sections(pages: list[list[SourceLine]]) -> list[Section]:
    """Cut the document at statement titles. A title of the kind already being read ("Cash flows from operating activities" inside a
    cash flow) is a heading in it, not a new section; "(continued)" never starts one. Lines before the first title join the first
    section (a company name above the title)."""
    out: list[Section] = []
    current = Section("", None)
    for lines in pages:
        for x in lines:
            text = x.text.strip()
            if _is_title(x.text):
                kind = title_kind(text)
                if _CONTINUED.search(text):
                    current.dropped.append(x)
                    continue
                if current.title_kind is None:
                    current.title, current.title_kind = text, kind
                elif kind != current.title_kind:
                    carried: list[SourceLine] = []
                    while (current.lines and len(carried) < 2 and current.lines[-1].page == x.page
                           and len(_phrases(current.lines[-1].text)) == 1 and not _FIGURE.match(current.lines[-1].text.strip().split(" ")[-1])):
                        carried.insert(0, current.lines.pop())
                    out.append(current)
                    current = Section(text, kind, carried)
            current.lines.append(x)
    if current.lines:
        out.append(current)
    return [s for s in out if any(len(_phrases(x.text)) >= 2 or _FIGURE.match(x.text.strip().split(" ")[-1]) for x in s.lines)]


# ---------------------------------------------------------------- method 1: columns from positions

def _placed(x: SourceLine) -> list[tuple[float, float, str, bool]]:
    """The line's phrases with (left, right) positions and whether those were measured: true coordinates when the PDF gives them,
    else character positions in re-flowed text, which are estimates."""
    if x.cells:
        return [(a, b, t, bool(m)) for a, b, t, m in x.cells]
    return [(float(s), float(e), t, False) for s, e, t in _phrases(x.text)]


def _split_trailing_figures(phrases: list[tuple[float, float, str, bool]]) -> list[tuple[float, float, str, bool]]:
    """A label and its figure printed one space apart ("Less: Depreciation (20,000)") become two phrases; positions inside the
    phrase are estimated by character share (and marked as estimates)."""
    out = []
    for position, (a, b, t, measured) in enumerate(phrases):
        words = list(re.finditer(r"\S+", t))
        cut = len(words)
        while cut > 1 and _FIGURE.match(words[cut - 1].group(0)):
            cut -= 1
        if _DATED.search(t) or position > 0:
            # "As at 30 September 2026" or "Jan 2026": the year belongs to the date; and only a line's first phrase (its label) can
            # carry a figure one space away. "Customer 1" further along the line is a name, not a name and a figure.
            cut = len(words)
        if 0 < cut < len(words) and not _FIGURE.match(words[0].group(0)):
            per = (b - a) / max(len(t), 1)
            out.append((a, a + per * words[cut - 1].end(), t[:words[cut - 1].end()], False))
            out.extend((a + per * w.start(), a + per * w.end(), w.group(0), False) for w in words[cut:])
        else:
            out.append((a, b, t, measured))
    return out


def _groups(values: list[tuple], tolerance: float) -> list[list[tuple]]:
    groups: list[list[tuple]] = []
    for v in sorted(values):
        if groups and v[0] - groups[-1][-1][0] <= tolerance:
            groups[-1].append(v)
        else:
            groups.append([v])
    return groups


def _figure_columns(lines: list[list[tuple[float, float, str]]], unit: float) -> list[tuple[float, float]]:
    """Columns of figures as (left, right). Money is right-aligned, so figures are grouped by where they end; when grouping by
    where they start gives fewer columns (left-aligned figures), that is used instead."""
    # A figure alone on its line (a stray number in a title or note) never makes a column of its own; a sparse column (one figure,
    # on a row of figures) does.
    on_rows = {id(phrases): sum(1 for _a, _b, t, _m in phrases if _FIGURE.match(t)) for phrases in lines}
    figures = [(b, a, on_rows[id(phrases)]) for phrases in lines for a, b, t, _m in phrases if _FIGURE.match(t)]
    if not figures:
        return []
    def keep(group) -> bool:
        return len(group) >= 2 or group[0][2] >= 2 or len(figures) < 4
    by_end = [g for g in _groups([(b, a, n) for b, a, n in figures], 2.5 * unit) if keep(g)]
    by_start = [g for g in _groups([(a, b, n) for b, a, n in figures], 1.0 * unit) if keep(g)]
    if by_start and len(by_start) < len(by_end):
        return sorted((min(p[0] for p in g), max(p[1] for p in g)) for g in by_start)
    return sorted((min(p[1] for p in g), max(p[0] for p in g)) for g in by_end)


def _text_columns(spans: list[tuple[float, float]], lines: int, unit: float) -> list[tuple[float, float]]:
    """Runs of positions covered by text phrases on enough lines; the gaps no line crosses separate the columns."""
    if not spans:
        return []
    floor = max(1, math.ceil(0.05 * lines))
    edges = sorted({round(v / unit) for a, b in spans for v in (a, b)})
    low, high = edges[0], edges[-1]
    cover = [0] * (high - low + 2)
    for a, b in spans:
        for i in range(round(a / unit) - low, round(b / unit) - low + 1):
            cover[i] += 1
    out: list[tuple[float, float]] = []
    inside = False
    for i, n in enumerate(cover):
        if n >= floor and not inside:
            out.append(((i + low) * unit, (i + low) * unit))
            inside = True
        elif n >= floor:
            out[-1] = (out[-1][0], (i + low) * unit)
        else:
            inside = False
    return out


def _gap(span: tuple[float, float], a: float, b: float) -> float:
    return 0.0 if a <= span[1] and b >= span[0] else min(abs(a - span[1]), abs(b - span[0]))


def layout_table(section: Section) -> Table | None:
    lines = [x for x in section.lines if x.text.strip()]
    placed = [_split_trailing_figures(_placed(x)) for x in lines]
    widths = [(b - a) / len(t) for phrases in placed for a, b, t, m in phrases if m and len(t) >= 3 and b > a] or \
             [(b - a) / len(t) for phrases in placed for a, b, t, _m in phrases if len(t) >= 3 and b > a]
    unit = sorted(widths)[len(widths) // 2] if widths else 1.0
    numeric = _figure_columns(placed, unit)
    if not numeric:
        return None
    first_figure = numeric[0][0]
    # Text columns come from the rows that hold figures (the data). A heading row's words then go to the column they sit over, so a
    # left-aligned heading above right-aligned figures ("Orders" over 100, 101 ...) is never a column of its own.
    data_rows = [phrases for phrases in placed if len(phrases) >= 2 and any(_FIGURE.match(t) for _a, _b, t, _m in phrases)]
    text_spans = [(a, b) for phrases in data_rows for a, b, t, _m in phrases if not _FIGURE.match(t) and b <= first_figure + unit]
    multi = len(data_rows)
    text_cols = _text_columns(text_spans, max(multi, 1), unit) or [(0.0, first_figure - unit)]
    columns = sorted([("text", c) for c in text_cols] + [("figure", c) for c in numeric], key=lambda kc: kc[1][0])
    figure_ids = [k for k, (kind, _c) in enumerate(columns) if kind == "figure"]
    rows: list[tuple[str, ...]] = []
    sources: list[SourceLine] = []
    figures = clean = 0
    for x, phrases in zip(lines, placed):
        if len(phrases) == 1 and not _FIGURE.match(phrases[0][2]):
            rows.append((phrases[0][2],) + ("",) * (len(columns) - 1))   # a title or heading: its words in the label column
            sources.append(x)
            continue
        cells = [""] * len(columns)
        for a, b, t, measured in phrases:
            if _FIGURE.match(t):
                k = min(figure_ids, key=lambda j: (abs(columns[j][1][1] - b) > 2.5 * unit, abs(columns[j][1][1] - b)))
                figures += 1
                lo, hi = columns[k][1]
                clean += measured and lo - unit <= a and b <= hi + unit   # an estimated position never counts as aligned
            else:
                k = min(range(len(columns)), key=lambda j: (_gap(columns[j][1], a, b), abs(sum(columns[j][1]) / 2 - (a + b) / 2)))
            cells[k] = f"{cells[k]} {t}".strip()
        rows.append(tuple(cells))
        sources.append(x)
        if len(rows) >= MAX_ROWS:
            break
    rows, sources = _merge_split_headers(rows, sources)
    return Table(tuple(rows), tuple(sources), "layout", len(columns), (clean / figures) if figures else 0.0, figures)


def _merge_split_headers(rows: list[tuple[str, ...]], sources: list[SourceLine]) -> tuple[list[tuple[str, ...]], list[SourceLine]]:
    """Two stacked heading rows over the same columns ("Year ended" / "31 Dec 2025") become one; nothing else is merged."""
    out_rows, out_sources = list(rows), list(sources)
    for i in range(len(out_rows) - 1):
        a, b = out_rows[i], out_rows[i + 1]
        if (not a[0].strip() and not b[0].strip() and sum(1 for c in a[1:] if c) >= 2 and sum(1 for c in b[1:] if c) >= 2
                and not any(_FIGURE.match(c) for c in a[1:] + b[1:] if c)):
            out_rows[i + 1] = tuple(f"{p} {q}".strip() if q else p for p, q in zip(a, b))
            out_rows[i] = tuple("" for _ in a)
    keep = [k for k, r in enumerate(out_rows) if any(c.strip() for c in r)]
    return [out_rows[k] for k in keep], [out_sources[k] for k in keep]


# ---------------------------------------------------------------- method 2: trailing figures under period headings

def _split_headings(text: str) -> tuple[str, list[str]] | None:
    """'Account FY2023 FY2024' -> ('Account', ['FY2023', 'FY2024']); '... 30 Sep 2026' keeps the date whole."""
    rest = text.strip()
    found: list[str] = []
    while rest:
        m = re.search(r"(?:^|\s)(" + _DATE_HEADING.pattern + r")$", rest, re.IGNORECASE)
        if m:
            found.insert(0, m.group(1))
            rest = rest[:m.start()].strip()
            continue
        parts = rest.rsplit(" ", 1)
        if len(parts) == 2 and _PERIOD_WORD.match(parts[1]):
            found.insert(0, parts[1])
            rest = parts[0].strip()
            continue
        if len(parts) == 1 and _PERIOD_WORD.match(parts[0]) and found:
            found.insert(0, parts[0])
            rest = ""
            continue
        break
    return (rest, found) if found else None


def figures_table(section: Section) -> Table | None:
    lines = [x for x in section.lines if x.text.strip()]
    header_at, columns, label_heading = None, [], ""
    for i, x in enumerate(lines[:40]):
        split = _split_headings(re.sub(r"\s+", " ", x.text))
        if not split or _NOT_A_HEADER.match(split[0]) or len(split[0].split()) > 3:
            continue
        if len(split[1]) >= 2 or _DATE_HEADING.search(split[1][0]) or re.match(r"^(FY ?)?\d{4}$", split[1][0]):
            if len(split[1]) > len(columns):
                header_at, (label_heading, columns) = i, split
    if header_at is None:
        return None
    k = len(columns)
    rows: list[tuple[str, ...]] = []
    sources: list[SourceLine] = []
    for x in lines[:header_at]:
        rows.append((re.sub(r"\s+", " ", x.text.strip()),) + ("",) * k)
        sources.append(x)
    rows.append((label_heading or "Account", *columns))
    sources.append(lines[header_at])
    figures = 0
    for x in lines[header_at + 1:]:
        tokens = re.sub(r"\s+", " ", x.text.strip()).split(" ")
        tail: list[str] = []
        while tokens and _FIGURE.match(tokens[-1]) and len(tail) < k:
            tail.insert(0, tokens.pop())
        label = " ".join(tokens)
        if not tail:
            rows.append((label,) + ("",) * k)
        elif len(tail) == k and label:
            rows.append((label, *tail))
            figures += k
        else:
            return None   # a row whose figures cannot be placed under their headings: this method does not guess
        sources.append(x)
    if not figures:
        return None
    return Table(tuple(rows), tuple(sources), "figures", k + 1, 1.0, figures)
