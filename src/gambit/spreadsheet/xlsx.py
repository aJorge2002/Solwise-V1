"""Read .xlsx workbooks with the standard library only (M11): one sheet becomes CSV text that the existing P&L and sales
readers already understand, so every layout, question and check works unchanged.

What is read is Excel's own stored values. Formulas are never evaluated: a formula cell gives its cached result, and one
with no cached result is blank (unknown, never zero). Numbers are shown to Excel's 15 significant digits, so binary float
noise (4.4999999999999996) reads as Excel displays it (4.5). Cells in a date format become ISO dates.

Safety: only the workbook's own parts are opened (paths come from its relationships and must stay inside ``xl/``);
every part is size-capped while it is read, whatever the zip claims; any DOCTYPE or ENTITY declaration is refused
(no entity expansion); macro-enabled workbooks are refused; rows and columns are capped."""

from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal
from xml.etree import ElementTree

MAX_PART_BYTES = 50 * 1024 * 1024  # one XML part, uncompressed
MAX_ROWS = 200_100
MAX_COLUMNS = 256
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_DATE_BUILTINS = frozenset({14, 15, 16, 17, 22})
_TIME_BUILTINS = frozenset({18, 19, 20, 21, 45, 47})
_CELL_REF = re.compile(r"([A-Z]{1,3})(\d+)")

UNREADABLE = ("This Excel file could not be read. Save it again as .xlsx (Excel Workbook) or as CSV UTF-8 and upload it "
              "again.")


class XlsxError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def is_xlsx(data: bytes) -> bool:
    """A zip that contains an Excel workbook part. Decided from the bytes, not the file name."""
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "xl/workbook.xml" in z.namelist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


def _open(data: bytes) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError):
        raise XlsxError("not_a_workbook", UNREADABLE) from None
    if "xl/workbook.xml" not in z.namelist():
        raise XlsxError("not_a_workbook", UNREADABLE)
    return z


def _read(z: zipfile.ZipFile, name: str, *, required: bool = True) -> bytes | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        if required:
            raise XlsxError("not_a_workbook", UNREADABLE) from None
        return None
    if info.file_size > MAX_PART_BYTES:
        raise XlsxError("too_large", "This Excel file is too large to read. Remove unused sheets or rows, or save the "
                                     "sheet as CSV, and upload it again.")
    try:
        with z.open(info) as part:
            raw = part.read(MAX_PART_BYTES + 1)  # never trust the declared size alone
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, EOFError):
        raise XlsxError("not_a_workbook", UNREADABLE) from None
    if len(raw) > MAX_PART_BYTES:
        raise XlsxError("too_large", "This Excel file is too large to read. Remove unused sheets or rows, or save the "
                                     "sheet as CSV, and upload it again.")
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise XlsxError("unsafe", "This Excel file contains content Solwise does not accept. Save it again as .xlsx "
                                  "(Excel Workbook) or as CSV UTF-8 and upload it again.")
    return raw


def _xml(raw: bytes) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        raise XlsxError("not_a_workbook", UNREADABLE) from None


def _check_not_macro(z: zipfile.ZipFile) -> None:
    types = _read(z, "[Content_Types].xml", required=False) or b""
    if b"macroEnabled" in types or any(n.endswith("vbaProject.bin") for n in z.namelist()):
        raise XlsxError("macros", "Excel files with macros (.xlsm) are not accepted. Save a copy as .xlsx (Excel "
                                  "Workbook) or as CSV and upload that.")


def _sheets(z: zipfile.ZipFile) -> list[tuple[str, bool, str]]:
    """(name, hidden, part path inside the zip) for each sheet, in workbook order."""
    workbook = _xml(_read(z, "xl/workbook.xml"))
    rels_raw = _read(z, "xl/_rels/workbook.xml.rels")
    targets = {r.get("Id"): r.get("Target", "") for r in _xml(rels_raw).iter(f"{PKG_REL_NS}Relationship")}
    found = []
    for sheet in workbook.iter(f"{NS}sheet"):
        target = targets.get(sheet.get(f"{REL_NS}id"), "")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target))
        if not path.startswith("xl/") or ".." in path.split("/"):
            continue  # a part outside the workbook is never opened
        found.append((sheet.get("name", "Sheet"), sheet.get("state") in ("hidden", "veryHidden"), path))
    if not found:
        raise XlsxError("not_a_workbook", UNREADABLE)
    return found


