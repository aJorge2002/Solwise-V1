"""Rules every sales page shares, so one file never gives two answers (2026-12-22). Pure: no I/O, no float.

``same_names``: "Bob Ray" and "BOB RAY" are one customer, "Latte" and "LATTE" one item, shown in the spelling the file uses most
(case and spacing only; anything else stays two names). ``complete_months`` and ``last_two_months``: which calendar months may be
compared."""

from __future__ import annotations

import calendar
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import replace

from gambit.sales_store.store import StoredLine

Month = tuple[int, int]


def name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _spellings(names: Sequence[str]) -> dict[str, str]:
    """{name as written: the spelling shown} for the names that need another one. The most used wins, the first one on a tie."""
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for name, count in Counter(names).items():
        groups[name_key(name)][name] += count
    return {name: chosen for spellings in groups.values()
            for chosen in (" ".join(spellings.most_common(1)[0][0].split()),) for name in spellings if name != chosen}


def same_names(lines: Sequence[StoredLine]) -> Sequence[StoredLine]:
    items = _spellings([l.item for l in lines if l.item and l.item.strip()])
    people = _spellings([l.customer_name for l in lines if l.customer_name and l.customer_name.strip()])
    if not items and not people:
        return lines
    return [replace(l, item=items.get(l.item, l.item), customer_name=people.get(l.customer_name, l.customer_name))
            if l.item in items or l.customer_name in people else l for l in lines]


def complete_months(lines: Sequence[StoredLine]) -> list[Month]:
    """The calendar months with sales that the file covers whole. The last is left out when the file stops before its last day.
    The first is left out when the file's own rhythm says it starts part-way: the wait from the 1st to the first sale is longer
    than any wait between two sale days in the file (a shop that sells daily and starts on the 20th; not one that sells monthly)."""
    days = sorted({l.sale_date for l in lines if l.sale_date is not None})
    if not days:
        return []
    months = sorted({(d.year, d.month) for d in days})
    first, last = days[0], days[-1]
    if last.day < calendar.monthrange(last.year, last.month)[1] and len(months) > 1:
        months = months[:-1]
    longest = max(((b - a).days for a, b in zip(days, days[1:])), default=0)
    if len(months) > 1 and first.day - 1 > longest:
        months = months[1:]
    return months


def last_two_months(months: Sequence[Month]) -> tuple[Month, Month] | None:
    """The last two complete months when they are next to each other. A month with no rows between them may be a quiet month or a
    hole in the export; the file does not say, so nothing is compared across it."""
    if len(months) < 2:
        return None
    (y0, m0), (y1, m1) = months[-2], months[-1]
    return (months[-2], months[-1]) if (y1 * 12 + m1) - (y0 * 12 + m0) == 1 else None
