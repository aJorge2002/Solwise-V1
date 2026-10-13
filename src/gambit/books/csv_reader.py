"""Bounded, offline CSV reader for untrusted profit-and-loss files.

Standard library only. The reader decodes strictly (UTF-8, with or without a BOM), enforces size,
row, column and field limits, detects the delimiter from the header line alone, validates the
header, and returns plain strings. It never evaluates a cell: a value such as ``=1+1`` is just
text. Errors carry a stable code and a record number but never echo the content of a row.

Supported file layout (one row per statement line, "long" format):

    required columns  period_start, period_end, account, category, amount, currency, unit_scale
    optional columns  subcategory, line_role, accounting_basis, source_id

Header names are matched after lower-casing and replacing spaces and punctuation with ``_``.
Unknown columns are ignored and reported by name only.
"""

from __future__ import annotations

import codecs
import csv
import io
import re
from dataclasses import dataclass

REQUIRED_HEADERS = (
    "period_start",
    "period_end",
    "account",
    "category",
    "amount",
    "currency",
    "unit_scale",
)
OPTIONAL_HEADERS = ("subcategory", "line_role", "accounting_basis", "source_id")
KNOWN_HEADERS = frozenset(REQUIRED_HEADERS + OPTIONAL_HEADERS)

DELIMITERS = (",", ";", "\t", "|")
_HEADER_SCAN_CHARS = 4096


@dataclass(frozen=True, slots=True)
class Limits:
    """Configurable input budgets. Defaults are deliberately conservative."""

    max_bytes: int = 5 * 1024 * 1024
    max_rows: int = 5000
    max_columns: int = 30
    max_field_chars: int = 256


class CsvReadError(Exception):
    """A structural problem that stops reading. ``record`` is a 1-based record number."""

    def __init__(self, code: str, message: str, record: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.record = record


@dataclass(frozen=True, slots=True)
class CsvRow:
    record: int  # 1-based record number; the header is record 1, like a spreadsheet row
    values: dict[str, str]


@dataclass(frozen=True, slots=True)
class CsvTable:
    headers: tuple[str, ...]
    rows: tuple[CsvRow, ...]
    delimiter: str
    unrecognized_headers: tuple[str, ...]


def normalize_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().casefold()).strip("_")


def _decode(data: bytes, limits: Limits) -> str:
    if len(data) > limits.max_bytes:
        raise CsvReadError(
            "INPUT_TOO_LARGE",
            f"The file is {len(data)} bytes; the limit is {limits.max_bytes} bytes.",
        )
    if not data.strip():
        raise CsvReadError("EMPTY_FILE", "The file is empty.")
    # UTF-32 LE starts with the UTF-16 LE mark, so test the longer marks first.
    for mark in (codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        if data.startswith(mark):
            raise CsvReadError(
                "UNSUPPORTED_ENCODING",
                "UTF-16 and UTF-32 files are not supported. Save the file as UTF-8 CSV.",
            )
    if data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8) :]
    if b"\x00" in data:
        raise CsvReadError("INVALID_ENCODING", "The file contains NUL bytes and is not text.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise CsvReadError("INVALID_ENCODING", "The file is not valid UTF-8 text.") from None
    if not text.strip():
        raise CsvReadError("EMPTY_FILE", "The file is empty.")
    return text


def _detect_delimiter(text: str) -> str:
    """Choose the delimiter that makes the header line recognisable. Looks at one line only."""
    header_line = text.split("\n", 1)[0][:_HEADER_SCAN_CHARS]
    best, best_score = ",", -1
    for delimiter in DELIMITERS:
        try:
            names = next(csv.reader([header_line], delimiter=delimiter))
        except (csv.Error, StopIteration):
            continue
        score = sum(1 for name in names if normalize_header(name) in KNOWN_HEADERS)
        if score > best_score:  # ties keep the earlier (comma first) delimiter
            best, best_score = delimiter, score
    return best


def _read_header(record: list[str], limits: Limits) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if len(record) > limits.max_columns:
        raise CsvReadError(
            "TOO_MANY_COLUMNS",
            f"The header has {len(record)} columns; the limit is {limits.max_columns}.",
            1,
        )
    names: list[str] = []
    for raw in record:
        if len(raw) > limits.max_field_chars:
            raise CsvReadError("FIELD_TOO_LONG", "A header name is too long.", 1)
        name = normalize_header(raw)
        if not name:
            raise CsvReadError("INVALID_HEADER", "The header row contains an empty column name.", 1)
        names.append(name)
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise CsvReadError("DUPLICATE_HEADER", f"The column '{name}' appears more than once.", 1)
        seen.add(name)
    missing = [name for name in REQUIRED_HEADERS if name not in seen]
    if missing:
        raise CsvReadError(
            "MISSING_REQUIRED_HEADER", "Missing required column(s): " + ", ".join(missing) + ".", 1
        )
    unrecognized = tuple(name for name in names if name not in KNOWN_HEADERS)
    return tuple(names), unrecognized


def read_csv(data: bytes, limits: Limits = Limits()) -> CsvTable:
    """Parse ``data`` into a table of strings or raise :class:`CsvReadError`."""
    text = _decode(data, limits)
    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)

    headers: tuple[str, ...] = ()
    unrecognized: tuple[str, ...] = ()
    rows: list[CsvRow] = []
    record = 0
    try:
        for fields in reader:
            record += 1
            if record == 1:
                headers, unrecognized = _read_header(fields, limits)
                continue
            if not fields or all(not field.strip() for field in fields):
                continue  # blank line: skipped, but it still counts so row numbers match a spreadsheet
            if len(rows) >= limits.max_rows:
                raise CsvReadError(
                    "TOO_MANY_ROWS", f"The file has more than {limits.max_rows} data rows.", record
                )
            if len(fields) != len(headers):
                raise CsvReadError(
                    "MALFORMED_ROW",
                    f"Record {record} has {len(fields)} fields but the header has {len(headers)}.",
                    record,
                )
            if any(len(field) > limits.max_field_chars for field in fields):
                raise CsvReadError(
                    "FIELD_TOO_LONG",
                    f"A field in record {record} is longer than {limits.max_field_chars} characters.",
                    record,
                )
            # Columns Gambit does not use are dropped here, so unneeded data is never carried along.
            values = {name: field for name, field in zip(headers, fields) if name in KNOWN_HEADERS}
            rows.append(CsvRow(record=record, values=values))
    except csv.Error as exc:
        code = "FIELD_TOO_LONG" if "field larger than field limit" in str(exc) else "MALFORMED_CSV"
        raise CsvReadError(
            code, f"The CSV could not be parsed near line {reader.line_num}.", max(record, 1)
        ) from None

    if record == 0:
        raise CsvReadError("EMPTY_FILE", "The file is empty.")
    if not rows:
        raise CsvReadError("NO_DATA_ROWS", "The file has a header but no data rows.")
    return CsvTable(headers=headers, rows=tuple(rows), delimiter=delimiter, unrecognized_headers=unrecognized)