def sheet_names(data: bytes) -> list[tuple[str, bool]]:
    """[(sheet name, hidden)] in workbook order."""
    with _open(data) as z:
        _check_not_macro(z)
        return [(name, hidden) for name, hidden, _path in _sheets(z)]


def first_visible_sheet(data: bytes) -> int:
    return next((i for i, (_name, hidden) in enumerate(sheet_names(data)) if not hidden), 0)


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    raw = _read(z, "xl/sharedStrings.xml", required=False)
    if raw is None:
        return []
    return ["".join(t.text or "" for t in si.iter(f"{NS}t")) for si in _xml(raw).iter(f"{NS}si")]


def _format_kind(code: str) -> str | None:
    plain = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code).lower()
    if "y" in plain or "d" in plain:
        return "date"
    if "h" in plain or "s" in plain:
        return "time"
    return None


def _style_kinds(z: zipfile.ZipFile) -> tuple[list[str | None], bool]:
    """Per cell style index: "date", "time" or None; and whether the workbook uses the 1904 date system."""
    workbook = _xml(_read(z, "xl/workbook.xml"))
    pr = workbook.find(f"{NS}workbookPr")
    date1904 = pr is not None and pr.get("date1904") in ("1", "true")
    raw = _read(z, "xl/styles.xml", required=False)
    if raw is None:
        return [], date1904
    styles = _xml(raw)
    custom = {int(n.get("numFmtId", "-1")): n.get("formatCode", "") for n in styles.iter(f"{NS}numFmt")}
    kinds: list[str | None] = []
    xfs = styles.find(f"{NS}cellXfs")
    for xf in (xfs.findall(f"{NS}xf") if xfs is not None else []):
        fmt = int(xf.get("numFmtId", "0") or 0)
        if fmt in _DATE_BUILTINS:
            kinds.append("date")
        elif fmt in _TIME_BUILTINS:
            kinds.append("time")
        elif fmt in custom:
            kinds.append(_format_kind(custom[fmt]))
        else:
            kinds.append(None)
    return kinds, date1904


def _number(text: str) -> str:
    """Excel's displayed value: 15 significant digits, no exponent, no trailing zeros."""
    try:
        value = float(text)
    except ValueError:
        return text
    rounded = Decimal(format(value, ".15g"))
    if rounded == rounded.to_integral_value():
        return str(int(rounded))
    return format(rounded.normalize(), "f")


def _serial(text: str, kind: str, date1904: bool) -> str:
    try:
        value = float(text)
    except ValueError:
        return text
    base = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 30)
    moment = base + timedelta(days=value)
    moment = moment.replace(microsecond=0) + timedelta(seconds=round(moment.microsecond / 1_000_000))
    if kind == "time" and value < 1:
        return moment.strftime("%H:%M:%S")
    if moment.hour or moment.minute or moment.second:
        return moment.strftime("%Y-%m-%d %H:%M:%S")
    return moment.strftime("%Y-%m-%d")


_ISO_CELL = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?(?:Z|[+-]00:?00)?")


def _iso_date(text: str) -> str:
    """A ``t="d"`` cell, shown the way a serial date is: 2026-04-01, or with its time when it has one. Anything that is
    not a plain ISO date (a time-zone offset other than UTC, a malformed value) is kept as written, never re-dated."""
    m = _ISO_CELL.fullmatch(text.strip())
    if not m:
        return text
    try:
        moment = datetime(int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0), int(m[5] or 0), int(m[6] or 0))
    except ValueError:
        return text
    if moment.hour or moment.minute or moment.second:
        return moment.strftime("%Y-%m-%d %H:%M:%S")
    return moment.strftime("%Y-%m-%d")


