"""Bounded reading of an untrusted CSV file into a grid of strings.

Standard library only. Limits are checked before and during parsing, the delimiter is chosen
from the shape of the first records (never by evaluating content), and nothing is executed: a
cell such as ``=SUM(A1:A3)`` is just text. Errors carry a code and a record number and never
quote the content of a row.
"""

from __future__ import annotations

import codecs
import csv
import io
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import islice

from gambit.books_import.contracts import ImportLimits

DELIMITERS = (",", ";", "\t", "|")
_SNIFF_RECORDS = 50
_MAGIC = (
    (b"PK\x03\x04", "a ZIP file or an Excel workbook (.xlsx)"),
    (b"\xd0\xcf\x11\xe0", "an older Excel or Office file (.xls)"),
    (b"%PDF", "a PDF document"),
    (b"{\\rtf", "a rich-text document"),
)


class GridError(Exception):
    def __init__(self, code: str, message: str, row: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.row = row


@dataclass(frozen=True, slots=True)
class Grid:
    """Every CSV record, padded to ``width``. ``rows[i]`` is record ``i + 1``."""

    rows: tuple[tuple[str, ...], ...]
    width: int
    delimiter: str | None
    encoding: str | None

    def cell(self, row_index: int, column_index: int) -> str:
        return self.rows[row_index][column_index]

    def is_blank(self, row_index: int) -> bool:
        return not any(cell.strip() for cell in self.rows[row_index])


def decode(data: bytes, limits: ImportLimits) -> tuple[str, str]:
    """Return (text, encoding). UTF-16 with a byte-order mark, else UTF-8 (with or without BOM), else strict Windows-1252."""
    if len(data) > limits.max_bytes:
        raise GridError(
            "INPUT_TOO_LARGE", f"The file is {len(data)} bytes; the limit is {limits.max_bytes} bytes."
        )
    if not data.strip():
        raise GridError("EMPTY_FILE", "The file is empty.")
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            raise GridError(
                "UNSUPPORTED_FILE_TYPE",
                f"The file looks like {kind}, not a CSV text file. Export or save it as CSV.",
            )
    for mark in (codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE):   # UTF-32 LE starts with the UTF-16 LE mark: test it first
        if data.startswith(mark):
            raise GridError("UNSUPPORTED_ENCODING", "UTF-32 files are not supported. Save the file as UTF-8 CSV.")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        # 2026-10-18: Excel's "Unicode Text" export. Only with a byte-order mark (never guessed), decoded strictly.
        try:
            text = data.decode("utf-16")
        except UnicodeDecodeError:
            raise GridError("INVALID_ENCODING", "The file is marked as UTF-16 but could not be read as text.") from None
        if not text.strip():
            raise GridError("EMPTY_FILE", "The file is empty.")
        return text, "utf-16"
    encoding = "utf-8"
    if data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8):]
        encoding = "utf-8-sig"
    if b"\x00" in data:
        raise GridError("INVALID_ENCODING", "The file contains NUL bytes and is not a text file.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            # Spreadsheet programs on Windows often save CSV this way. Amounts are plain ASCII,
            # so this can only change how accented letters in labels are shown.
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            raise GridError("INVALID_ENCODING", "The file is not UTF-8 or Windows-1252 text.") from None
        encoding = "cp1252"
    if not text.strip():
        raise GridError("EMPTY_FILE", "The file is empty.")
    return text, encoding


def _shape_score(text: str, delimiter: str) -> int:
    """How many of the first records split into the same number (> 1) of fields."""
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        counts = [len(record) for record in islice(reader, _SNIFF_RECORDS) if len(record) > 1]
    except csv.Error:
        return -1
    if not counts:
        return 0
    return Counter(counts).most_common(1)[0][1]


def choose_delimiter(text: str) -> str:
    best, best_score = ",", 0
    for delimiter in DELIMITERS:
        score = _shape_score(text, delimiter)
        if score > best_score:  # ties keep the earlier delimiter (comma first)
            best, best_score = delimiter, score
    return best


def _build(records: list[list[str]], limits: ImportLimits, delimiter: str | None, encoding: str | None) -> Grid:
    width = 0
    for record in records:
        for index in range(len(record) - 1, -1, -1):  # trailing empty columns are not data
            if record[index].strip():
                width = max(width, index + 1)
                break
    if width == 0:
        raise GridError("EMPTY_FILE", "The file has no values.")
    if len(records) * width > limits.max_cells:
        raise GridError("TOO_MANY_CELLS", f"The file has more than {limits.max_cells} cells.")
    rows = tuple(tuple((list(record) + [""] * width)[:width]) for record in records)
    return Grid(rows=rows, width=width, delimiter=delimiter, encoding=encoding)


def _used_width(record: Sequence[str]) -> int:
    for index in range(len(record) - 1, -1, -1):
        if record[index].strip():
            return index + 1
    return 0


def _check_record(record: Sequence[str], number: int, limits: ImportLimits) -> None:
    if number > limits.max_rows:
        raise GridError("TOO_MANY_ROWS", f"The file has more than {limits.max_rows} rows.", number)
    # Spreadsheet exports often pad rows with empty cells. Those are not columns, but a hard cap on
    # the raw count still bounds memory.
    if len(record) > limits.max_columns * 16 or _used_width(record) > limits.max_columns:
        raise GridError(
            "TOO_MANY_COLUMNS", f"Row {number} has more than {limits.max_columns} columns.", number
        )
    if any(len(field) > limits.max_field_chars for field in record):
        raise GridError(
            "FIELD_TOO_LONG",
            f"A cell in row {number} is longer than {limits.max_field_chars} characters.",
            number,
        )


def read_grid(data: bytes, limits: ImportLimits = ImportLimits()) -> Grid:
    text, encoding = decode(data, limits)
    delimiter = choose_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    records: list[list[str]] = []
    try:
        for record in reader:
            _check_record(record, len(records) + 1, limits)
            records.append(record)
    except csv.Error as exc:
        number = len(records) + 1
        if "field larger than field limit" in str(exc):
            raise GridError(
                "FIELD_TOO_LONG", f"A cell in row {number} is longer than {limits.max_field_chars} characters.", number
            ) from None
        raise GridError("MALFORMED_CSV", f"The CSV could not be parsed near row {number}.", number) from None
    return _build(records, limits, delimiter, encoding)


def grid_from_rows(rows: Sequence[Sequence[object]], limits: ImportLimits = ImportLimits()) -> Grid:
    """A grid from already-parsed rows (for example from another reader). Cells must be text."""
    records: list[list[str]] = []
    for number, row in enumerate(rows, start=1):
        if isinstance(row, (str, bytes)) or not isinstance(row, Sequence):
            raise GridError("MALFORMED_ROW", f"Row {number} is not a list of cells.", number)
        cells = ["" if cell is None else cell for cell in row]
        if not all(isinstance(cell, str) for cell in cells):
            raise GridError("MALFORMED_ROW", f"Row {number} contains a cell that is not text.", number)
        _check_record(cells, number, limits)
        records.append(cells)
    if not records:
        raise GridError("EMPTY_FILE", "There are no rows.")
    return _build(records, limits, None, None)
