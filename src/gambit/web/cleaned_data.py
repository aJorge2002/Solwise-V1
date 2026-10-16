"""Owner-only exports from the same importer results used for analysis. No I/O or formulas.

XLSX identifiers and formula-looking text stay text; confirmed quantities and amounts are
numeric when Excel can retain their precision. CSV formula-looking strings are escaped.
"""
from __future__ import annotations

import csv
import io
import zipfile
import re
from dataclasses import dataclass, fields
from decimal import Decimal
from xml.sax.saxutils import escape

from gambit.books_import.grid import read_grid, GridError
from gambit.sales_import.contracts import SalesLine
from gambit.sales_import.reader import read_sales_grid


@dataclass
class CleanedData:
    headers: list[str]
    rows: list[list[str]]
    issues: list[list[str]]
    changes: list[list[str]]
    status: str

    @property
    def sheets(self):
        return {
            "Cleaned data": [self.headers, *self.rows],
            "Issues": [["source", "issue", "details", "source_values"], *self.issues],
            "Changes": [["source", "change", "details"], *self.changes],
        }


def value(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, Decimal):
        return format(v, "f")
    return str(v)


def sales_data(result, record) -> CleanedData:
    names = [f.name for f in fields(SalesLine)]
    rows = [[value(getattr(line, n)) for n in names] for line in result.lines]
    issues, changes = [], []
    try:
        grid = read_sales_grid(record.data)
    except GridError:
        grid = None
    source = record.sheets[record.sheet_index][0] if record.sheets else record.filename
    contacts = set(result.contact_columns)
    currency_col = next((i for i, h in enumerate(result.headings) if h.strip().casefold() in ("currency", "currency code", "ccy")), None)
    order_currencies = {n: order['currency'] for order in result.evidence.get('orders', ()) for n in order['source_rows']}
    for line, row in zip(result.lines, rows):
        row.append(order_currencies.get(line.source_row) or
                   (grid.rows[line.source_row - 1][currency_col].strip() if grid and currency_col is not None else record.currency))
    names.append("currency")
    accepted = result.accepted_source_rows
    if result.layout == 'shopify_orders':
        changes.append([source, 'order grouping and derivation', json_row(dict(result.evidence))])
    for p in result.problems:
        issues.append([", ".join(str(n) for n in p.rows), p.code, p.message, ""])
    for q in result.questions:
        issues.append(["", q.question_id, q.prompt, ""])
    for c in result.checks:
        if not c.passed:
            issues.append([", ".join(str(n) for n in c.rows), c.name, c.detail, ""])
    if grid:
        for n, row in enumerate(grid.rows, 1):
            if n <= (result.header_row or 0) or not any(c.strip() for c in row):
                continue
            if n not in accepted:
                # Recover every excluded source row, including unresolved dates/amounts.
                raw = ["(contact dropped)" if i in contacts else c for i, c in enumerate(row)]
                issues.append([f"{source}: row {n}", "not_in_analysis", "Resolve the questions or source row; never assumed zero.", json_row(raw)])
        for line in result.lines:
            row = grid.rows[line.source_row - 1]
            for i, field in result.columns.items():
                if not hasattr(line, field.value):
                    continue
                old, new = row[i], value(getattr(line, field.value))
                if old != new:
                    changes.append([f"{source}: row {line.source_row}, column {i + 1}", field.value, json_row([old, new])])
    changes.insert(0, [source, "matching", json_row({str(i + 1): f.value for i, f in result.columns.items()})])
    changes.append([source, "format", "ISO dates; decimal amounts; blank remains unknown; identifiers are text. CSV formula-like text gets a leading apostrophe; use XLSX to preserve it exactly."])
    return CleanedData(names, rows, issues, changes, str(result.status))


def json_row(row):
    import json
    return json.dumps(row, ensure_ascii=False)


