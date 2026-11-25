"""Synthetic workbooks for the statement interpreter tests (stdlib only, no binary fixtures).

``Solwise_PnL_Test.xlsx`` (the owner's 12-month workbook) was not in the repository (samples/, examples/,
tests/fixtures) when this was written, so ``pnl_12_months`` rebuilds the same relationships synthetically: gross
product sales, discounts and refunds (stated negative), a derived "Net product sales" subtotal, shipping revenue and a
"Total revenue" that adds the subtotal to shipping. October 2025 uses the figures from the bug report exactly.

Cells: str -> text, int/float/Decimal -> number, ``F("SUM(B5:B7)", cached)`` -> a formula with its cached result
(``cached=None`` -> no cached value), ``Shared(master_ref, si, cached, text=None)`` -> part of a shared formula."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from xml.sax.saxutils import escape

MONTHS = ("Jan 2025", "Feb 2025", "Mar 2025", "Apr 2025", "May 2025", "Jun 2025", "Jul 2025", "Aug 2025", "Sep 2025",
          "Oct 2025", "Nov 2025", "Dec 2025")


@dataclass(frozen=True)
class F:
    text: str
    cached: object = None


@dataclass(frozen=True)
class Shared:
    """A shared-formula cell: the master carries ``text`` and ``ref``; the others only the group id."""
    si: int
    cached: object
    text: str | None = None
    ref: str | None = None


def col(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def _num(value: object) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    return repr(value) if isinstance(value, float) else str(value)


def _cell(ref: str, value: object, sid) -> str:
    if value is None:
        return ""
    if isinstance(value, F):
        v = "" if value.cached is None else (f'<v>{escape(value.cached)}</v>' if isinstance(value.cached, str)
                                              else f"<v>{_num(value.cached)}</v>")
        t = ' t="str"' if isinstance(value.cached, str) else ""
        return f'<c r="{ref}"{t}><f>{escape(value.text)}</f>{v}</c>'
    if isinstance(value, Shared):
        v = "" if value.cached is None else f"<v>{_num(value.cached)}</v>"
        if value.text is not None:
            return f'<c r="{ref}"><f t="shared" ref="{value.ref}" si="{value.si}">{escape(value.text)}</f>{v}</c>'
        return f'<c r="{ref}"><f t="shared" si="{value.si}"/>{v}</c>'
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float, Decimal)):
        return f'<c r="{ref}"><v>{_num(value)}</v></c>'
    return f'<c r="{ref}" t="s"><v>{sid(str(value))}</v></c>'


def workbook(sheets: dict[str, list[list[object]]], *, extra: dict[str, bytes] | None = None) -> bytes:
    shared: list[str] = []

    def sid(text: str) -> int:
        if text not in shared:
            shared.append(text)
        return shared.index(text)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(sheets)))
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/'
                   'workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+'
                   f'xml"/>{overrides}</Types>')
        entries = "".join(f'<sheet name="{escape(name)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
                          for i, name in enumerate(sheets))
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/'
                   'spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
                   f'relationships"><workbookPr/><sheets>{entries}</sheets></workbook>')
        rels = "".join(
            f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            f'worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(sheets)))
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                   f'package/2006/relationships">{rels}<Relationship Id="rIdS" Type="http://schemas.openxmlformats.org/'
                   'officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
        for i, rows in enumerate(sheets.values()):
            xml = []
            for r, row in enumerate(rows, 1):
                cells = "".join(_cell(f"{col(c)}{r}", value, sid) for c, value in enumerate(row))
                xml.append(f'<row r="{r}">{cells}</row>')
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                       '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/'
                       f'spreadsheetml/2006/main"><sheetData>{"".join(xml)}</sheetData></worksheet>')
        z.writestr("xl/sharedStrings.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
                   f'2006/main">{"".join(f"<si><t>{escape(s)}</t></si>" for s in shared)}</sst>')
        for path, data in (extra or {}).items():
            z.writestr(path, data)
    return buffer.getvalue()


def D(text: str) -> Decimal:
    return Decimal(text)


def _monthly(base: str, step: str, october: str | None = None) -> list[Decimal]:
    values = [D(base) + D(step) * i for i in range(12)]
    if october is not None:
        values[9] = D(october)
    return values


def pnl_figures() -> dict[str, list[Decimal]]:
    """The 12 months of the synthetic Solwise_PnL_Test workbook (October from the bug report)."""
    gross = _monthly("11000.00", "137.15", "12002.00")
    discounts = [-(g * D("0.05")).quantize(D("0.01")) for g in gross]
    discounts[9] = D("-594.25")
    refunds = [-(g * D("0.035")).quantize(D("0.01")) for g in gross]
    refunds[9] = D("-440.55")
    shipping = _monthly("700.00", "8.35", "757.55")
    product = [(g * D("0.30")).quantize(D("0.01")) for g in gross]
    fulfilment = [(s * D("0.92")).quantize(D("0.01")) for s in shipping]
    fees = [(g * D("0.029")).quantize(D("0.01")) for g in gross]
    marketing = _monthly("1400.00", "25.00")
    salaries = [D("3200.00")] * 12
    software = [D("265.00")] * 12
    rent = [D("1100.00")] * 12
    orders = [210 + 3 * i for i in range(12)]
    orders[9] = 231
    visitors = [7000 + 90 * i for i in range(12)]
    return {"gross": gross, "discounts": discounts, "refunds": refunds, "shipping": shipping, "product": product,
            "fulfilment": fulfilment, "fees": fees, "marketing": marketing, "salaries": salaries,
            "software": software, "rent": rent, "orders": orders, "visitors": visitors}


def pnl_rows(*, formulas: bool = True, cached: bool = True, total_column: bool = True, kpis: bool = True,
             tweak: dict | None = None) -> list[list[object]]:
    """The formatted 12-month P&L: title, units, month headings, sections, subtotals, margins, KPIs and a Total column.

    ``tweak`` changes a stated cell after the figures are built: {(label, month_index): value}."""
    f = pnl_figures()
    n = 12
    last = col(n)            # M: December
    total_col = col(n + 1)   # N: the Total column
    rows: list[list[object]] = []
    positions: dict[str, int] = {}
    truth: dict[str, list[Decimal]] = {}   # every line's true figures, whatever the cells cache

    def put(label: str, values: list[object] | None = None) -> int:
        rows.append([label] + (values or []))
        positions[label] = len(rows)
        return len(rows)

    put("Solwise Test Store")
    put("Profit and Loss, January to December 2025 (amounts in USD)")
    rows.append(["Line", *MONTHS] + (["Total 2025"] if total_column else []))
    put("Revenue")

    def money(label: str, values: list[Decimal]) -> int:
        truth[label] = list(values)
        r = len(rows) + 1
        cells: list[object] = list(values)
        if total_column:
            total = sum(values, D("0"))
            cells.append(F(f"SUM(B{r}:{last}{r})", total if cached else None) if formulas else total)
        return put(label, cells)

    def derived(label: str, parts: list[str], signs: list[int] | None = None, sum_range: tuple[str, str] | None = None) -> int:
        r = len(rows) + 1
        signs = signs or [1] * len(parts)
        cells: list[object] = []
        totals = D("0")
        for i in range(n):
            letter = col(i + 1)
            value = sum((s * _value(p, i) for p, s in zip(parts, signs)), D("0"))
            totals += value
            truth.setdefault(label, []).append(value)
            if not formulas:
                cells.append(value)
                continue
            if sum_range is not None:
                text = f"SUM({letter}{positions[sum_range[0]]}:{letter}{positions[sum_range[1]]})"
            else:
                text = "".join(("+" if s > 0 else "-") + f"{letter}{positions[p]}" for p, s in zip(parts, signs)).lstrip("+")
            cells.append(F(text, value if cached else None))
        if total_column:
            cells.append(F(f"SUM(B{r}:{last}{r})", totals if cached else None) if formulas else totals)
        return put(label, cells)

    def _value(label: str, i: int) -> Decimal:
        return truth[label][i]

    money("Gross product sales", f["gross"])
    money("Discounts", f["discounts"])
    money("Refunds", f["refunds"])
    derived("Net product sales", ["Gross product sales", "Discounts", "Refunds"],
            sum_range=("Gross product sales", "Refunds"))
    money("Shipping revenue", f["shipping"])
    derived("Total revenue", ["Net product sales", "Shipping revenue"])
    rows.append([])
    put("Cost of revenue")
    money("Product costs", f["product"])
    money("Fulfilment", f["fulfilment"])
    money("Payment processing fees", f["fees"])
    derived("Total cost of revenue", ["Product costs", "Fulfilment", "Payment processing fees"],
            sum_range=("Product costs", "Payment processing fees"))
    derived("Gross profit", ["Total revenue", "Total cost of revenue"], [1, -1])
    r = len(rows) + 1
    rows.append(["Gross margin"] + [
        F(f"{col(i + 1)}{positions['Gross profit']}/{col(i + 1)}{positions['Total revenue']}",
          (_value("Gross profit", i) / _value("Total revenue", i)).quantize(D("0.0001")) if cached else None)
        if formulas else f"{(100 * _value('Gross profit', i) / _value('Total revenue', i)).quantize(D('0.1'))}%"
        for i in range(n)])
    positions["Gross margin"] = r
    rows.append([])
    put("Operating expenses")
    money("Marketing", f["marketing"])
    money("Salaries and wages", f["salaries"])
    money("Software subscriptions", f["software"])
    money("Rent", f["rent"])
    derived("Total operating expenses", ["Marketing", "Salaries and wages", "Software subscriptions", "Rent"],
            sum_range=("Marketing", "Rent"))
    derived("Operating income", ["Gross profit", "Total operating expenses"], [1, -1])
    if kpis:
        rows.append([])
        put("Key metrics")
        put("Orders", list(f["orders"]) + ([sum(f["orders"])] if total_column else []))
        put("Website visitors", list(f["visitors"]) + ([sum(f["visitors"])] if total_column else []))
        rows.append(["Conversion rate"] + [f"{(D(o) * 100 / D(v)).quantize(D('0.01'))}%" for o, v in
                                           zip(f["orders"], f["visitors"])])
        rows.append(["Average order value"] + [(_value("Total revenue", i) / D(f["orders"][i])).quantize(D("0.01"))
                                               for i in range(n)])
    for (label, month), value in (tweak or {}).items():
        row = rows[positions[label] - 1]
        old = row[month + 1]
        row[month + 1] = F(old.text, value) if isinstance(old, F) else value
    return rows


def pnl_workbook(**kwargs) -> bytes:
    return workbook({"P&L 2025": pnl_rows(**kwargs)})


def row_of(rows: list[list[object]], label: str) -> int:
    return next(i + 1 for i, row in enumerate(rows) if row and row[0] == label)


def csv_of(rows: list[list[object]]) -> bytes:
    """Rows as the CSV text a sheet becomes (numbers as Excel shows them)."""
    import csv as _csv
    out = io.StringIO()
    writer = _csv.writer(out, lineterminator="\n")
    for row in rows:
        writer.writerow(["" if v is None else (format(v, "f") if isinstance(v, Decimal) else
                                               (v.cached if isinstance(v, F) and v.cached is not None else
                                                ("" if isinstance(v, F) else v))) for v in row])
    return out.getvalue().encode("utf-8")


def interpret_rows(rows: list[list[object]], *, xlsx: bool = False, sheets: dict | None = None, **kwargs):
    from gambit.fin_intel.pipeline import interpret
    from gambit.spreadsheet.xlsx import sheet_to_csv
    if xlsx or sheets:
        book = workbook(sheets or {"P&L": rows})
        return interpret(sheet_to_csv(book, 0), workbook=book, sheet_index=0, **kwargs)
    return interpret(csv_of(rows), **kwargs)


Q3 = ("Jan 2025", "Feb 2025", "Mar 2025")
JAN, FEB, MAR = "2025-01-01/2025-01-31", "2025-02-01/2025-02-28", "2025-03-01/2025-03-31"


def small_pnl(*, cogs_total=("400", "440", "480"), revenue_total=("1500", "1650", "1800"),
              cogs_label="Total cost of sales", extra_cost=None) -> list[list[object]]:
    """A three-month statement with a revenue subtotal, a cost section, gross profit, opex and operating income."""
    rows = [["Line", *Q3],
            ["Revenue"],
            ["Product sales", D("1000"), D("1100"), D("1200")],
            ["Service sales", D("500"), D("550"), D("600")],
            ["Total revenue", *[D(v) for v in revenue_total]],
            ["Cost of sales"],
            ["Materials", D("300"), D("330"), D("360")],
            ["Packaging", D("100"), D("110"), D("120")]]
    if extra_cost:
        rows.append(extra_cost)
    rows += [[cogs_label, *[D(v) for v in cogs_total]],
             ["Gross profit", D("1100"), D("1210"), D("1320")],
             ["Operating expenses"],
             ["Rent", D("200"), D("200"), D("200")],
             ["Wages", D("400"), D("400"), D("400")],
             ["Total operating expenses", D("600"), D("600"), D("600")],
             ["Operating income", D("500"), D("610"), D("720")]]
    return rows
