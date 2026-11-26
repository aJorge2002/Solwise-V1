"""CSV in and out for contacts: reads what Excel, Google Sheets and other CRMs write; writes what Excel opens safely."""

from __future__ import annotations

import csv
import io
import re

from gambit.crm.errors import Invalid

MAX_ROWS = 10_000
TARGETS = ("first_name", "last_name", "full_name", "company", "email", "phone", "tags", "consent_email", "consent_sms",
           "consent_call", "tags_comma", "dnd")   # 2026-11-26: GoHighLevel exports (comma tags, do not disturb)
GHL_SECOND = {"dnd", "lastactivity", "dateadded"}   # review I2: "Contact Id" plus one of these is GoHighLevel
GHL_SKIP = {"contactid", "created", "datecreated", "dateadded", "lastactivity", "updated", "dateupdated",
            "lastupdated", "assignedto", "source"}
_HEADERS = {
    "first_name": ("firstname", "first", "givenname", "forename"),
    "last_name": ("lastname", "last", "surname", "familyname"),
    "full_name": ("name", "fullname", "contactname", "customername", "customer"),
    "company": ("company", "business", "businessname", "organization", "organisation", "companyname"),
    "email": ("email", "emailaddress", "mail"),
    "phone": ("phone", "phonenumber", "mobile", "mobilephone", "cell", "cellphone", "telephone", "tel"),
    "tags": ("tags", "tag", "labels"),
    "consent_email": ("emailconsent", "emailoptin", "emailoptedin", "marketingemails"),
    "consent_sms": ("smsconsent", "textconsent", "smsoptin", "textoptin", "smsoptedin"),
    "consent_call": ("callconsent", "calloptin"),
}
_LOOKUP = {alias: target for target, aliases in _HEADERS.items() for alias in aliases}
_YES = {"yes", "y", "true", "1", "opted in", "optedin", "opted_in", "subscribed"}
_NO = {"no", "n", "false", "0", "opted out", "optedout", "opted_out", "unsubscribed", "stop"}


def _decode(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_csv(data: bytes) -> tuple[list[str], list[list[str]]]:
    """Headers and data rows (blank rows dropped). Refuses more than 10,000 data rows."""
    text = _decode(data)
    if not text.strip():
        raise Invalid("That file is empty.")
    first_line = text.splitlines()[0]
    delimiter = max((",", ";", "\t"), key=first_line.count) if any(d in first_line for d in ",;\t") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        headers = [h.strip() for h in next(reader)]
        rows: list[list[str]] = []
        filled = 0
        for row in reader:
            if not any(cell.strip() for cell in row):
                rows.append([])   # kept as a placeholder so row numbers match the file
                continue
            rows.append([cell.strip() for cell in row])
            filled += 1
            if filled > MAX_ROWS:
                raise Invalid(f"That file has more than {MAX_ROWS:,} rows. Split it and import each part.")
    except csv.Error:
        raise Invalid("That file could not be read as CSV.") from None
    while rows and not rows[-1]:
        rows.pop()
    return headers, rows


def _key(header: str) -> str:
    return re.sub(r"[\s_\-.]+", "", header.strip().lower())


def guess_mapping(headers: list[str]) -> dict[int, str]:
    """Column index to target: a contact detail, ``tags``, a consent column, or ``field:<header>`` for anything else."""
    mapping: dict[int, str] = {}
    used: set[str] = set()
    keys = {_key(h) for h in headers}
    ghl = "contactid" in keys and bool(keys & GHL_SECOND)   # a GoHighLevel contacts export
    for i, header in enumerate(headers):
        if ghl:
            key = _key(header)
            if key in GHL_SKIP:
                continue   # GoHighLevel's own bookkeeping columns are not the business's data
            if key in ("dnd", "donotdisturb"):
                mapping[i] = "dnd"
                continue
            if key in ("tags", "tag") and "tags_comma" not in used:
                mapping[i] = "tags_comma"
                used.add("tags_comma")
                continue
        target = _LOOKUP.get(_key(header))
        if target and target not in used:
            mapping[i] = target
            used.add(target)
        elif re.sub(r"[^a-z0-9]+", "", header.strip().lower()):   # a header with no letters or digits is skipped
            mapping[i] = f"field:{header.strip()}"
    return mapping


def consent_value(text: str) -> str | None:
    value = (text or "").strip().lower()
    return "opted_in" if value in _YES else "opted_out" if value in _NO else None


def safe_cell(value: object) -> str:
    """A cell Excel will show as text: a leading = + - @ (or tab / carriage return) gets a ' in front."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def write_csv(rows: list[dict[str, object]], columns: list[str]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow([safe_cell(c) for c in columns])
    for row in rows:
        writer.writerow([safe_cell(row.get(c, "")) for c in columns])
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")
