"""Receivables and payables aging reports, read back exactly as stated and checked (2026-10-19).

An aging report lists what customers owe the business (receivables) or what the business owes suppliers (payables) on one report date.
It is a point-in-time list of open balances: it is not sales, not purchases and not cash. Rules:
- Subtotal rows ("Total for Current", "Total Acme Corp") and the grand total row are CHECKED against the item rows, never added to them.
- A balance is the stated open balance, else the row's stated total, else its buckets, else amount less paid; anything else is unknown.
- A row whose own arithmetic disagrees (buckets vs row total, amount less paid vs balance) is flagged and left out, never repaired.
- An invoice is only called past due with evidence: its due date and the report date, a days-past-due column, or a report that ages by
  due date (it has a Current / Not due bucket, or its buckets say "past due"). Buckets alone may count days since the invoice date, so
  without that evidence nothing is called past due.
- Credits (negative balances) are shown apart, never netted silently into what is owed.
- An exact repeat of an invoice is counted once; the same invoice with different figures is left out as unknown.
- Whose money it is comes from the file (headings, title); the file name only breaks a tie; otherwise the owner is asked.
Offline and deterministic. Decimal arithmetic only."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from typing import Any

from gambit.books_import.values import infer_date_order
from gambit.crm_import.headers import norm, read_rows
from gambit.crm_import.values import Amount, Day, clean_name, name_key, read_amount, read_day

KINDS = ("receivables", "payables")
SCAN_ROWS = 30
MAX_ITEMS = 20_000
LIST_CAP = 25

_PARTY_AR = ("customer", "customer name", "client", "client name", "debtor", "debtor name")
_PARTY_AP = ("vendor", "vendor name", "supplier", "supplier name", "creditor", "creditor name", "payee")
_PARTY_ANY = ("name", "account", "account name", "contact", "contact name", "company")
SYNONYMS: dict[str, tuple[str, ...]] = {
    "party": _PARTY_AR + _PARTY_AP + _PARTY_ANY,
    "invoice": ("invoice", "invoice no", "invoice number", "invoice #", "inv no", "inv #", "num", "no", "number", "reference", "ref",
                "doc no", "document no", "document number", "bill no", "bill number", "transaction no"),
    "invoice_date": ("invoice date", "date", "inv date", "transaction date", "txn date", "issue date", "bill date", "document date"),
    "due_date": ("due date", "due", "date due", "payment due", "due on"),
    "terms": ("terms", "payment terms"),
    "amount": ("amount", "original amount", "invoice amount", "invoice total", "gross", "total amount", "bill amount", "orig amount"),
    "paid": ("paid", "amount paid", "payments", "payment", "paid to date", "paid amount", "payments applied"),
    "balance": ("open balance", "balance", "balance due", "amount due", "outstanding", "open amount", "due amount", "total due",
                "amount outstanding", "outstanding balance", "remaining", "remaining balance", "open"),
    "past_due": ("past due", "days past due", "days overdue", "overdue days", "days late", "age", "age days", "aging", "days old"),
    "currency": ("currency", "ccy"),
}
_TITLE_AR = re.compile(r"receivable|\ba ?/ ?r\b|\bar aging\b|\bar ageing\b|aged debtors|\bdebtors\b|customer balance|open invoices|unpaid invoices")
_TITLE_AP = re.compile(r"payable|\ba ?/ ?p\b|\bap aging\b|\bap ageing\b|aged creditors|\bcreditors\b|vendor balance|supplier balance|unpaid bills|open bills")
_TITLE_AGING = re.compile(r"\bag(?:e)?ing\b|\baged\b|past due|overdue|open invoices|unpaid")
_FILE_AR = re.compile(r"(?<![a-z])(ar|a-r|receivables?|debtors?|customers?)(?![a-z])")
_FILE_AP = re.compile(r"(?<![a-z])(ap|a-p|payables?|creditors?|suppliers?|vendors?|bills?)(?![a-z])")
_AS_OF = re.compile(r"\b(?:as of|as at|as on|aged as of|report date|reporting date|ageing date|aging date|date)\s*:?\s*(.+)$", re.IGNORECASE)
_TOTAL = re.compile(r"^(?:grand\s+)?totals?\b", re.IGNORECASE)
_SUBTOTAL_LABEL = re.compile(r"^total\s+(?:for\s+)?\S", re.IGNORECASE)
_GRAND = re.compile(r"^(?:grand\s+)?totals?(?:\s+(?:ar|ap|a/r|a/p|receivables?|payables?|due|outstanding|owing))?\s*:?$", re.IGNORECASE)
_DAYS = re.compile(r"^-?\d{1,5}$")

_CURRENT = re.compile(r"^(?:current|not (?:yet )?due|not overdue|within terms|current due)$")
_RANGE = re.compile(r"^(\d{1,4})\s*(?:-|to)\s*(\d{1,4})(?:\s*days?)?(?:\s*(past due|overdue|old|late))?$")
_OVER = re.compile(r"^(?:(?:over|more than|older than|above|>)\s*(\d{1,4})|(\d{1,4})\s*(?:\+|and over|or more|plus|and older|& over))"
                   r"(?:\s*days?)?(?:\s*(past due|overdue|old|late))?\s*\+?$")
_MONTHS_BUCKET = re.compile(r"^(?:(\d{1,2})\s*months?|older|older than \d+ months?)$")


@dataclass(frozen=True, slots=True)
class Bucket:
    column: int
    heading: str
    kind: str              # "current" | "range" | "over" | "months"
    low: int               # days (first day of the bucket); 0 for current
    high: int | None
    says_past_due: bool = False


def bucket_of(heading: str, column: int = -1) -> Bucket | None:
    text = re.sub(r"\s+", " ", heading.replace("–", "-").replace("—", "-").strip().casefold())
    if not text:
        return None
    if _CURRENT.match(text):
        return Bucket(column, heading.strip(), "current", 0, 0)
    if m := _RANGE.match(text):
        low, high = int(m.group(1)), int(m.group(2))
        if high <= low:
            return None
        return Bucket(column, heading.strip(), "range", low, high, bool(m.group(3) and m.group(3) in ("past due", "overdue", "late")))
    if m := _OVER.match(text):
        low = int(m.group(1) or m.group(2))
        return Bucket(column, heading.strip(), "over", low + (1 if m.group(1) else 0), None, bool(m.group(3) and m.group(3) in ("past due", "overdue", "late")))
    if m := _MONTHS_BUCKET.match(text):
        months = int(m.group(1)) if m.group(1) else None
        return Bucket(column, heading.strip(), "months", (months - 1) * 30 + 1 if months else 91, months * 30 if months else None)
    return None


def _heading_bucket(label: str) -> Bucket | None:
    """A section heading row in a detail report: "Current", "1 - 30 days past due", "91 or more days past due"."""
    return bucket_of(label)


@dataclass(frozen=True, slots=True)
class AgingOptions:
    direction: str | None = None       # "receivables" | "payables": only used when the file does not say
    date_order: str | None = None      # "DMY" | "MDY": only for dates that read two ways


@dataclass(frozen=True, slots=True)
class AgingItem:
    row: int
    party: str
    invoice: str
    invoice_date: Day
    due_date: Day
    amount: Amount
    paid: Amount
    balance: Amount               # as stated or derived; see balance_source
    balance_source: str           # "stated" | "row total" | "buckets" | "amount less paid" | "unknown"
    buckets: tuple[tuple[str, Amount], ...]
    row_total: Amount
    past_due_days: int | None
    currency: str
    heading_bucket: Bucket | None = None
    problem: str = ""             # why the row's own arithmetic disagrees ("" when it does not)


@dataclass(frozen=True, slots=True)
class TotalRow:
    row: int
    label: str
    kind: str                      # "subtotal" | "total"
    stated: Amount                 # the balance / row total it states
    buckets: tuple[tuple[str, Amount], ...]
    scope: tuple[int, ...]         # item rows it covers (for a subtotal, the rows since the last heading or subtotal)


@dataclass(slots=True)
class AgingResult:
    status: str = "ready"          # "ready" | "refused" | "needs_direction"
    reject: str = ""
    direction: str | None = None
    direction_source: str = ""     # "headings" | "title" | "file name" | "owner"
    as_of: date | None = None
    as_of_text: str = ""
    buckets: list[Bucket] = field(default_factory=list)
    bucket_basis: str | None = None   # "due" when the report ages by due date; None when it does not say
    items: list[AgingItem] = field(default_factory=list)
    totals: list[TotalRow] = field(default_factory=list)
    columns: dict[str, str] = field(default_factory=dict)
    unread: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    currency: str | None = None
    date_order: str | None = None


@dataclass(slots=True)
class _Layout:
    header: int
    columns: dict[str, int]
    buckets: list[Bucket]
    row_total: int | None
    title: str
    headings: list[str]


def _match(row: list[str], skip: set[int]) -> dict[str, int]:
    found: dict[str, int] = {}
    taken = set(skip)
    cells = [norm(c) for c in row]
    for field_, words in SYNONYMS.items():
        wanted = {norm(w) for w in words}
        for index, cell in enumerate(cells):
            if index not in taken and cell and cell in wanted:
                found[field_] = index
                taken.add(index)
                break
    return found


def _layout(rows: list[list[str]]) -> _Layout | None:
    for h, row in enumerate(rows[:SCAN_ROWS]):
        buckets = [b for i, c in enumerate(row) if (b := bucket_of(c, i))]
        skip = {b.column for b in buckets}
        total_col = next((i for i, c in enumerate(row) if norm(c) in ("total", "totals", "row total") and i not in skip), None)
        if total_col is not None and buckets:
            skip.add(total_col)
        else:
            total_col = None
        columns = _match(row, skip)
        if "party" not in columns and buckets and row and not row[0].strip():
            columns["party"] = 0          # a summary report with an empty heading over the names
        money = "balance" in columns or total_col is not None or len(buckets) >= 2
        detail = "balance" in columns and ("due_date" in columns or "invoice" in columns)
        if not (len(buckets) >= 2 or detail) or "party" not in columns and not detail or not money:
            continue
        title = " ".join(c.strip() for r in rows[:h] for c in r if c.strip()).casefold()
        return _Layout(h, columns, buckets, total_col, title, list(row))
    return None


def _direction_from(layout: _Layout, filename: str | None) -> tuple[str | None, str]:
    party_heading = norm(layout.headings[layout.columns["party"]]) if "party" in layout.columns else ""
    by_heading = ("receivables" if party_heading in {norm(w) for w in _PARTY_AR} else
                  "payables" if party_heading in {norm(w) for w in _PARTY_AP} else None)
    ar, ap = bool(_TITLE_AR.search(layout.title)), bool(_TITLE_AP.search(layout.title))
    by_title = "receivables" if ar and not ap else "payables" if ap and not ar else None
    if by_heading and by_title and by_heading != by_title:
        return None, ""
    if by_heading or by_title:
        return by_heading or by_title, "headings" if by_heading else "title"
    if filename:
        name = re.sub(r"[_./\\]+", " ", filename.casefold())
        far, fap = bool(_FILE_AR.search(name)), bool(_FILE_AP.search(name))
        if far != fap:
            return ("receivables" if far else "payables"), "file name"
    return None, ""


def aging_kind(data: bytes, filename: str | None = None) -> str | None:
    """"receivables" or "payables" for an aging report or open-items list, "aging" when the file does not say whose money it is,
    else None. Decided from the headings and title; the file name only breaks a tie and never makes a table an aging report."""
    grid = read_rows(data)
    if grid is None:
        return None
    layout = _layout([list(r) for r in grid.rows])
    if layout is None:
        return None
    if len(layout.buckets) < 2 and not (_TITLE_AGING.search(layout.title) or _TITLE_AR.search(layout.title) or _TITLE_AP.search(layout.title)
                                        or "due_date" in layout.columns):
        return None
    direction, _ = _direction_from(layout, filename)
    return direction or "aging"


def _amount(row: list[str], column: int | None) -> Amount:
    if column is None or column >= len(row):
        return Amount("unknown")
    return read_amount(row[column])


def _cell(row: list[str], column: int | None) -> str:
    return row[column].strip() if column is not None and column < len(row) else ""


def _as_of(title_rows: list[list[str]], order: str | None) -> tuple[date | None, str, str]:
    for row in title_rows:
        joined = ", ".join(c.strip() for c in row if c.strip())   # an unquoted "As of September 30, 2026" is split by its comma
        for cell in [joined, *row]:
            m = _AS_OF.search(cell.strip())
            if not m:
                continue
            text = m.group(1).strip().rstrip(".")
            day = read_day(text, order)
            if day.kind == "date":
                return day.value, cell.strip(), ""
            if day.kind == "ambiguous":
                return None, cell.strip(), f'The report date "{text}" can be read two ways, so it is unknown.'
    return None, "", ""


_SECTION_TOTAL = re.compile(r"^total\s+(?:for\b|current\b|not\b|over\b|past\b|due\b|overdue\b|[\d<>])", re.IGNORECASE)


def _named_total(label: str, invoice: str, group: str, parties: set[str], stated: Amount, since: Decimal, items: list[AgingItem]) -> bool:
    """True when "Total Wine" is a customer, not a total: it names no heading, bucket or customer above it, and its figure is not
    what the rows above add up to (2026-12-22)."""
    if _GRAND.match(label.strip()) or _SECTION_TOTAL.match(label) or label.strip().casefold().startswith("grand"):
        return False
    if invoice:
        return True
    of = name_key(re.sub(r"^totals?\s+", "", label.strip(), flags=re.IGNORECASE))
    if of == name_key(group) or of in parties or stated.kind != "number":
        return False
    every = sum((i.balance.value for i in items if i.balance.kind == "number"), Decimal(0))
    return stated.value not in (since, every) or not items


def read_aging(data: bytes, options: AgingOptions = AgingOptions(), filename: str | None = None) -> AgingResult:
    grid = read_rows(data)
    if grid is None:
        return AgingResult(status="refused", reject="This file could not be read as a table.")
    rows = [list(r) for r in grid.rows]
    layout = _layout(rows)
    if layout is None:
        return AgingResult(status="refused", reject="Solwise could not find aging buckets, or a customer or supplier column with an open balance.")
    direction, source = _direction_from(layout, filename)
    if direction is None and options.direction in KINDS:
        direction, source = options.direction, "owner"
    cols = layout.columns
    result = AgingResult(direction=direction, direction_source=source, buckets=list(layout.buckets))
    if direction is None:
        result.status = "needs_direction"
        return result
    result.columns = {f: layout.headings[i] for f, i in cols.items() if i < len(layout.headings)}
    for b in layout.buckets:
        result.columns[f"bucket {b.heading}"] = b.heading
    if layout.row_total is not None:
        result.columns["row total"] = layout.headings[layout.row_total]
    used = set(cols.values()) | {b.column for b in layout.buckets} | ({layout.row_total} if layout.row_total is not None else set())
    result.unread = [h.strip() for i, h in enumerate(layout.headings) if i not in used and h.strip()]

    date_texts = [_cell(r, cols.get(f)) for r in rows[layout.header + 1:] for f in ("invoice_date", "due_date")]
    order, conflict = infer_date_order([t for t in date_texts if t])
    order = options.date_order or (None if conflict else order)
    result.date_order = order
    result.as_of, result.as_of_text, note = _as_of(rows[:layout.header], order)
    if note:
        result.notes.append(note)
    says_due = any(b.kind == "current" or b.says_past_due for b in layout.buckets) or "past due" in layout.title or "by due date" in layout.title

    def buckets_of(row: list[str]) -> tuple[tuple[str, Amount], ...]:
        return tuple((b.heading, _amount(row, b.column)) for b in layout.buckets)

    heading_bucket: Bucket | None = None
    group_party = ""
    scope: list[int] = []
    parties: set[str] = set()       # the names read so far, and what the rows since the last total add up to
    since = Decimal(0)
    currencies: Counter[str] = Counter()
    party_col = cols.get("party")
    for number, row in enumerate(rows[layout.header + 1:], layout.header + 2):
        if not any(c.strip() for c in row):
            continue
        label = _cell(row, party_col) or next((c.strip() for c in row if c.strip()), "")
        money_cells = [i for i in ([cols.get("balance"), cols.get("amount"), cols.get("paid"), layout.row_total] + [b.column for b in layout.buckets])
                       if i is not None]
        has_money = any(_amount(row, i).kind == "number" for i in money_cells)
        first_text = next((c.strip() for c in row if c.strip()), "")
        if (_TOTAL.match(first_text) or _TOTAL.match(label)) and not _named_total(
                first_text if _TOTAL.match(first_text) else label, _cell(row, cols.get("invoice")), group_party, parties,
                _amount(row, cols.get("balance") if "balance" in cols else layout.row_total), since, result.items):
            total_label = first_text if _TOTAL.match(first_text) else label
            stated = _amount(row, cols.get("balance")) if "balance" in cols else _amount(row, layout.row_total)
            kind = "total" if _GRAND.match(total_label.strip()) else "subtotal"
            result.totals.append(TotalRow(number, total_label, kind, stated, buckets_of(row), tuple(scope)))
            if kind == "subtotal":
                scope = []
            since = Decimal(0)
            continue
        if not has_money:
            filled = [c.strip() for c in row if c.strip()]
            if len(filled) <= 2:
                bucket = _heading_bucket(filled[0])
                if bucket is not None or "past due" in filled[0].casefold():
                    heading_bucket = bucket or Bucket(-1, filled[0], "range", 1, None, True)
                    says_due = says_due or bucket is None or bucket.kind == "current" or bucket.says_past_due
                else:
                    group_party = filled[0]
                scope = []
                continue
        if len(result.items) >= MAX_ITEMS:
            result.notes.append(f"Only the first {MAX_ITEMS:,} rows were read.")
            break
        party = _cell(row, party_col) or group_party
        invoice = _cell(row, cols.get("invoice"))
        if not party and not invoice and not has_money:
            continue
        currency = _cell(row, cols.get("currency")).upper()
        if currency:
            currencies[currency] += 1
        amount, paid = _amount(row, cols.get("amount")), _amount(row, cols.get("paid"))
        buckets = buckets_of(row)
        row_total = _amount(row, layout.row_total)
        problem = ""
        if "balance" in cols:
            balance, how = _amount(row, cols["balance"]), "stated"
        elif layout.row_total is not None:
            balance, how = row_total, "row total"
        elif buckets and all(a.kind != "invalid" for _h, a in buckets) and any(a.kind == "number" for _h, a in buckets):
            balance, how = Amount("number", sum((a.value for _h, a in buckets if a.kind == "number"), Decimal(0))), "buckets"
        elif amount.kind == "number" and paid.kind == "number":
            balance, how = Amount("number", amount.value - abs(paid.value)), "amount less paid"
        else:
            balance, how = Amount("unknown"), "unknown"
        known_buckets = [a for _h, a in buckets if a.kind == "number"]
        if buckets and how in ("stated", "row total") and balance.kind == "number" and known_buckets:
            if any(a.kind == "invalid" for _h, a in buckets) or sum((a.value for a in known_buckets), Decimal(0)) != balance.value:
                problem = "buckets"
        if not problem and how == "stated" and balance.kind == "number" and amount.kind == "number" and paid.kind == "number":
            if amount.value - abs(paid.value) != balance.value:
                problem = "paid"
        past_due_text = _cell(row, cols.get("past_due"))
        past_due = int(past_due_text) if _DAYS.match(past_due_text) else None
        result.items.append(AgingItem(number, clean_name(party), invoice, read_day(_cell(row, cols.get("invoice_date")), order),
                                      read_day(_cell(row, cols.get("due_date")), order), amount, paid, balance, how, buckets, row_total,
                                      past_due, currency, heading_bucket, problem))
        scope.append(number)
        parties.add(name_key(party))
        since += balance.value if balance.kind == "number" else Decimal(0)
    result.currency = currencies.most_common(1)[0][0] if currencies else None
    result.bucket_basis = "due" if says_due else None
    if not result.items:
        return AgingResult(status="refused", reject="Solwise found the aging headings but no rows with a customer or supplier and an amount.")
    if any(i.balance_source == "buckets" for i in result.items):
        result.notes.append("Each balance is the sum of its bucket cells (the file has no balance or total column); a blank bucket was read as "
                            "nothing in that bucket.")
    if all(i.balance_source == "unknown" for i in result.items):
        result.notes.append("The file has no open balance, row total, buckets or paid column, so what is still owed is not known.")
    return result


# ---------------------------------------------------------------- analysis

def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _fmt(value: Decimal | str | None) -> str:
    return "unknown" if value is None else f"{Decimal(value):,.2f}"


def _share(part: Decimal, whole: Decimal) -> str | None:
    if whole <= 0:
        return None
    fraction = Fraction(part) / Fraction(whole)
    return str((Decimal(fraction.numerator) / Decimal(fraction.denominator)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_EVEN))


def _overdue_of(item: AgingItem, result: AgingResult) -> tuple[Decimal | None, int | None, str | None]:
    """(amount past due, days past due, basis) for one counted item with a positive balance, or (None, None, None) without evidence."""
    value = item.balance.value
    if item.due_date.kind == "date" and result.as_of is not None:
        days = (result.as_of - item.due_date.value).days
        return (value if days > 0 else Decimal(0)), max(days, 0), "due_dates"
    if item.past_due_days is not None:
        return (value if item.past_due_days > 0 else Decimal(0)), max(item.past_due_days, 0), "days_column"
    if result.bucket_basis == "due":
        if item.heading_bucket is not None:
            return (Decimal(0) if item.heading_bucket.kind == "current" else value), None, "report_buckets"
        if item.buckets:
            late = [a.value for (h, a), b in zip(item.buckets, result.buckets) if b.kind != "current" and a.kind == "number"]
            return sum(late, Decimal(0)), None, "report_buckets"
    return None, None, None


def _across_90(b: Bucket) -> bool:
    """A bucket such as 61-120 or "over 60" holds debts on both sides of 90 days, so how much is older is not known (2026-12-22)."""
    return b.kind != "current" and b.low < 90 and (b.high is None or b.high > 90)


def _over_90(item: AgingItem, result: AgingResult, days: int | None) -> Decimal | None:
    if days is not None:
        return item.balance.value if days > 90 else Decimal(0)
    if item.heading_bucket is not None and result.bucket_basis == "due":
        return None if _across_90(item.heading_bucket) else item.balance.value if item.heading_bucket.low >= 90 else Decimal(0)
    if item.buckets and result.bucket_basis == "due":
        if any(_across_90(b) and a.kind == "number" and a.value for (_h, a), b in zip(item.buckets, result.buckets)):
            return None
        return sum((a.value for (h, a), b in zip(item.buckets, result.buckets) if b.low >= 90 and a.kind == "number"), Decimal(0))
    return None


def analyze_aging(result: AgingResult) -> dict[str, Any]:
    flags: list[dict[str, Any]] = []

    def flag(code: str, text: str, rows: list[int]) -> None:
        flags.append({"code": code, "text": text, "rows": rows})

    counted: list[AgingItem] = []
    excluded: dict[int, str] = {}
    seen: dict[tuple[str, str], AgingItem] = {}
    clashes: set[tuple[str, str]] = set()
    for item in result.items:
        if item.problem == "buckets":
            flag("row_total_mismatch", f"Row {item.row} ({item.party or item.invoice}): the buckets add up to "
                 f"{_fmt(sum((a.value for _h, a in item.buckets if a.kind == 'number'), Decimal(0)))} but the row states "
                 f"{_fmt(item.balance.value)}. The row was left out until it is corrected.", [item.row])
            excluded[item.row] = "its buckets do not add up to its total"
            continue
        if item.problem == "paid":
            flag("balance_mismatch", f"Row {item.row} ({item.invoice or item.party}): {_fmt(item.amount.value)} less "
                 f"{_fmt(abs(item.paid.value))} paid is {_fmt(item.amount.value - abs(item.paid.value))}, but the open balance is stated as "
                 f"{_fmt(item.balance.value)}. The row was left out until it is corrected.", [item.row])
            excluded[item.row] = "amount less paid is not its balance"
            continue
        if result.currency and item.currency and item.currency != result.currency:
            flag("other_currency", f"Row {item.row} is in {item.currency} but the report is in {result.currency}. Solwise never converts, so it was left out.", [item.row])
            excluded[item.row] = "another currency"
            continue
        if item.balance.kind != "number":
            flag("balance_unknown", f"Row {item.row} ({item.invoice or item.party}) has no usable balance. It is unknown, not zero.", [item.row])
            excluded[item.row] = "no usable balance"
            continue
        key = (name_key(item.party), item.invoice.strip().casefold()) if item.invoice.strip() else None
        if key is not None and key in seen:
            first = seen[key]
            same = (first.balance == item.balance and first.amount == item.amount and first.due_date == item.due_date and first.buckets == item.buckets)
            if same:
                flag("duplicate_item", f"Row {item.row} repeats row {first.row} (invoice {item.invoice}). It was counted once.", [item.row])
                excluded[item.row] = "repeats an earlier row exactly (counted once)"
            else:
                clashes.add(key)
                flag("conflicting_item", f"Rows {first.row} and {item.row} both list invoice {item.invoice} with different figures, so it is "
                     "unknown and left out.", [first.row, item.row])
                excluded[item.row] = "the same invoice with different figures"
            continue
        if key is not None:
            seen[key] = item
        counted.append(item)
    for item in list(counted):
        key = (name_key(item.party), item.invoice.strip().casefold()) if item.invoice.strip() else None
        if key in clashes:
            counted.remove(item)
            excluded[item.row] = "the same invoice with different figures"
    counted_rows = {i.row for i in counted}

    owed = [i for i in counted if i.balance.value > 0]
    credits = [i for i in counted if i.balance.value < 0]
    outstanding = sum((i.balance.value for i in owed), Decimal(0))
    credit_total = sum((i.balance.value for i in credits), Decimal(0))

    # past due, with its evidence
    per_item = {i.row: _overdue_of(i, result) for i in owed}
    bases = {v[2] for v in per_item.values()}
    if owed and None not in bases:
        basis = "due_dates" if bases == {"due_dates"} else sorted(bases)[0] if len(bases) == 1 else "mixed"
        overdue_amount = sum((v[0] for v in per_item.values()), Decimal(0))
        over_90_values = [_over_90(i, result, per_item[i.row][1]) for i in owed]
        over_90 = None if any(v is None for v in over_90_values) else sum(over_90_values, Decimal(0))
    else:
        basis, overdue_amount, over_90 = None, None, None
    largest = []
    if basis is not None:
        late = sorted((i for i in owed if per_item[i.row][0]), key=lambda i: (-per_item[i.row][0], i.row))
        largest = [{"row": i.row, "party": i.party, "invoice": i.invoice, "amount": _money(per_item[i.row][0]), "days_past_due": per_item[i.row][1]}
                   for i in late[:5]]
    upcoming = None
    if result.as_of is not None and owed and all(i.due_date.kind == "date" for i in owed):
        upcoming = _money(sum((i.balance.value for i in owed if 0 <= (i.due_date.value - result.as_of).days <= 30), Decimal(0)))

    by_party: dict[str, Decimal] = defaultdict(Decimal)
    names: dict[str, str] = {}
    for i in owed:
        key = name_key(i.party) or f"row {i.row}"
        by_party[key] += i.balance.value
        names.setdefault(key, i.party or f"row {i.row}")
    concentration = [{"party": names[k], "amount": _money(v), "share": _share(v, outstanding)}
                     for k, v in sorted(by_party.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]

    by_bucket = []
    for index, b in enumerate(result.buckets):
        values = [i.buckets[index][1] for i in counted if i.buckets]
        if values:
            by_bucket.append({"bucket": b.heading, "amount": _money(sum((a.value for a in values if a.kind == "number"), Decimal(0)))})

    def check_total(t: TotalRow, rows: tuple[int, ...] | None) -> dict[str, Any]:
        members = [i for i in result.items if rows is None or i.row in rows]
        if t.stated.kind != "number":
            return {"row": t.row, "label": t.label, "status": "unverifiable", "stated": None, "computed": None}
        if any(i.row in excluded and excluded[i.row] not in ("repeats an earlier row exactly (counted once)",) for i in members):
            return {"row": t.row, "label": t.label, "status": "unverifiable", "stated": _money(t.stated.value), "computed": None}
        computed = sum((i.balance.value for i in members if i.row in counted_rows), Decimal(0))
        return {"row": t.row, "label": t.label, "status": "agrees" if computed == t.stated.value else "differs",
                "stated": _money(t.stated.value), "computed": _money(computed)}

    subtotals = [check_total(t, t.scope) for t in result.totals if t.kind == "subtotal"]
    grand = next((t for t in reversed(result.totals) if t.kind == "total"), None)
    total_row = check_total(grand, None) if grand is not None else {"status": "absent"}
    for s in subtotals:
        if s["status"] == "differs":
            flag("subtotal_mismatch", f"Row {s['row']} (\"{s['label']}\") states {_fmt(s['stated'])} but its rows add up to {_fmt(s['computed'])}.", [s["row"]])
    if total_row["status"] == "differs":
        flag("total_row_mismatch", f"The total row (row {total_row['row']}) states {_fmt(total_row['stated'])} but the rows add up to "
             f"{_fmt(total_row['computed'])}. Solwise uses the rows, never the printed total.", [total_row["row"]])

    analysis = {
        "direction": result.direction, "direction_source": result.direction_source, "as_of": result.as_of.isoformat() if result.as_of else None,
        "items_read": len(result.items), "items_counted": len(counted), "parties": len(by_party),
        "outstanding": _money(outstanding), "credits": _money(credit_total), "net_balance": _money(outstanding + credit_total),
        "credit_items": [{"row": i.row, "party": i.party, "invoice": i.invoice, "amount": _money(i.balance.value)} for i in credits[:LIST_CAP]],
        "overdue": {"amount": _money(overdue_amount) if overdue_amount is not None else None, "basis": basis,
                    "share": _share(overdue_amount, outstanding) if overdue_amount is not None else None},
        "over_90": _money(over_90) if over_90 is not None else None, "due_next_30": upcoming,
        "largest_overdue": largest, "concentration": concentration, "by_bucket": by_bucket,
        "subtotals": subtotals, "total_row": total_row, "flags": flags, "notes": list(result.notes), "unread": list(result.unread),
        "excluded": [{"row": r, "why": why} for r, why in sorted(excluded.items())][:LIST_CAP], "excluded_count": len(excluded),
        "bucket_basis": result.bucket_basis, "currency_in_file": result.currency, "list_cap": LIST_CAP,
    }
    analysis["findings"] = _findings(analysis)
    return analysis


_BASIS_WORDS = {"due_dates": "each invoice's due date against the report date", "days_column": "the file's days-past-due column",
                "report_buckets": "the report's own aging buckets (it ages by due date)", "mixed": "due dates, days past due and the report's buckets"}


def _findings(a: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    ar = a["direction"] == "receivables"
    who, verb = ("customers", "owe you") if ar else ("suppliers", "you owe")
    total = Decimal(a["outstanding"])
    od = a["overdue"]
    when = f" as of {a['as_of']}" if a["as_of"] else ""
    if od["amount"] is not None and Decimal(od["amount"]) > 0:
        share = f" ({Decimal(od['share']):.0%})" if od["share"] is not None else ""
        top = a["largest_overdue"][0] if a["largest_overdue"] else None
        detail = f" The largest is {top['party'] or top['invoice']} ({_fmt(top['amount'])}{f', {top['days_past_due']} days' if top['days_past_due'] is not None else ''})." if top else ""
        out.append({"finding": f"{_fmt(od['amount'])}{share} of the {_fmt(total)} {'customers owe you' if ar else 'you owe'} is past due{when}.",
                    "evidence": f"Past due by {_BASIS_WORDS.get(od['basis'], 'the evidence in the file')}.{detail}",
                    "impact": "Money owed to you and not yet collected is cash you cannot use." if ar else
                              "Late payments can cost supplier goodwill, late fees or credit terms.",
                    "next_action": "Contact the largest overdue customers first and agree a payment date." if ar else
                                   "Decide which overdue bills to pay first and tell those suppliers when they will be paid.",
                    "uncertainty": "Payments received or made after the report date are not in this file."})
    elif od["amount"] is not None:
        out.append({"finding": f"Nothing {who} {verb} is past due{when}.", "evidence": f"Checked by {_BASIS_WORDS.get(od['basis'], 'the file')}.",
                    "impact": "No overdue balances in this report.", "next_action": "Keep running this report each month.",
                    "uncertainty": "Only the invoices in this file are checked."})
    else:
        if a["as_of"] is None and any(True for _ in [0]):
            reason = "the file does not show the report date it was run on, and an invoice can only be past due on a date"
        else:
            reason = "the report does not say whether its buckets count days past the due date or days since the invoice date"
        out.append({"finding": f"Solwise does not say what is past due: {reason}.",
                    "evidence": "Due dates or buckets alone are not enough evidence; the report date (when it was run) is needed too." if a["as_of"] is None
                                else "Buckets such as 0-30 or 31-60 can count from the invoice date.",
                    "impact": "The total owed is known, but how late it is is not.",
                    "next_action": "Run the report again with due dates and its 'as of' date shown, or aged by due date.",
                    "uncertainty": "Some of these balances may well be overdue."})
    if a["concentration"] and total > 0:
        top = a["concentration"][0]
        share = Decimal(top["share"]) if top["share"] is not None else Decimal(0)
        if share >= Decimal("0.3") and a["parties"] > 1:
            out.append({"finding": f"{top['party']} accounts for {share:.0%} of what {'is owed to you' if ar else 'you owe'}.",
                        "evidence": f"{_fmt(top['amount'])} of {_fmt(total)}, from {a['parties']} {who}.",
                        "impact": ("If that customer pays late or not at all, a large part of your incoming cash is affected." if ar else
                                   "Much of what you owe is to one supplier; their terms matter most to your cash."),
                        "next_action": "Check that customer's payment record and terms." if ar else "Check the terms agreed with that supplier.",
                        "uncertainty": "Based on open balances only, not on how much you sell to or buy from them."})
    if a["over_90"] is not None and Decimal(a["over_90"]) > 0:
        out.append({"finding": f"{_fmt(a['over_90'])} has been {'owed to you' if ar else 'owed by you'} for more than 90 days past due.",
                    "evidence": "From the 90+ day bucket or due dates in the file.",
                    "impact": "The older a debt, the less likely it is to be paid in full." if ar else "Very late bills risk supplier action.",
                    "next_action": "Decide whether to chase, agree a plan, or provide for it with your accountant." if ar else
                                   "Contact these suppliers about a payment plan.",
                    "uncertainty": "Solwise cannot see disputes or agreed payment plans."})
    if Decimal(a["credits"]) < 0:
        out.append({"finding": f"{len(a['credit_items'])} credit balance{'s' if len(a['credit_items']) != 1 else ''} of {_fmt(a['credits'])} in all are shown apart.",
                    "evidence": "Rows with a negative balance (credit notes or payments not yet matched to an invoice).",
                    "impact": "They are not taken off the amount owed here; your accounting system may net them.",
                    "next_action": "Match each credit to an invoice or refund it.", "uncertainty": "Solwise cannot see what each credit is for."})
    problems = [f for f in a["flags"] if f["code"] in ("row_total_mismatch", "balance_mismatch", "total_row_mismatch", "subtotal_mismatch", "conflicting_item")]
    if problems:
        out.append({"finding": f"{len(problems)} figure{'s' if len(problems) != 1 else ''} in the report do{'' if len(problems) != 1 else 'es'} not add up.",
                    "evidence": problems[0]["text"], "impact": "Rows that do not add up are left out of the totals above.",
                    "next_action": "Correct those rows in your accounting system and run the report again.",
                    "uncertainty": "Solwise cannot tell which of the two figures is right."})
    return out
