"""Find the heading row of a CRM or targets sheet and say which column is which, by the heading words only (never the cell values)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from gambit.books_import.contracts import ImportLimits
from gambit.books_import.grid import Grid, GridError, read_grid

SCAN_ROWS = 30


def norm(heading: str) -> str:
    return re.sub(r"[^a-z0-9%# ]", " ", re.sub(r"\s+", " ", heading.strip().casefold())).strip()


def match_headings(row: Sequence[str], synonyms: Mapping[str, Sequence[str]], normalize=None) -> dict[str, int]:
    """field -> column index; each column and each field is used once, the first match wins. ``normalize`` (default ``norm``)
    turns a heading into the form compared with the synonyms."""
    normalize = normalize or norm
    found: dict[str, int] = {}
    taken: set[int] = set()
    cells = [normalize(c) for c in row]
    for field, words in synonyms.items():
        for index, cell in enumerate(cells):
            if index not in taken and cell and cell in {norm(w) for w in words}:
                found[field] = index
                taken.add(index)
                break
    return found


def read_rows(data: bytes) -> Grid | None:
    try:
        return read_grid(data, ImportLimits())
    except GridError:
        return None


def find_header(grid: Grid, synonyms: Mapping[str, Sequence[str]], required: Sequence[str],
                normalize=None) -> tuple[int, dict[str, int]] | None:
    """(0-based row index, field -> column) of the first row within the first rows that has every required field."""
    for index, row in enumerate(grid.rows[:SCAN_ROWS]):
        mapping = match_headings(row, synonyms, normalize)
        if all(field in mapping for field in required):
            return index, mapping
    return None
