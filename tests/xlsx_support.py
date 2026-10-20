"""Build small, real .xlsx workbooks in tests with the standard library only (zip + XML), so no binary fixtures and no
dependency. Cells: str -> shared string (or inline with ``inline=True``), int/float -> number, ("date", serial) -> a
number in a date format, ("formula", cached_value) -> a formula cell with its cached value, None -> empty."""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape


def _col(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def make_xlsx(sheets: dict[str, list[list[object]]], *, inline: bool = False, hidden: tuple[str, ...] = (),
              date1904: bool = False, macro: bool = False, extra: dict[str, bytes] | None = None) -> bytes:
    shared: list[str] = []

    def sid(text: str) -> int:
        if text not in shared:
            shared.append(text)
        return shared.index(text)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        content_type = ("application/vnd.ms-excel.sheet.macroEnabled.main+xml" if macro else
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(len(sheets)))
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/xl/workbook.xml" ContentType="{content_type}"/>{overrides}</Types>')
        sheet_entries = "".join(
            f'<sheet name="{escape(name)}" sheetId="{i + 1}" r:id="rId{i + 1}"{" state=\"hidden\"" if name in hidden else ""}/>'
            for i, name in enumerate(sheets))
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   f'<workbookPr{" date1904=\"1\"" if date1904 else ""}/><sheets>{sheet_entries}</sheets></workbook>')
        rels = "".join(
            f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
            for i in range(len(sheets)))
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'{rels}<Relationship Id="rIdS" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
                   '<Relationship Id="rIdT" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        # style 0: general; style 1: built-in date (numFmtId 14); style 2: custom date "mm/dd/yyyy" (id 164)
        z.writestr("xl/styles.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<numFmts count="1"><numFmt numFmtId="164" formatCode="mm/dd/yyyy"/></numFmts>'
                   '<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/></cellXfs></styleSheet>')
        for i, (name, rows) in enumerate(sheets.items()):
            row_xml = []
            for r, row in enumerate(rows, 1):
                cells = []
                for c, value in enumerate(row):
                    ref = f"{_col(c)}{r}"
                    if value is None:
                        continue
                    if isinstance(value, tuple) and value[0] == "date":
                        cells.append(f'<c r="{ref}" s="{2 if len(value) > 2 else 1}"><v>{value[1]}</v></c>')
                    elif isinstance(value, tuple) and value[0] == "formula":
                        cached = value[1]
                        text = escape(value[2]) if len(value) > 2 else None   # ("formula", cached, "SUM(B2:B4)"): the formula itself
                        if cached is None:
                            cells.append(f'<c r="{ref}"><f>{text or "SUM(A1:A2)"}</f></c>')
                        elif isinstance(cached, str):
                            cells.append(f'<c r="{ref}" t="str"><f>{text or "CONCAT(A1)"}</f><v>{escape(cached)}</v></c>')
                        else:
                            cells.append(f'<c r="{ref}"><f>{text or "SUM(A1:A2)"}</f><v>{cached}</v></c>')
                    elif isinstance(value, bool):
                        cells.append(f'<c r="{ref}" t="b"><v>{int(value)}</v></c>')
                    elif isinstance(value, (int, float)):
                        cells.append(f'<c r="{ref}"><v>{value!r}</v></c>')
                    elif inline:
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
                    else:
                        cells.append(f'<c r="{ref}" t="s"><v>{sid(str(value))}</v></c>')
                row_xml.append(f'<row r="{r}">{"".join(cells)}</row>')
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                       '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       f'<sheetData>{"".join(row_xml)}</sheetData></worksheet>')
        strings = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
        z.writestr("xl/sharedStrings.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   f'{strings}</sst>')
        for path, data in (extra or {}).items():
            z.writestr(path, data)
    return buffer.getvalue()


def csv_rows_to_xlsx(csv_bytes: bytes, name: str = "Sheet1") -> bytes:
    """A CSV fixture as a one-sheet workbook: numbers that are plain numbers become number cells, the rest text."""
    import csv

    rows = []
    for row in csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))):
        out: list[object] = []
        for cell in row:
            text = cell.strip()
            try:
                out.append(float(text) if "." in text else int(text)) if text and text.lstrip("-").replace(".", "", 1).isdigit() else out.append(cell or None)
            except ValueError:
                out.append(cell or None)
        rows.append(out)
    return make_xlsx({name: rows})
