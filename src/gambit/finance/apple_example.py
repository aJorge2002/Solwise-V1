"""Apple's reported FY2024 and FY2025 figures, and the arithmetic the public Apple example shows.

The figures are a static fixture (``data/apple_fy2024_fy2025.json``) read from Apple's official
Form 10-K PDFs and checked by ``tests/test_apple_figures.py``. Pure: no network, no live feed, no
model. Amounts are in millions of US dollars as Apple reports them; percentages are computed with
Decimal and rounded half-up, and every value can be traced to a document and page with ``cite``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_FILE = Path(__file__).with_name("data") / "apple_fy2024_fy2025.json"
BEFORE, AFTER = "FY2024", "FY2025"


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def one_decimal(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def whole_percent(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def share(part: int, whole: int) -> Decimal:
    """``part`` as a percentage of ``whole``, to one decimal place."""
    return one_decimal(Decimal(part) * 100 / Decimal(whole))


@dataclass(frozen=True)
class Change:
    label: str
    before: int  # FY2024, millions of USD
    after: int   # FY2025, millions of USD
    key: str = ""

    @property
    def diff(self) -> int:
        return self.after - self.before

    @property
    def pct_exact(self) -> Decimal:
        return Decimal(self.diff) * 100 / Decimal(self.before)

    @property
    def pct(self) -> Decimal:
        return one_decimal(self.pct_exact)

    @property
    def grew(self) -> bool:
        return self.diff > 0


def change(table: str, key: str) -> Change:
    row = load()["tables"][table]["rows"][key]
    return Change(row["label"], row[BEFORE], row[AFTER], key)


def ranked_changes(table: str) -> list[Change]:
    """Every row of a table, largest percentage change first."""
    return sorted((change(table, key) for key in load()["tables"][table]["rows"]), key=lambda c: c.pct_exact, reverse=True)


def billions(millions: int) -> str:
    """A reported amount in millions written for people: 416161 -> "$416.2 billion"."""
    sign = "-" if millions < 0 else ""
    return f"{sign}${one_decimal(Decimal(abs(millions)) / 1000)} billion"


def millions(amount: int) -> str:
    """The exact figure as Apple reports it: 416161 -> "$416,161 million"."""
    sign = "-" if amount < 0 else ""
    return f"{sign}${abs(amount):,} million"


def signed_pct(value: Decimal) -> str:
    return f"{'+' if value > 0 else ''}{value}%"


@dataclass(frozen=True)
class Citation:
    key: str
    title: str
    short: str
    page: int
    pdf_url: str
    sec_url: str

    @property
    def label(self) -> str:
        return f"{self.short}, page {self.page}"


def cite(item: dict[str, Any]) -> Citation:
    """Where a table or quote comes from: the document, its printed page, and official links."""
    doc = load()["sources"][item["source"]]
    return Citation(item["source"], doc["title"], doc["short"], int(item["page"]), doc["pdf_url"], doc["sec_url"])


def table_cite(table: str) -> Citation:
    return cite(load()["tables"][table])


def quote(name: str) -> tuple[str, Citation]:
    item = load()["quotes"][name]
    return item["text"], cite(item)