def _column(letters: str) -> int:
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - 64)
    return index - 1


def sheet_to_csv(data: bytes, index: int) -> bytes:
    """Sheet ``index`` (0-based) as UTF-8 CSV bytes."""
    with _open(data) as z:
        _check_not_macro(z)
        sheets = _sheets(z)
        if not 0 <= index < len(sheets):
            raise XlsxError("no_sheet", "That sheet is not in this Excel file.")
        shared = _shared_strings(z)
        kinds, date1904 = _style_kinds(z)
        sheet = _xml(_read(z, sheets[index][2]))
    grid: dict[int, dict[int, str]] = {}
    width = 0
    next_row = 0
    for row in sheet.iter(f"{NS}row"):
        r = int(row.get("r", next_row + 1)) - 1
        next_row = r + 1
        if r >= MAX_ROWS:
            raise XlsxError("too_large", "This sheet has too many rows. Split it, or save it as CSV and upload it again.")
        next_col = 0
        for cell in row.findall(f"{NS}c"):
            ref = _CELL_REF.fullmatch(cell.get("r", ""))
            c = _column(ref.group(1)) if ref else next_col
            next_col = c + 1
            if c >= MAX_COLUMNS:
                raise XlsxError("too_large", "This sheet has too many columns. Remove unused ones, or save it as CSV.")
            kind_attr = cell.get("t", "n")
            v = cell.find(f"{NS}v")
            text = v.text if v is not None and v.text is not None else None
            if kind_attr == "inlineStr":
                value = "".join(t.text or "" for t in cell.iter(f"{NS}t"))
            elif text is None:
                value = ""  # empty, or a formula with no cached result: unknown, never zero
            elif kind_attr == "s":
                try:
                    value = shared[int(text)]
                except (ValueError, IndexError):
                    raise XlsxError("not_a_workbook", UNREADABLE) from None
            elif kind_attr == "b":
                value = "TRUE" if text == "1" else "FALSE"
            elif kind_attr == "d":   # an ISO 8601 date cell (2026-04-01T00:00:00.000Z): written like a serial date
                value = _iso_date(text)
            elif kind_attr in ("str", "e"):
                value = text
            else:
                style = int(cell.get("s", "0") or 0)
                fmt = kinds[style] if style < len(kinds) else None
                value = _serial(text, fmt, date1904) if fmt else _number(text)
            if value != "":
                grid.setdefault(r, {})[c] = value
                width = max(width, c + 1)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    last = max(grid) if grid else -1
    for r in range(last + 1):
        cells = grid.get(r, {})
        writer.writerow([cells.get(c, "") for c in range(width)])
    return out.getvalue().encode("utf-8")


# ---------------------------------------------------------------- formula audit (2026-10-19)

_SUM = re.compile(r"^SUM\((.+)\)$", re.IGNORECASE)
_RANGE = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?$")
_PLUS_MINUS = re.compile(r"^[+-]?\$?[A-Z]{1,3}\$?\d+(?:\s*[+-]\s*\$?[A-Z]{1,3}\$?\d+)+$")
_TERM = re.compile(r"([+-]?)\s*\$?([A-Z]{1,3})\$?(\d+)")
STALE_TOLERANCE = Decimal("0.005")   # half a cent: anything further apart is a different number, not float noise
MAX_LISTED = 12


class FormulaAudit:
    """What the workbook's formulas say about its saved values. Nothing is evaluated for reading: the saved values are what the readers
    use. This only reports (a) formula cells with no saved result, read as unknown, and (b) simple SUM / plus-minus formulas whose saved
    result differs from the saved cells they cover (a workbook saved without recalculating), and (c) links to other workbooks."""

    __slots__ = ("formulas", "uncached", "stale", "external_links", "checked")

    def __init__(self) -> None:
        self.formulas = 0
        self.uncached: list[str] = []
        self.stale: list[tuple[str, str, str, str]] = []   # (cell, formula, saved result, what its saved cells give)
        self.external_links = False
        self.checked = 0