def saved_sales_data(upload, lines):
    names = [f.name for f in fields(SalesLine)]
    rows = [[value(getattr(line, n)) for n in names] for line in lines]
    import json
    matching = json.loads(upload.matching_json)
    names.append("currency")
    for row in rows:
        row.append(matching.get("currency", "USD"))
    issues = [["", "saved_upload", f"{upload.rows_left_out} source rows left out. Original excluded records were available in the intake issues download; they are not stored after saving.", ""]] if upload.rows_left_out else []
    return CleanedData(names, rows, issues, [["", "saved matching", upload.matching_json]], "saved")


def extracted_data(record):
    """Recover an unclassified table without inventing financial semantics."""
    from gambit.sales_import.contacts import contact_columns
    grid = read_sales_grid(record.data)
    contacts = set(contact_columns(grid.rows[0], grid.rows[1:]))
    headers = [f"column_{i + 1}" for i in range(grid.width)]
    rows = [[str(n), *("(contact dropped)" if i in contacts else c.strip() for i, c in enumerate(row))]
            for n, row in enumerate(grid.rows, 1) if any(c.strip() for c in row)]
    return CleanedData(["source_row", *headers], rows,
                       [["", "unclassified", "Extracted table only. No dates, amounts or business meaning have been assumed; analysis is unavailable until the document type and mapping are confirmed.", ""]],
                       [[record.filename, "extraction", "Whitespace trimmed; row order and blanks retained; contact columns dropped. No numerical transformations."]], "needs classification")


def pdf_data(record):
    rows = [[str(p), str(n), line] for p, page in enumerate(record.pdf.text.pages, 1)
            for n, line in enumerate(page, 1)]
    return CleanedData(["page", "line", "text"], rows,
                       [["", "text_only", "Text extraction only; not confirmed financial data. Use the existing consented PDF reader or export a spreadsheet. Scans need OCR, which is unavailable.", ""]],
                       [[record.filename, "PDF text extraction", "Contact details masked; page and line references retained; no model called for this download."]], "text extraction only")


def balance_data(record, options):
    from gambit.balance.reader import read_statement
    from gambit.balance.model import BalanceReject
    try:
        statement = read_statement(record.data, options)
    except BalanceReject:
        return extracted_data(record)
    rows = [[", ".join(map(str, line.source_rows or (line.row,))), line.code or "", line.label,
             line.section or "", line.role, day, value(cell.amount), cell.kind,
             statement.currency or "", "1" if statement.unit_scale is not None else "unconfirmed"]
            for line in statement.lines for day, cell in zip(statement.dates, line.values)]
    issues = [[str(i.row or ""), i.code, i.message, ""] for i in statement.issues]
    issues += [[str(q.row or ""), q.id, q.prompt, ""] for q in statement.questions]
    issues += [[str(i.row), "excluded", i.reason, i.text] for i in statement.ignored]
    changes = [[str(l.row), "source to normalized line", json_row([l.label, l.section, l.role, list(l.notes)])] for l in statement.lines]
    changes.append([record.filename, "units", f"File scale: {statement.unit_scale}; normalized amount scale is 1 only when units are confirmed."])
    return CleanedData(["source_rows", "account_code", "account", "section", "role", "as_at", "amount", "value_state", "currency", "unit_scale"], rows, issues, changes,
                       "needs clarification" if statement.questions else "ready")


def document_data(result, record):
    from dataclasses import is_dataclass, asdict
    def flatten(obj, prefix=""):
        if is_dataclass(obj):
            obj = asdict(obj)
        if isinstance(obj, dict):
            return {k: v for name, child in obj.items() for k, v in flatten(child, prefix + str(name) + ".").items()}
        return {prefix.rstrip("."): value(obj)}
    records = getattr(result, "deals", ()) or getattr(result, "reps", ()) or getattr(result, "rows", ())
    dictionaries = [flatten(r) for r in records]
    headers = list(dict.fromkeys(k for row in dictionaries for k in row))
    rows = [[r.get(k, "") for k in headers] for r in dictionaries]
    notes = [[record.filename, "interpretation", str(n)] for n in getattr(result, "notes", ())]
    issues = [["", "review", str(n), ""] for n in getattr(result, "issues", ())]
    if getattr(result, "reject", ""):
        issues.append(["", "rejected", result.reject, ""])
    return CleanedData(headers, rows, issues, notes, result.status)


