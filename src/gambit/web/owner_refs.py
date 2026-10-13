"""Where a saved report's evidence lines are in the owner's own file (V1 2A, 2026-10-12).

The engine reads the importer's converted CSV, so a saved report names rows of THAT file ("csv:row 104"), a file the
owner never saw. While an upload is held, ``financials._owner_ref`` maps such a row back through the import result.
A saved report no longer has the import result, but the importer wrote the same source of every line (``source_id``)
into the converted file, and books.db keeps it per line (``BooksService.line_sources``). This turns it into words:

* a cell of the owner's file or sheet ("C7"), as ``_owner_ref`` shows it on the check page;
* "row 12 of your file" for a file already in Solwise's long format;
* "your line id X" when the file has its own line ids (never shown as a cell);
* "not in your file: a zero you declared / per your net profit" for a zero Solwise added on that evidence;
* with nothing recorded, the converted-file row plainly labelled as such. A cell is never invented.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

_CELL = re.compile(r"[A-Z]{1,3}[1-9][0-9]*")
_ROW = re.compile(r"row ([1-9][0-9]*)")
_CONVERTED = re.compile(r"csv:row ([1-9][0-9]*)")
DECLARED = "not in your file: a zero you declared"
PER_NET_PROFIT = "not in your file: a zero per your net profit"


def _synthetic(source: str) -> str | None:
    if source.startswith("declared:"):
        return DECLARED
    if source.startswith("netprofit:"):
        return PER_NET_PROFIT
    return None


def plain_ref(source_ref: str) -> str:
    """A reference with no recorded source, labelled for what it is."""
    found = _CONVERTED.fullmatch(source_ref.strip())
    if found:
        return f"row {found.group(1)} of the file Solwise made from yours (no cell recorded)"
    return source_ref


def owner_cell(source_ref: str, source: str | None, cells: bool) -> str:
    """One line's place in the owner's file. ``cells`` says whether this report's sources are cells at all."""
    if not source:
        return plain_ref(source_ref)
    if (made := _synthetic(source)) is not None:
        return made
    if (row := _ROW.fullmatch(source)) is not None:
        return f"row {row.group(1)} of your file"
    if cells and _CELL.fullmatch(source):
        return f"cell {source}"
    return f"your line id {source}"


def saved_owner_refs(report: Mapping[str, object], sources: Mapping[str, str | None] | None) -> dict[str, str]:
    """{line id: where it is in the owner's file} for every line of a saved report. A file whose own sources are not
    all cell-shaped is a file with line ids, so none of its ids is shown as a cell."""
    lines = report["provenance_summary"]["lines"]  # type: ignore[index]
    sources = sources or {}
    own = [s for s in sources.values() if s and _synthetic(s) is None and not _ROW.fullmatch(s)]
    cells = all(_CELL.fullmatch(s) for s in own)
    out: dict[str, str] = {}
    for line_id, line in lines.items():  # type: ignore[union-attr]
        line_ref = str(line["source_ref"])
        out[line_id] = owner_cell(line_ref, sources.get(line_id), cells)
    return out