def _cells_in(arg: str) -> list[tuple[int, int]] | None:
    m = _RANGE.match(arg.strip().upper())
    if not m:
        return None
    c1, r1 = _column(m.group(1)), int(m.group(2))
    c2, r2 = (_column(m.group(3)), int(m.group(4))) if m.group(3) else (c1, r1)
    if (c2 - c1 + 1) * (r2 - r1 + 1) > 50_000:
        return None
    return [(r, c) for r in range(min(r1, r2), max(r1, r2) + 1) for c in range(min(c1, c2), max(c1, c2) + 1)]


def formula_audit(data: bytes, index: int) -> FormulaAudit:
    """Audit sheet ``index`` (0-based). Never raises for an odd formula: anything it cannot check is simply not checked."""
    audit = FormulaAudit()
    with _open(data) as z:
        _check_not_macro(z)
        sheets = _sheets(z)
        if not 0 <= index < len(sheets):
            raise XlsxError("no_sheet", "That sheet is not in this Excel file.")
        audit.external_links = any(n.startswith("xl/externalLinks/") for n in z.namelist())
        kinds, _date1904 = _style_kinds(z)
        sheet = _xml(_read(z, sheets[index][2]))
    numbers: dict[tuple[int, int], Decimal | None] = {}   # None: a formula with no saved result (unknown)
    formulas: list[tuple[str, str, Decimal | None]] = []
    next_row = 0
    for row in sheet.iter(f"{NS}row"):
        r = int(row.get("r", next_row + 1))
        next_row = r
        next_col = 0
        for cell in row.findall(f"{NS}c"):
            ref = _CELL_REF.fullmatch(cell.get("r", ""))
            c = _column(ref.group(1)) if ref else next_col
            next_col = c + 1
            f = cell.find(f"{NS}f")
            v = cell.find(f"{NS}v")
            text = v.text if v is not None and v.text is not None else None
            kind_attr = cell.get("t", "n")
            style = int(cell.get("s", "0") or 0)
            numeric = kind_attr == "n" and not (style < len(kinds) and kinds[style])
            value: Decimal | None = None
            if text is not None and numeric:
                try:
                    value = Decimal(_number(text))
                except ArithmeticError:
                    value = None
            if f is not None:
                audit.formulas += 1
                label = f"{column_name(c)}{r}"
                if text is None:
                    audit.uncached.append(label)
                    numbers[(r, c)] = None
                    continue
                if f.text and numeric and value is not None:
                    formulas.append((label, f.text.strip(), value))
            if value is not None:
                numbers[(r, c)] = value

    def total(cells: list[tuple[int, int]]) -> Decimal | None:
        out = Decimal(0)
        for key in cells:
            if key in numbers and numbers[key] is None:
                return None   # a cell it covers has no saved result: cannot be checked
            out += numbers.get(key) or Decimal(0)
        return out

    for label, formula, saved in formulas:
        computed: Decimal | None = None
        if (m := _SUM.match(formula)) is not None:
            cells: list[tuple[int, int]] = []
            for arg in m.group(1).split(","):
                found = _cells_in(arg)
                if found is None:
                    cells = []
                    break
                cells.extend(found)
            computed = total(cells) if cells else None
        elif _PLUS_MINUS.match(formula.upper()):
            computed = Decimal(0)
            for sign, col, row_number in _TERM.findall(formula.upper()):
                part = total([(int(row_number), _column(col))])
                if part is None:
                    computed = None
                    break
                computed += -part if sign == "-" else part
        if computed is None:
            continue
        audit.checked += 1
        if abs(computed - saved) > STALE_TOLERANCE:
            audit.stale.append((label, formula, _number(str(saved)), _number(str(computed))))
    return audit


def column_name(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name