def statement_data(result, record) -> CleanedData:
    # Exactly the canonical bytes sent to analyze_and_save, including source_id.
    canonical = result.canonical_csv or b""
    if isinstance(canonical, bytes):
        canonical = canonical.decode("utf-8-sig")
    table = list(csv.reader(io.StringIO(canonical)))
    if table:
        headers, rows = table[0], table[1:]
    else:
        headers = ["source", "account", "category", "amount", "value_state"]
        rows = [[r.source.ref if r.source else "declared", r.account, r.category, r.amount, r.value_state]
                for r in result.records]
    issues = [[getattr(i, "ref", "") or "", getattr(i, "code", "issue"), getattr(i, "message", str(i)), ""]
              for i in result.issues]
    issues += [[e.ref or "", "excluded", e.reason, e.label] for e in result.excluded]
    issues += [["", q.id, q.question, ""] for q in result.clarifications]
    if not table:
        try:
            grid = read_grid(record.data)
            issues += [[str(n), "unconfirmed_source", "Source extraction only; resolve the questions before analysis.", json_row(list(row))]
                       for n, row in enumerate(grid.rows, 1) if any(c.strip() for c in row)]
        except GridError:
            pass
    changes = [[r.source.ref if r.source else "declared", r.mapping_basis, json_row([r.original_label, r.account, r.amount, list(r.notes)])]
               for r in result.records]
    if record.pdf:
        changes += [[s.where, "PDF verified extraction", json_row([s.label, s.column, s.amount])] for s in record.pdf.sources]
    return CleanedData(headers, rows, issues, changes, str(result.status))


def csv_bytes(table):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    for row in table:
        writer.writerow(["'" + str(c) if (str(c).lstrip().startswith(("=", "+", "@")) or
                         (str(c).lstrip().startswith("-") and not re.fullmatch(r"-\d+(?:\.\d+)?", str(c)))) else c for c in row])
    return out.getvalue().encode("utf-8-sig")


def xlsx_bytes(sheets):
    """Minimal OOXML workbook; no executable cells, external links or formulas."""
    out = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        overrides = ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, len(sheets) + 1))
        z.writestr('[Content_Types].xml', f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>{overrides}</Types>')
        z.writestr('_rels/.rels', f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        entries = ''.join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(sheets, 1))
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>{entries}</sheets></workbook>')
        entries = ''.join(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
        z.writestr('xl/_rels/workbook.xml.rels', f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{entries}</Relationships>')
        for i, table in enumerate(sheets.values(), 1):
            rows = []
            numeric = {j for j, h in enumerate(table[0]) if h in {"amount", "gross_amount", "discount", "tax", "tip", "quantity", "unit_price", "unit_scale"} or h.endswith(".value")} if table else set()
            for n, row in enumerate(table, 1):
                # OOXML escaping preserves control characters without generating invalid XML.
                def xml_text(c):
                    text = re.sub(r"_x([0-9A-Fa-f]{4})_", r"_x005F_x\1_", str(c))
                    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", lambda m: f"_x{ord(m[0]):04X}_", text)
                    return escape(text)
                cells = []
                for j, c in enumerate(row):
                    if n > 1 and j in numeric and re.fullmatch(r"-?\d+(?:\.\d+)?", str(c)) and len(Decimal(str(c)).normalize().as_tuple().digits) <= 15:
                        cells.append(f'<c t="n"><v>{c}</v></c>')
                    else:
                        cells.append(f'<c t="inlineStr"><is><t xml:space="preserve">{xml_text(c)}</t></is></c>')
                cells = ''.join(cells)
                rows.append(f'<row r="{n}">{cells}</row>')
            z.writestr(f'xl/worksheets/sheet{i}.xml', f'<worksheet xmlns="{ns}"><sheetData>{"".join(rows)}</sheetData></worksheet>')
    return out.getvalue()
