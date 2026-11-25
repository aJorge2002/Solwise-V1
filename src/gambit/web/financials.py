"""Private financial analysis: upload a profit-and-loss CSV, get verified calculations, an optional
evidence-checked AI explanation, and a saved report.

Everything here sits behind an account. ``register_financial_routes`` receives its collaborators
(the signed-in user, CSRF and origin checks, the books service, the AI ledger) so this module imports
no application code and the financial engine imports no web code.

What the routes guarantee:

* Signed in, same origin and a valid CSRF token for every POST; ``Cache-Control: no-store`` on every
  response (the endpoints are in ``PRIVATE_ENDPOINTS``); another account's report is a plain 404.
* The upload is held in memory only, for its owner, for at most 15 minutes while they check it
  (``held_uploads``); it is never written to disk, and it is deleted when the analysis is saved, on cancel,
  on a newer upload or when its time is up. Its name and contents are never logged. Size is capped by the request limit and by the engine, and the
  type is decided from the bytes (and the extension), not the extension alone.
* A financial analysis can belong to one saved business: ``/financials?business_id=...`` and an upload that
  carries ``business_id`` use the signed-in owner's workspace linked to that business (books.db
  ``business_ref``). The client's id is untrusted: it must name a real, saved (not sample) business or the
  answer is a 404, and it can only ever select the CALLER's own workspace. Choosing a business proves nothing
  about owning it. Without ``business_id`` everything works exactly as before.
* The deterministic analysis is always delivered. The AI explanation is optional, needs an explicit
  tick-box every time, never receives the file, and cannot run past the spending limits.
"""

from __future__ import annotations

import hashlib
import io
import secrets
import logging
import re
from urllib.parse import urlsplit
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import NotFound

from flask import Response, abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.assumptions import Assumption, reading_notes, units_assumption
from gambit.books.csv_reader import Limits as EngineLimits
from gambit.books_import import ImportLimits, ImportOptions, ImportResult, ImportStatus, import_statement, options_with_answers
from gambit.books_import.contracts import IGNORE, OVERRIDE_VALUES
from gambit.books_import.grid import GridError, read_grid
from gambit.books_store.repository import BooksStoreError, DeletionScope
from gambit.insights import chat, interpret
from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.insights.overview_findings import latest_first, owner_period_words, plain_text
from gambit.insights.patterns import notable_patterns, report_currency
from gambit.insights.sales_overview import build_overview
from gambit.insights.viewmodel import build_dashboard
from gambit.sales_import.reader import file_currencies
from gambit.sales_import.values import us_decimals
from gambit.web.owner_refs import saved_owner_refs
from gambit.research import groq
from gambit.spreadsheet import xlsx
from gambit.web import auto_save, sales_flow, sheet_pick, upload_summary
from gambit.web.source_routes import register_source_routes, strip_view, finish_replacement
from gambit.web.check_view import CURRENCY_CHOICES, blockers, build_check_view, declared_units
from gambit.web.cleaned_data import csv_bytes, sales_data, statement_data, xlsx_bytes
from gambit.web.held_uploads import HeldUpload, HeldUploads, HeldUploadsFull
from gambit.web.upload_limits import UploadRateLimit, limit_message
from gambit.web.chat_limits import ChatRateLimit, limit_message as chat_limit_message
from gambit.insights import upload_help
from gambit.pdf_import.extract import PdfRefused
from gambit.review.ai_review import CREDITS as _REVIEW_CREDITS
from gambit.classify import TablePart, classify_table, table_parts
from gambit.crm_import.detect import DOC_KINDS, crm_kind
from gambit.web import pdf_flow, review_flow
from gambit.insights.upload_help import fact_sheet
from gambit.web.file_kind import TRANSACTION_LIST_MESSAGE, is_balance_sheet, is_transaction_list, looks_like
from gambit.web.billing_routes import analysis_saved

log = logging.getLogger(__name__)

UPLOAD_LIMIT = EngineLimits().max_bytes  # 5 MB, the engine's own budget (profit and loss)
SALES_UPLOAD_LIMIT = 20 * 1024 * 1024  # M6: sales detail exports are larger than a P&L
MAX_BATCH_FILES = 5
MAX_BATCH_BYTES = 40 * 1024 * 1024
REQUEST_LIMIT = MAX_BATCH_BYTES + 1024 * 1024  # a batch of up to five files plus room for the form around them
MAX_REPORTS_PER_USER = 50
# Gambit analyses US dollars only, so the currency is fixed. The UNITS are not: a statement in thousands read as
# exact dollars would understate every figure 1,000 times, silently. So the owner must say how amounts are
# written (no default; see the upload form), and only these three exact values are accepted.
IMPORT_CURRENCY = "USD"  # when a file states no currency (the owner can change it on the check page)


def stated_currency(data: bytes) -> str:
    """The currency a file states (a £ or € sign, "GBP", "(in EUR)"...), else USD. Read, never guessed."""
    return declared_currency(data) or IMPORT_CURRENCY


def declared_currency(data: bytes) -> str | None:
    """The currency a file states, or None when it says nothing (so a caller can record the USD default as an assumption)."""
    result = import_statement(data, ImportOptions())
    declared = result.currency.value if result.currency is not None else None
    if declared in CURRENCY_CHOICES:
        return declared
    column = file_currencies(data)  # a sales export's own Currency column, when every row agrees
    if len(column) == 1 and next(iter(column)) in CURRENCY_CHOICES:
        return next(iter(column))
    text = data[:200000].decode("utf-8", errors="replace")
    signs = {code for sign, code in (("£", "GBP"), ("€", "EUR")) if sign in text}
    return signs.pop() if len(signs) == 1 else None
UNIT_CHOICES = {"1": 1, "1000": 1_000, "1000000": 1_000_000}
UNIT_WORDS = {1: "exact amounts", 1_000: "thousands", 1_000_000: "millions"}
# Answers to the importer's questions (M3.2B, held since M5.2). The file is held in memory for its owner
# (``held_uploads``) while they check it, so it is attached once. Every answer (``ans:<question id>``, or
# ``txt:<question id>`` for a typed one) is checked against the questions on the check page NOW, so an unknown,
# forged or invalid answer is refused and nothing changes.
# The bounds follow the importer's own limits, so every question it can legitimately ask can be answered, and nothing
# beyond that is accepted. A question id is "<kind>:<label as written>", and the importer allows cells of
# ``max_field_chars``. It asks at most ``max_clarifications`` questions per round and more can appear in later rounds, so
# the owner's carried answers may reach a few rounds' worth. Answer VALUES are short option values or dates.
_IMPORT_LIMITS = ImportLimits()
MAX_QUESTION_ID_CHARS = _IMPORT_LIMITS.max_field_chars + 64  # the longest label plus a generous kind prefix
MAX_ANSWERS = _IMPORT_LIMITS.max_clarifications * 3  # three full rounds of questions
MAX_ANSWER_CHARS = 64
MAX_ANSWER_ROUNDS = 6  # each round applies every answer whose question has appeared; questions rarely nest deeper than this
UNANSWERABLE_FIELDS = frozenset({"unit_scale", "currency"})  # chosen by the owner / fixed by Gambit: never an answer
MAX_CATEGORY_CHANGES = _IMPORT_LIMITS.max_rows
_UPLOAD_ID = re.compile(r"[A-Za-z0-9_-]{16,32}")
MSG_FULL = "Too many files are being checked right now. Try again in a few minutes. Nothing was saved."
DEFAULT_WORKSPACE = "My business"
_REPORT_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


def _sales_choice_key(report_id: str) -> str:
    """Session key for the owner's last "Use my sales upload" choice on one report's chat."""
    return f"chat_use_sales:{report_id}"

EXCEL_MESSAGE = (
    "Older Excel files (.xls) are not supported. In Excel choose File > Save As > Excel Workbook (.xlsx) or CSV UTF-8, "
    "then upload that."
)
ODS_MESSAGE = "OpenDocument spreadsheets (.ods) are not supported. Save the sheet as .xlsx or CSV UTF-8 and upload that."


def read_spreadsheet(filename: str, raw: bytes) -> tuple[bytes, bytes | None, tuple[tuple[str, bool], ...], int, str | None, tuple[int, ...]]:
    """M11: (data as CSV bytes, the workbook or None, its sheets, the sheet read, a refusal or None, other sheets). A CSV
    passes through unchanged; an .xlsx (decided from the bytes) becomes its best data sheet as CSV (a sheet is scored by
    what can be read from it, not by its position); other data sheets of another kind are listed."""
    name = (filename or "").lower()
    if name.endswith(".ods"):
        return raw, None, (), 0, ODS_MESSAGE, ()
    if name.endswith(".xls") or raw.startswith(b"\xd0\xcf\x11\xe0"):
        return raw, None, (), 0, EXCEL_MESSAGE, ()
    if not (name.endswith((".xlsx", ".xlsm")) or raw.startswith(b"PK\x03\x04")):
        return raw, None, (), 0, None, ()
    try:
        sheets = tuple(xlsx.sheet_names(raw))
        visible = [i for i, (_n, hidden) in enumerate(sheets) if not hidden] or [0]
        csvs = {i: xlsx.sheet_to_csv(raw, i) for i in visible}
        today = date.today()
        best, extra = sheet_pick.pick_sheets([(i, sheet_pick.score_sheet(csvs[i], today)) for i in visible])
        return csvs[best], raw, sheets, best, None, extra
    except xlsx.XlsxError as error:
        return raw, None, (), 0, error.message, ()

_TEMPLATE_PERIODS = (
    ("2023-01-01", "2023-12-31", ("120000.00", "0.00", "46000.00", "21000.00", "14500.00", "6000.00", "0.00", "0.00", "7500.00")),
    ("2024-01-01", "2024-12-31", ("135000.00", "0.00", "50000.00", "23000.00", "16000.00", "8500.00", "0.00", "0.00", "9500.00")),
)
_TEMPLATE_LINES = (
    ("Sales", "Revenue", "Sales"), ("Refunds", "Revenue adjustments", "Refunds"),
    ("Materials", "Cost of goods sold", "Materials"), ("Payroll", "Operating expenses", "Payroll"),
    ("Rent", "Operating expenses", "Rent"), ("Marketing", "Operating expenses", "Marketing"),
    ("Other income", "Other income", "Other income"), ("Other expenses", "Other expenses", "Other expenses"),
    ("Income tax", "Tax", "Income tax"),
)


def _template() -> str:
    rows = ["period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis"]
    for start, end, amounts in _TEMPLATE_PERIODS:
        for (account, category, sub), amount in zip(_TEMPLATE_LINES, amounts):
            rows.append(f"{start},{end},{account},{category},{sub},{amount},USD,1,detail,accrual")
    return "\n".join(rows) + "\n"


# A worked example in the exact layout the engine reads. Zeros are written out on purpose: a blank is
# "not provided", never zero, so a statement that wants net revenue and net profit must state them.
TEMPLATE_CSV = _template()


def formula_findings(workbook: bytes, index: int) -> tuple[tuple[Assumption, ...], str | None]:
    """2026-10-19: what the chosen sheet's formulas say about its saved values. Formula cells with no saved result are read as unknown
    and said (a note on the report); a SUM or plus/minus formula whose saved result is not what its saved cells give means the
    workbook was saved without recalculating: the file is not saved on its own, and the check page says why (never repaired)."""
    try:
        audit = xlsx.formula_audit(workbook, index)
    except xlsx.XlsxError:
        return (), None
    notes: list[Assumption] = []
    if audit.uncached:
        n = len(audit.uncached)
        cells = ", ".join(audit.uncached[:xlsx.MAX_LISTED]) + (" ..." if n > xlsx.MAX_LISTED else "")
        notes.append(Assumption("note:formulas", "Formulas", "read",
                                f"{n} formula cell{'s' if n != 1 else ''} ({cells}) had no saved result in the workbook, so "
                                f"{'they are' if n != 1 else 'it is'} read as unknown, not zero. Open the file in Excel and save it again "
                                "to store the results.", ()))
    if audit.external_links:
        notes.append(Assumption("note:links", "Links to other files", "read",
                                "This workbook links to other files. Solwise reads the values saved in this file and never opens the "
                                "linked files.", ()))
    stale = None
    if audit.stale:
        cell, formula, saved, computed = audit.stale[0]
        n = len(audit.stale)
        stale = (f"{n} formula result{'s' if n != 1 else ''} saved in this workbook {'do' if n != 1 else 'does'} not match the cells "
                 f"{'they add' if n != 1 else 'it adds'} up: for example cell {cell} (={formula}) is saved as {saved}, but its cells give "
                 f"{computed}. The workbook was probably saved without recalculating. Solwise has not changed any figure. Check them, or "
                 "recalculate and save the file in Excel, then upload it again.")
    return tuple(notes), stale


def check_upload(filename: str, data: bytes, limit: int = UPLOAD_LIMIT) -> str | None:
    """Why this upload cannot be accepted, in words for the owner, or None. Looks at the bytes as well as
    the name: a spreadsheet renamed to .csv is still refused, and nothing here echoes the file."""
    if not data:
        return "The file is empty."
    if len(data) > limit:
        return (f"That file is larger than {limit // (1024 * 1024)} MB. Remove unused rows or split it into separate "
                "files.")
    head = data[:8]
    if data.startswith(b"PK\x03\x04") or data.startswith(b"\xd0\xcf\x11\xe0"):
        return EXCEL_MESSAGE
    if data.startswith(b"%PDF"):
        return "PDF files are not supported. Export your statement or sales report as CSV or Excel (.xlsx) instead."
    if head.startswith(b"\x1f\x8b") or b"\x00" in data[:8192]:
        return "That file does not look like a text CSV. Save it as CSV UTF-8 and try again."
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xls", ".xlsm", ".ods")):
        return EXCEL_MESSAGE
    # .tsv is a CSV with tabs (the reader finds the delimiter). .txt, no extension and double extensions stay refused
    # on purpose (upload hardening, tests/test_financial_upload_security_web.py).
    if not name.endswith((".csv", ".tsv")):
        return "Solwise reads .csv, .tsv and Excel (.xlsx) files. Export your statement or sales report as CSV UTF-8 or Excel and try again."
    return None


# The importer runs before the engine, so no raw upload reaches analyze_and_save. It decides nothing about
# units on its own: the owner's explicit choice is passed in, and anything ambiguous becomes a clarification
# rather than a guess.
def _unit_conflict_problem(declared: int, chosen: int) -> dict[str, Any]:
    return {
        "title": "The units you chose do not match the file",
        "saved": False,
        "message": f"The file says its amounts are in {UNIT_WORDS[declared]}, but you chose {UNIT_WORDS[chosen]}. "
                   "Solwise will not pick one for you. Choose the units the file actually uses, or correct the "
                   "file, and upload again.",
    }


class _AnswerError(Exception):
    """The submitted answers cannot be used. ``result`` and ``applied`` (when set) are the importer's current
    questions and the answers already accepted, so the page can ask again without losing them."""

    def __init__(self, message: str, result: ImportResult | None = None, applied: dict[str, tuple[str, str]] | None = None,
                 ask_again: bool = False):
        super().__init__(message)
        # ask_again: the form itself was unreadable (not a wrong-file or stale-answer problem), so the file's questions
        # can simply be put again.
        self.message, self.result, self.applied, self.ask_again = message, result, applied or {}, ask_again


def _read_answers(form: Any) -> dict[str, str]:
    """The owner's answers from the form: question id -> value. Strict and bounded; never interpreted here."""
    answers: dict[str, str] = {}
    for key in form.keys():
        if not key.startswith(("ans:", "txt:")):
            continue
        question_id = key[4:]
        if not question_id or len(question_id) > MAX_QUESTION_ID_CHARS:
            raise _AnswerError("An answer did not belong to any question, so it is not valid.", ask_again=True)
        raw = form.getlist(key)
        values = [v.strip() if key.startswith("txt:") else v for v in raw]  # a typed answer may have stray spaces
        values = [v for v in values if v != ""]  # a blank text box or an unticked option is simply not an answer
        if len(set(values)) > 1:
            raise _AnswerError("One question was answered in two different ways, so it is not valid. Choose one answer.", ask_again=True)
        if not values:
            continue
        if len(values[0]) > MAX_ANSWER_CHARS:
            raise _AnswerError("An answer was too long, so it is not valid.", ask_again=True)
        if answers.get(question_id, values[0]) != values[0]:
            raise _AnswerError("One question was answered in two different ways, so it is not valid. Choose one answer.", ask_again=True)
        answers[question_id] = values[0]
        if len(answers) > MAX_ANSWERS:
            raise _AnswerError("Too many answers were submitted, so they are not valid.", ask_again=True)
    return answers


def _askable(result: ImportResult) -> dict[str, Any]:
    return {q.id: q for q in result.clarifications if q.answer_field not in UNANSWERABLE_FIELDS}


_CONVERTED_ROW = re.compile(r"csv:row (\d+)")


def _owner_ref(ref: Any, result: ImportResult) -> str | None:
    """The engine reads the importer's converted CSV, so its references name rows of THAT file ("csv:row 3"). Turn one
    into the cell of the owner's own file it came from (row N of the converted file is record N - 2, after the header),
    or drop it: a reference to a file the owner never saw would point them at the wrong row."""
    if not isinstance(ref, str) or not ref:
        return None
    found = _CONVERTED_ROW.fullmatch(ref.strip())
    if found is None:
        return None if ref.startswith("csv:") else ref
    index = int(found.group(1)) - 2
    if 0 <= index < len(result.records) and result.records[index].source is not None:
        return result.records[index].source.ref
    return None


_ROW_MESSAGE = re.compile(r"^Row (\d+): (.*)$")


def group_repeated_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """'Row 2: X', 'Row 3: X' ... become one 'Rows 2, 3 and 17 more: X' so one cause is one line, not nineteen."""
    order: list[tuple[str, str]] = []
    grouped: dict[tuple[str, str], list[tuple[int, dict[str, Any]]]] = {}
    out: list[dict[str, Any]] = []
    for row in rows:
        match = _ROW_MESSAGE.match(row["explanation"])
        if not match:
            out.append(row)
            continue
        key = (row["error_code"], match.group(2))
        if key not in grouped:
            order.append(key)
            grouped[key] = []
            out.append({"_group": key})
        grouped[key].append((int(match.group(1)), row))
    result = []
    for item in out:
        if "_group" not in item:
            result.append(item)
            continue
        members = grouped[item["_group"]]
        numbers = [n for n, _ in members]
        if len(members) == 1:
            result.append(members[0][1])
            continue
        shown = ", ".join(str(n) for n in numbers[:3]) + (f" and {len(numbers) - 3} more" if len(numbers) > 3 else "")
        result.append({**members[0][1], "explanation": f"Rows {shown}: {item['_group'][1]}"})
    return result


def _import_problem(result: ImportResult) -> dict[str, Any]:
    """Turn a non-READY import into the template's ``problem`` shape (same keys the engine's blocked path
    uses: ``error_code``, ``explanation`` and optional ``source_ref``). Nothing here quotes the file."""
    if result.status is ImportStatus.NEEDS_CLARIFICATION:  # only reached when none of the questions can be put to the owner
        rows = [
            {"error_code": "NEEDS_CLARIFICATION", "explanation": c.question,
             "source_ref": c.locations[0] if c.locations else None}
            for c in result.blocking_clarifications
        ][:20]
        return {
            "title": "This file needs information Solwise cannot ask for here",
            "saved": False,
            "issues": rows,
            "message": "Solwise will not guess what these mean. Adjust the file to remove the ambiguity and upload again.",
        }
    # REJECTED
    rows = [
        {"error_code": i.code, "explanation": i.message, "source_ref": i.to_dict()["ref"]}
        for i in result.issues if i.blocking
    ]
    rows = group_repeated_rows(rows)[:20]
    codes = {i.code for i in result.issues if i.blocking}
    layout = "UNRECOGNIZED_LAYOUT" in codes
    # 2026-10-18: a status, not a request to reformat. It says what was checked, why nothing could be verified, and
    # that nothing was guessed; the format rules and codes stay folded under Technical details.
    return {
        "title": "This file could not be analyzed",
        "saved": False,
        "issues": rows,
        "status": "BLOCKED",
        "reason": "Unfamiliar layout" if layout else "Unreadable file",
        "checked": [i.message for i in result.issues if i.code == "LAYOUT_FINDING"][:6],
        "not_done": ["No figure was calculated or verified, so no partial report could be made.",
                     "Nothing was guessed or filled in."],
        "message": ("Solwise read the file but could not establish which period each column covers, so no figure "
                    "could be verified." if layout else
                    "Solwise could not read this file as a table of figures."),
    }


def register_financial_routes(
    app: Any, *, auth_on: Callable[[], bool], disabled_page: Callable[[], Any], ensure_csrf: Callable[[], str],
    check_csrf: Callable[[], None], require_same_origin: Callable[[], None], books: Callable[[], Any],
    ledger: Callable[[], AiLedger], client_factory: Callable[[], Any], environ: Callable[[], Any],
    pricing: Pricing, limits: Limits, show_error: Callable[[str, str, int], Any],
    find_business: Callable[[str], Any], held: Callable[[], HeldUploads], sales: Any = None,
    upload_limit: Callable[[], UploadRateLimit] | None = None,
    dashboard_page: Callable[[dict[str, Any] | None, int], Response], home_for: Callable[..., dict[str, Any]] | None = None,
    chat_store: Callable[[], Any] | None = None, chat_limit: Callable[[], ChatRateLimit] | None = None,
    sales_store: Callable[[], Any] | None = None, balance: Any = None, pdf: Any = None, docs: Any = None,
    sources_store: Callable[[], Any] | None = None,
    extra_owner_deletes: Callable[[], list[Callable[[str], Any]]] | None = None,
) -> None:
    """Add the /financials routes. Each is listed in PRIVATE_ENDPOINTS, so a signed-out request is
    redirected to sign-in before any handler (and any upload parsing) runs."""
    if upload_limit is None:  # one limiter for the app's lifetime, never a fresh one per request
        shared_limit = UploadRateLimit()
        upload_limit = lambda: shared_limit  # noqa: E731
    if chat_limit is None:
        shared_chat_limit = ChatRateLimit()
        chat_limit = lambda: shared_chat_limit  # noqa: E731

    def notice_for(report_id: str | None) -> dict[str, str] | None:
        stored = session.get(auto_save.NOTICE_KEY)
        if stored and stored.get("report_id") == report_id:
            session.pop(auto_save.NOTICE_KEY, None)
            return stored
        return None

    def set_notice(report_id: str | None, kind: str, message: str) -> None:
        session[auto_save.NOTICE_KEY] = {"report_id": report_id, "kind": kind, "message": message}

    def from_files_list() -> bool:
        """2026-10-19: a delete pressed in Files & reports goes back there, saying what happened."""
        return request.form.get("return_to") == "files"

    def requested_business(raw: str | None) -> Any | None:
        """The saved business a client asked for, or None when it asked for none. The id is untrusted: one that
        is malformed, unknown or a sample business is a plain 404, and nothing is created or guessed."""
        if not raw:
            return None
        business = find_business(raw)
        if business is None:
            abort(404)
        return business

    def business_for_report(report_id: str) -> Any | None:
        """The business this account's report belongs to (through its workspace's link), or None for a standalone one."""
        service, owner = books(), g.user.id
        summary = next((r for r in service.list_reports(owner) if r.report_id == report_id), None)
        if summary is None:
            return None
        workspace = next((w for w in service.list_workspaces(owner) if w.workspace_id == summary.workspace_id), None)
        return None if workspace is None or workspace.business_ref is None else find_business(workspace.business_ref)

    def label_linked(service: Any, reports: list[Any]) -> dict[str, dict[str, Any]]:
        """For the all-analyses list: which reports belong to a business, by report id."""
        linked = {w.workspace_id: w.business_ref for w in service.list_workspaces(g.user.id) if w.business_ref}
        names: dict[str, Any] = {}
        tags: dict[str, dict[str, Any]] = {}
        for report in reports:
            ref = linked.get(report.workspace_id)
            if ref:
                found = names.setdefault(ref, find_business(ref))
                tags[report.report_id] = {"id": ref, "name": found.name if found else "a saved business", "found": found is not None}
        return tags

    def render_home(problem: dict[str, Any] | None = None, status: int = 200, business: Any = None) -> Response:
        ensure_csrf()
        user = g.user
        usage = ledger().usage_for(user.id)
        service = books()
        if business is not None:  # only this owner's workspace for this business; reading never creates one
            workspace = service.find_workspace_for_business(user.id, business.business_id)
            reports = service.list_reports(user.id, workspace.workspace_id) if workspace is not None else []
            tags: dict[str, dict[str, Any]] = {}
        else:
            reports = service.list_reports(user.id)
            tags = label_linked(service, reports)
        home = home_for(user.id, 50) if (home_for is not None and business is None) else None
        html = render_template(
            "financials.html", page="financials", home=home, reports=reports, problem=problem, business=business, report_business=tags,
            notice=notice_for(None), credits_used=usage.credits_used, credits_limit=limits.user_credits,
            max_mb=UPLOAD_LIMIT // (1024 * 1024), max_rows=EngineLimits().max_rows, ai_available=bool(groq.api_key_from(environ())),
        )
        return make_response(html, status)

    def load_report(report_id: str) -> dict[str, object]:
        if not _REPORT_ID.fullmatch(report_id):
            abort(404)
        try:
            report = books().get_report(g.user.id, report_id)
        except BooksStoreError:
            log.error("A stored financial report failed its integrity check (report_id=%s)", report_id[:80])
            abort(500)
        if report is None:
            abort(404)  # missing and not-yours are the same answer
        return report

    def linked_sales(report_id: str) -> Any | None:
        """D9: this owner's newest sales upload with the same business link as the report's workspace (an unlinked
        report matches unlinked uploads, the sales store's own ``IS`` rule), or None. Reads ids and dates only."""
        if sales_store is None:
            return None
        service, owner = books(), g.user.id
        summary = next((r for r in service.list_reports(owner) if r.report_id == report_id), None)
        workspace = None if summary is None else next(
            (w for w in service.list_workspaces(owner) if w.workspace_id == summary.workspace_id), None)
        if workspace is None:
            return None
        return next((u for u in sales_store().list_uploads(owner) if u.business_ref == workspace.business_ref), None)

    def sales_note(report: dict[str, object], upload: Any) -> dict[str, Any] | None:
        if upload is None:
            return None
        span = f"{chat.day_words(upload.date_from)} to {chat.day_words(upload.date_to)}"
        if sales_flow.upload_currency(upload) != report_currency(report):
            return {"usable": False, "note": f"Your sales upload of {span} is in a different currency, so it is not used."}
        return {"usable": True, "note": f"Also using your sales upload of {span}: its totals, counts and shares only, "
                                        "never item or customer names."}

    def chat_view(report_id: str, report: dict[str, object], patterns: list[Any], state: dict[str, Any]) -> dict[str, Any]:
        available = chat.chat_available(report)
        conversation = chat.exchanges(chat_store().history(g.user.id, report_id)) if available and chat_store else []
        if state.get("unsaved"):
            conversation = conversation + [state["unsaved"]]
        draft = state.get("draft")
        if draft is None:
            draft = session.pop("chat_draft", "")
        return {
            "available": available, "reason": chat.NO_FIGURES, "exchanges": conversation,
            "starters": chat.starter_questions(report, patterns) if available else [],
            "consent_needed": not conversation, "draft": str(draft)[:chat.MAX_QUESTION_CHARS], "error": state.get("error"),
            "sales": sales_note(report, linked_sales(report_id)) if available else None,
            "max_chars": chat.MAX_QUESTION_CHARS, "use_sales": session.get(_sales_choice_key(report_id), True),
        }

    def render_report(report_id: str, report: dict[str, object], status: int = 200, notice: dict[str, str] | None = None,
                      chat_state: dict[str, Any] | None = None) -> Response:
        ensure_csrf()
        user = g.user
        patterns = notable_patterns(report)
        saved = interpret.saved_interpretation(ledger(), user.id, report_id, report, patterns)
        usage = ledger().usage_for(user.id)
        refs = saved_owner_refs(report, books().line_sources(user.id, report_id))  # V1 2A: the owner's own cells
        d = build_dashboard(report, latest_first(report, patterns), saved, refs)   # 2026-11-17: the Overview's order
        words = owner_period_words(report)   # "March 2025", never "2025-03-01 to 2025-03-31"
        for f in d["findings"]:
            f["text"], f["next_action"], f["uncertainty"] = (plain_text(str(f[k]), words) for k in ("text", "next_action", "uncertainty"))
            f["impact"] = {**f["impact"], "text": plain_text(str(f["impact"]["text"]), words)}
            f["calculations"] = [{**c, "period": words.get(c["period"], c["period"])} for c in f["calculations"]]
        chart = d.get("period_chart")
        if chart:   # axis "Jan", "Feb" (with the year when the chart spans more than one), table rows "January 2025"
            named = [words.get(grp["label"], grp["label"]).split() for grp in chart["groups"]]
            years = {w[-1] for w in named if len(w) == 2}
            for grp, w in zip(chart["groups"], named):
                if len(w) == 2 and w[-1].isdigit():
                    grp["short"] = w[0][:3] + (f" {w[1][2:]}" if len(years) > 1 else "")
                elif len(w) == 1 and w[0].isdigit():   # a year
                    grp["short"] = w[0]
                for b in grp["bars"]:
                    b["period"] = " ".join(w)
            for row in chart["table"]["rows"]:
                row[0] = words.get(row[0], row[0])
        html = render_template(
            "financial_report.html", page="financials", report_id=report_id, d=d,
            business=business_for_report(report_id),
            notice=notice or notice_for(report_id), credits_used=usage.credits_used, credits_limit=limits.user_credits,
            ai_available=bool(groq.api_key_from(environ())), chat=chat_view(report_id, report, patterns, chat_state or {}),
        )
        return make_response(html, status)

    def explain(report_id: str, report: dict[str, object]) -> interpret.InterpretOutcome:
        outcome = interpret.interpret_report(
            ledger=ledger(), owner_id=g.user.id, report_id=report_id, report=report, patterns=notable_patterns(report),
            client_factory=client_factory(), api_key=groq.api_key_from(environ()), pricing=pricing, limits=limits,
        )
        if outcome.status not in ("ok", "cached"):
            set_notice(report_id, "ai", outcome.message)
        return outcome

    @app.get("/financials", endpoint="financials")
    def financials_home() -> Any:
        if not auth_on():
            return disabled_page()
        return render_home(business=requested_business(request.args.get("business_id")))

    @app.post("/workspace/just-added/dismiss", endpoint="upload_summary_dismiss")
    def upload_summary_dismiss() -> Any:
        """Hide the Overview's "Just added" list. Nothing is deleted: every file stays in Reports."""
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        upload_summary.dismiss(session)
        return redirect(url_for("workspace"))

    @app.get("/financials/template.csv", endpoint="financials_template")
    def financials_template() -> Any:
        if not auth_on():
            return disabled_page()
        response = Response(TEMPLATE_CSV, mimetype="text/csv")
        response.headers["Content-Disposition"] = 'attachment; filename="gambit-profit-and-loss-template.csv"'
        return response

    def render_back(return_to: str, problem: dict[str, Any], status: int, business: Any) -> Response:
        """An upload problem, shown on the page the upload came from. Nothing was held. A refused file (400 or 422)
        always says what to do next."""
        if status in (400, 422):
            problem = {**problem, "help": True}
        if return_to == "financials":
            return render_home(problem, status, business)
        return dashboard_page(problem, status)

    @app.post("/financials/upload", endpoint="financials_upload")
    def financials_upload() -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        user = g.user
        return_to = request.form.get("return_to")
        # 2026-10-20: "overview" is the redesigned Add reports panel: saved files come back to the Overview with a "Just added"
        # list (upload_summary) instead of opening each report; "dashboard" and "financials" keep their earlier behaviour.
        return_to = return_to if return_to in ("dashboard", "financials", "overview") else "dashboard"
        business = requested_business(request.form.get("business_id"))  # untrusted: validated again here, before anything is read
        limits = upload_limit()
        limited = limits.check(user.id)  # before the file is read; refused files count too (D5)
        if limited is not None:
            kind, wait = limited
            response = render_back(return_to, {"title": "Upload limit reached",
                                               "message": limit_message(kind, wait, limits)}, 429, business)
            response.headers["Retry-After"] = str(wait)
            return response
        limits.record(user.id)
        billing = getattr(app.extensions.get("gambit"), "billing", None)
        if billing is not None:   # 2026-11-10 funnel: the first time this account sends a file (saved or not)
            try:
                billing.store.record("first_upload", user.id)
            except Exception as error:  # noqa: BLE001 - a lost funnel row must never block an upload
                log.warning("Funnel step not recorded (%s)", type(error).__name__)
        def intake(upload: Any, batch_id: str | None, selected_sheet: Any = None) -> tuple[HeldUpload | None, dict[str, Any] | None, int]:
            """``_intake``, plus one privacy-safe diagnostic line for a refused file (2026-10-19): the stage that refused it
            (extraction, classification, normalization, capacity) and a short code. Never the file name or any of its content."""
            record, problem, status = _intake(upload, batch_id, selected_sheet)
            if problem is not None:
                category = problem.get("category") or (
                    "capacity" if status in (429, 503) or "limit" in str(problem.get("title", "")).casefold() else
                    "classification" if problem.get("kind") else
                    "normalization" if status == 422 else "extraction")
                log.info("upload refused: category=%s code=%s status=%s", category, problem.get("code", "-"), status)
            return record, problem, status

        def _intake(upload: Any, batch_id: str | None, selected_sheet: Any = None) -> tuple[HeldUpload | None, dict[str, Any] | None, int]:
            """One file: held for checking (record, None, 0) or refused in plain words (None, problem, status). ``selected_sheet`` is a
            workbook sheet index, or a ``pdf_flow.PdfPart``: one statement read offline from a PDF (2026-10-19)."""
            raw = upload.stream.read(SALES_UPLOAD_LIMIT + 1)  # in memory only; never written to disk
            if len(raw) > SALES_UPLOAD_LIMIT:
                return None, {"title": "This file was not accepted", "message":
                                   check_upload("file.csv", raw, SALES_UPLOAD_LIMIT)}, 400
            part = selected_sheet if isinstance(selected_sheet, pdf_flow.PdfPart) else None
            sheet_part = selected_sheet[1] if isinstance(selected_sheet, tuple) and isinstance(selected_sheet[1], TablePart) else None
            if sheet_part is not None:
                selected_sheet = selected_sheet[0]   # the sheet (or None for a CSV) the statement is on
            if raw.startswith(b"%PDF") and pdf is not None and part is None:  # nothing readable offline: read its text now, send nothing yet
                unreadable = pdf_flow.unreadable_message(raw)
                if unreadable:   # every page is a scan or a garbled text layer: nothing would be worth sending to an AI either
                    return None, {"title": "This PDF was not accepted", "message": unreadable, "category": "extraction",
                                  "code": "pdf_no_usable_text"}, 400
                try:
                    pdf_text = pdf_flow.prepare(raw)
                except PdfRefused as refused:
                    message = pdf_flow.scanned_message() if refused.code == "scanned" else refused.message
                    return None, {"title": "This PDF was not accepted", "message": message, "category": "extraction",
                                  "code": f"pdf_{refused.code}"}, 400
                label = re.sub(r"\s+", " ", request.form.get("business_label", "")).strip()[:80]
                try:
                    record = held().hold(owner_id=user.id, business_id=business.business_id if business is not None else None,
                                         business_label=label or (business.name if business is not None else ""),
                                         filename=upload.filename, data=pdf_text.numbered().encode("utf-8"), batch_id=batch_id)
                except HeldUploadsFull:
                    return None, {"title": "Please try again shortly", "message": MSG_FULL}, 503
                pdf.hold(user.id, record.upload_id, pdf_text)
                return record, None, 0
            if part is not None:   # the PDF's table, as the readers read any table; the PDF itself is never kept
                data, workbook, sheets, sheet_index, refusal = part.section.data, None, (), 0, None
            else:
                data, workbook, sheets, sheet_index, refusal, extra_sheets = read_spreadsheet(upload.filename, raw)
            if refusal:
                return None, {"title": "This file was not accepted", "message": refusal}, 400
            if selected_sheet is not None and part is None and workbook is not None:
                data = xlsx.sheet_to_csv(workbook, selected_sheet)
                sheet_index = selected_sheet
            if sheet_part is not None:   # one statement of a sheet that holds several; its rows keep their own numbers
                data = sheet_part.data
            csv_name = upload.filename if workbook is None and part is None else "sheet.csv"
            reason = check_upload(csv_name, data, SALES_UPLOAD_LIMIT)
            if reason:
                return None, {"title": "This file was not accepted", "message": reason}, 400
            # 2026-10-19: one content-based decision (gambit.classify) for intake, sheet switching, sheet scoring and PDF sections:
            # documents with their own readers by their headings (never as sales), then sales, then balance sheets by their total
            # lines, then the lenient P&L reader. The file name is supporting evidence only.
            found = classify_table(data, filename=(part.section.title or upload.filename) if part else
                                   sheet_part.title if sheet_part else upload.filename,
                                   sales=sales is not None, docs=docs is not None, balance=balance is not None)
            kind = found.kind or "pl"
            if found.refusal == "transaction_list":   # step 4: never asked category by category, never held
                return None, {"title": "This looks like a list of transactions", "kind": True,
                              "message": TRANSACTION_LIST_MESSAGE}, 422
            if kind == "pl":
                reason = check_upload(csv_name, data)  # a profit and loss keeps its 5 MB limit
                if reason:
                    return None, {"title": "This file was not accepted", "message": reason}, 400
                if len(books().list_reports(user.id)) >= MAX_REPORTS_PER_USER:
                    return None, {"title": "Saved analyses limit reached", "message":
                                  f"You have reached the limit of {MAX_REPORTS_PER_USER} saved analyses. Delete one to add another."}, 400
                # A file the importer cannot read at all is explained now; anything it can read goes to the check page,
                # where the owner chooses the units and answers the questions without attaching the file again.
                first_look = import_statement(data, ImportOptions(currency=stated_currency(data)))
                if (first_look.status is not ImportStatus.READY and sales is not None
                        and sales_flow.looks_like_sales_rows(data)):
                    # 2026-10-17: the P&L reader cannot read it as it stands and it is dated rows with an amount
                    # (headings that name nothing we know): a sales file the AI column suggestion can try to read.
                    kind = "sales"
                elif first_look.status is ImportStatus.REJECTED:
                    problem = _import_problem(first_look)
                    if kind := looks_like(data):  # say what the file is, in plain words; the cell list stays as details
                        what, instead = kind.split(". ", 1)
                        problem = {**problem, "title": f"This looks like {what}", "kind": True,
                                   "message": f"{instead} Solwise reads a profit and loss, or a sales export with one row "
                                              "per sale."}
                    return None, problem, 422
            if kind == "sales":   # 2026-10-17: decimal commas (3,80) read as US amounts when every amount uses them
                data = us_decimals(data) or data
            label = re.sub(r"\s+", " ", request.form.get("business_label", "")).strip()[:80]
            if business is not None and not label:
                label = re.sub(r"\s+", " ", business.name).strip()[:80]
            if batch_id is None:  # the same file uploaded again while it is still held: open it, answers kept, no second copy
                digest = hashlib.sha256(data).hexdigest()
                same = next((r for r in held().pending(user.id) if r.sha256 == digest and r.batch_id is None), None)
                if same is not None:
                    units = UNIT_CHOICES.get(request.form.get("unit_scale", ""))
                    if units is not None and same.kind == "pl":   # a units choice sent with this upload is still applied
                        held().update(user.id, same.upload_id, unit_scale=units, answers=same.answers,
                                      category_changes=same.category_changes)
                    held().update_fields(user.id, same.upload_id, notice="You had already uploaded this file. It is "
                                         "opened again with your answers so far.")
                    return same, None, 0
            try:
                record = held().hold(owner_id=user.id, business_id=business.business_id if business is not None else None,
                                     business_label=label, filename=upload.filename, data=data, batch_id=batch_id)
            except HeldUploadsFull:
                return None, {"title": "Please try again shortly", "message": MSG_FULL}, 503
            held().update_fields(user.id, record.upload_id, kind=kind, workbook=workbook, sheets=sheets,
                                 sheet_index=sheet_index, currency=stated_currency(data))
            if kind == "balance":
                balance.hold_options(user.id, record.upload_id)
            if kind in DOC_KINDS:
                docs.hold_options(user.id, record.upload_id, kind)
                if auto_save.auto_on(environ()):
                    # 2026-10-16: a CRM, cash-flow or stock file that names no currency is read as USD and says so on the report
                    # (changeable there); the check page no longer has to ask before it saves. A stock report also records the
                    # two choices its file makes matter (a line copied exactly, a date that reads two ways).
                    chosen = list(docs.reading_assumptions(kind, data))
                    if declared_currency(data) is None:
                        chosen.append(Assumption("currency", "Amounts are in", IMPORT_CURRENCY, "the file does not say which currency",
                                                 tuple(CURRENCY_CHOICES.items())))
                    if chosen:
                        held().update_fields(user.id, record.upload_id, assumptions=tuple(chosen))
            units = UNIT_CHOICES.get(request.form.get("unit_scale", ""))
            if units is not None and kind == "pl":  # chosen with the upload (the /financials form): kept, still shown on the check page
                held().update(user.id, record.upload_id, unit_scale=units, answers={}, category_changes={})
            elif kind == "pl" and (declared := declared_units(first_look)) in UNIT_CHOICES.values():
                # step 18: the file states its own units ("USD actual dollars", "in thousands"): used, not asked
                held().update(user.id, record.upload_id, unit_scale=declared, answers={}, category_changes={})
            elif kind == "pl" and auto_save.auto_on(environ()):   # 2026-10-15: not stated -> whole units, shown on the report (never asked)
                held().update(user.id, record.upload_id, unit_scale=1, answers={}, category_changes={})
                held().update_fields(user.id, record.upload_id, assumptions=(
                    units_assumption(1, "the file does not say thousands or millions"),))
            if kind == "pl" and (notes := reading_notes(first_look.issues)):
                # 2026-10-18: how the file was read where it did not say so in words, shown on the report
                current = held().get(user.id, record.upload_id)
                held().update_fields(user.id, record.upload_id,
                                     assumptions=tuple(current.assumptions if current is not None else ()) + notes)
            if sheet_part is not None:
                current = held().get(user.id, record.upload_id)
                held().update_fields(user.id, record.upload_id, assumptions=tuple(current.assumptions if current is not None else ())
                                     + (Assumption("note:part", "One statement of several", "read", sheet_part.note(), ()),))
            if part is not None:
                section = part.section
                method = "ocr" if section.table.sources and section.table.sources[0].method == "ocr" else "text"
                current = held().get(user.id, record.upload_id)
                held().update_fields(user.id, record.upload_id,
                                     pdf=pdf_flow.PdfHeld(None, pdf_flow.section_sources(section), 0, kind, method, section.validated,
                                                          section.validation, section.pages,
                                                          tuple(f"Page {p.number}: {p.note}" for p in part.document.unread_pages)),
                                     assumptions=tuple(current.assumptions if current is not None else ())
                                     + pdf_flow.section_notes(part.document, section))
            if workbook is not None:
                formula_notes, stale = formula_findings(workbook, sheet_index)
                if formula_notes or stale:
                    current = held().get(user.id, record.upload_id)
                    held().update_fields(user.id, record.upload_id,
                                         assumptions=tuple(current.assumptions if current is not None else ()) + formula_notes,
                                         **({"notice": stale} if stale else {}))
            return record, None, 0


        files = [f for f in request.files.getlist("file") if f is not None and f.filename]
        if not files:
            return render_back(return_to, {"title": "No file chosen", "message": "Choose a CSV, Excel or PDF file to upload."}, 400, business)
        if len(files) > MAX_BATCH_FILES:
            return render_back(return_to, {"title": "Too many files", "message": f"Choose up to {MAX_BATCH_FILES} files at a time."}, 400, business)
        automatic = auto_save.auto_on(environ())
        expanded = []
        for upload in files:
            # Inspect the bounded workbook once to find other readable kinds. Each selected
            # sheet then follows the same intake, size, classification and save checks.
            raw = upload.stream.read(SALES_UPLOAD_LIMIT + 1)
            upload.stream.seek(0)
            extra = ()
            if pdf is not None and raw.startswith(b"%PDF") and len(raw) <= SALES_UPLOAD_LIMIT:
                # 2026-10-19: a PDF is a container. Each statement it holds is read offline and goes through intake on its own,
                # like a workbook's sheets; only a PDF with nothing readable offline goes to the AI check page.
                try:
                    document = pdf_flow.read_document(raw, upload.filename)
                except PdfRefused:
                    document = None   # intake explains the refusal in plain words
                if document is not None and document.readable:
                    for index, section in enumerate(document.readable):
                        expanded.append((FileStorage(stream=io.BytesIO(raw), filename=upload.filename),
                                         pdf_flow.PdfPart(document, section, index)))
                    continue
            if len(raw) <= SALES_UPLOAD_LIMIT and not raw.startswith(b"%PDF"):
                first, workbook, _sheets, best, refusal, extra = read_spreadsheet(upload.filename, raw)
                if not refusal and (automatic or workbook is None):
                    # 2026-10-19: every data sheet (auto-save on), and every statement of a sheet that holds several, is its own
                    # upload through the same intake; a sheet with one statement is read exactly as before.
                    sheets_to_read = (best, *extra) if workbook is not None else (None,)
                    entries, split = [], False
                    for index in sheets_to_read:
                        sheet_data = first if index in (None, best) else xlsx.sheet_to_csv(workbook, index)
                        found_parts = table_parts(sheet_data)
                        split = split or bool(found_parts)
                        for table in found_parts or [None]:
                            entries.append((FileStorage(stream=io.BytesIO(raw), filename=upload.filename),
                                            (index, table) if table is not None else index))
                    if split or (workbook is not None and extra):
                        expanded.extend(entries)
                        continue
            expanded.append((upload, None))
        if len(expanded) > 20:
            return render_back(return_to, {"title": "Too many data sheets", "message":
                "Upload fewer files or sheets at once (at most 20 data sheets). Nothing was saved."}, 400, business)

        def try_save(record: HeldUpload) -> Any:
            current = held().get(user.id, record.upload_id)
            if auto is None or current is None or current.notice:
                return None
            try:
                return auto.run(current)
            except Exception:
                log.warning("Automatic save failed; the check page is shown instead")
                return None

        if len(expanded) == 1:
            upload, index = expanded[0]
            record, problem, status = intake(upload, None, index)
            if record is None:
                return render_back(return_to, problem, status, business)
            saved = try_save(record)
            if return_to == "overview":
                name = record.filename or "Your file"
                if saved is not None:
                    upload_summary.remember(session, user.id, saved=[{"name": name, "url": saved.headers["Location"]}])
                    return redirect(url_for("workspace", _anchor="just-added"))
                upload_summary.remember(session, user.id, held=[record.upload_id])
            return saved or redirect(url_for("financial_check", upload_id=record.upload_id))
        for _ in files[1:]:
            limits.record(user.id)
        batch_id = secrets.token_urlsafe(9)
        refused: list[dict[str, str]] = []
        saved_reports = []
        seen_digests = set()
        accepted = 0
        for upload, index in expanded:
            record, problem, status = intake(upload, batch_id, index)
            if record:
                if automatic and record.sha256 in seen_digests:
                    held().discard(user.id, record.upload_id)
                    refused.append({"name": record.filename, "title": "Repeated file", "message":
                        "This file repeats another file in this upload batch, so it was not saved again.", "status": "400"})
                    continue
                seen_digests.add(record.sha256)
                accepted += 1
                response = try_save(record)
                if response is not None:
                    name = record.filename
                    if isinstance(index, pdf_flow.PdfPart):
                        name += f" ({index.label})"
                    elif isinstance(index, tuple):
                        name += f" ({index[1].label})"
                    elif index is not None:
                        name += " (" + str(index + 1) + ")"
                    saved_reports.append({"name": name, "report_url": response.headers["Location"]})
            else:
                refused.append({"name": re.sub(r"\s+", " ", upload.filename or "")[:80], "title": str(problem.get("title", "")),
                                "message": str(problem.get("message", "")), "status": str(status)})
        if not accepted:
            return render_back(return_to, {"title": "None of these files could be used", "message": " ".join(
                f"{r['name']}: {r['message']}" for r in refused)[:600]}, 400, business)
        session["batch_summary"] = {"id": batch_id, "owner": user.id, "files": refused, "saved": saved_reports}
        if return_to == "overview":
            upload_summary.remember(session, user.id, batch_id=batch_id,
                                    saved=[{"name": r["name"], "url": r["report_url"]} for r in saved_reports],
                                    held=[r.upload_id for r in held().batch(user.id, batch_id)],
                                    refused=[{"name": r["name"], "title": r["title"], "message": r["message"]} for r in refused])
            return redirect(url_for("workspace", _anchor="just-added"))
        if len(saved_reports) == 1 and not refused and not held().batch(user.id, batch_id):
            return redirect(saved_reports[0]["report_url"])
        return redirect(url_for("financial_batch", batch_id=batch_id))

    # ---------------------------------------------------------------- M5.2: check the held file, then analyse

    def owned_record(upload_id: str) -> HeldUpload | None:
        if not _UPLOAD_ID.fullmatch(upload_id):
            return None
        return held().get(g.user.id, upload_id)

    def unavailable() -> Response:
        return make_response(render_template("check_gone.html", page="financials"), 404)

    def settle(record: HeldUpload) -> tuple[ImportResult, dict[str, str], str | None, dict[str, Any]]:
        """Re-read the held file with the owner's units, category changes and answers. Returns the result, the answers
        actually applied, an error (or None) and every question asked along the way, answered ones included, so the
        owner can see and change an answer. An answer whose question no longer appears is dropped quietly (another
        answer made it unnecessary)."""
        options = ImportOptions(currency=record.currency, unit_scale=record.unit_scale,
                                category_overrides=dict(record.category_changes))
        applied: dict[str, str] = {}
        asked: dict[str, Any] = {}
        remaining = dict(record.answers)
        result = import_statement(record.data, options)
        for _ in range(MAX_ANSWER_ROUNDS):
            questions = _askable(result)
            asked.update({qid: q for qid, q in questions.items() if qid not in asked})
            usable = {qid: value for qid, value in remaining.items() if qid in questions}
            if not usable:
                return result, applied, None, asked
            try:
                options = options_with_answers(options, [questions[qid] for qid in usable], usable)
            except ValueError:
                return result, applied, "A saved answer could not be applied. Answer that question again.", asked
            applied.update(usable)
            for qid in usable:
                remaining.pop(qid)
            result = import_statement(record.data, options)
        questions = _askable(result)  # the last round may have settled everything: only leftovers are a problem
        asked.update({qid: q for qid, q in questions.items() if qid not in asked})
        if not any(qid in questions for qid in remaining):
            return result, applied, None, asked
        return result, applied, "The answers could not be settled. Cancel and upload the file again.", asked

    def other_kind(data: bytes) -> str | None:
        """A file held as a profit and loss that reads as a sales file or a balance sheet (the owner may have switched it,
        or the routing missed it): the check page offers the switch first instead of asking about every column."""
        if sales is not None and sales_flow.is_sales_file(data):
            return "sales"
        if balance is not None and is_balance_sheet(data):
            return "balance"
        return None

    def render_check(record: HeldUpload, status: int = 200, error: str | None = None,
                     engine_issues: list[dict[str, Any]] | None = None) -> Response:
        ensure_csrf()
        notice = record.notice
        if notice:  # shown once
            record = held().update_fields(g.user.id, record.upload_id, notice=None) or record
        result, applied, settle_error, asked = settle(record)
        if applied != dict(record.answers):  # stored answers that stopped being asked are dropped from the record
            record = held().update(g.user.id, record.upload_id, unit_scale=record.unit_scale, answers=applied,
                                   category_changes=record.category_changes) or record
        try:
            grid = read_grid(record.data, ImportLimits())
        except GridError:
            grid = None
        view = build_check_view(held=record, result=result, grid=grid, remaining_seconds=held().remaining_seconds(record),
                                now_wall=datetime.now(), error=error or settle_error, engine_issues=engine_issues or (),
                                asked=asked, looks_like_kind=other_kind(record.data))
        usage = ledger().usage_for(g.user.id)
        business = find_business(record.business_id) if record.business_id else None
        html = render_template("check.html", page="financials", v=view, business=business, record=record, notice=notice,
                               answer_count=len(record.answers) + (record.unit_scale is not None),
                               credits_used=usage.credits_used,
                               credits_limit=limits.user_credits, ai_available=bool(groq.api_key_from(environ())),
                               help_answer=record.help, help_available=bool(groq.api_key_from(environ())), pdf_note=record.pdf)
        return make_response(html, status)

    def refused(record: HeldUpload, reason: str) -> Response:
        return render_check(record, 400, error=f"That answer could not be used: {reason} Nothing was changed.")

    def rerender(record: HeldUpload, status: int, error: str) -> Response:
        """The check page for any kind of held file, with a message."""
        if record.kind == "sales" and sales is not None:
            return sales.render(record, status, error)
        if record.kind in DOC_KINDS and docs is not None:
            return docs.render_check(record, status, error)
        if record.kind == "balance" and balance is not None:
            return balance.render_check(record, status, error)
        return render_check(record, status, error=error)

    def review_credits() -> int:
        return _REVIEW_CREDITS

    review = review_flow.ReviewFlow(held=held, ledger=ledger, client_factory=client_factory, environ=environ, pricing=pricing,
                                    limits=limits, pl_result=lambda r: settle(r)[0], sales=sales, balance=balance, docs=docs)
    app.jinja_env.globals["review_context"] = review.context

    @app.get("/financials/check/<upload_id>", endpoint="financial_check")
    def financial_check(upload_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        if record.kind in DOC_KINDS and docs is not None:
            return docs.render_check(record)
        if record.kind == "pdf" and pdf is not None:
            return pdf.render_check(record)
        if record.kind == "balance" and balance is not None:
            return balance.render_check(record)
        return sales.render(record) if record.kind == "sales" and sales is not None else render_check(record)

    @app.get('/financials/check/<upload_id>/<any("cleaned.csv","cleaned.xlsx","issues.csv","changes.csv"):export>',
             endpoint="financial_check_download")
    def financial_check_download(upload_id: str, export: str) -> Any:
        if not auth_on():
            return disabled_page()
        record = owned_record(upload_id)
        if record is None:
            abort(404)
        if record.kind == "sales" and sales is not None:
            cleaned = sales_data(sales.result(record), record)
        elif record.kind == "pl":
            cleaned = statement_data(settle(record)[0], record)
        else:
            abort(404)
        if export == "cleaned.xlsx":
            payload = xlsx_bytes(cleaned.sheets)
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            name = {"cleaned.csv": "Cleaned data", "issues.csv": "Issues", "changes.csv": "Changes"}[export]
            payload, mime = csv_bytes(cleaned.sheets[name]), "text/csv"
        response = Response(payload, mimetype=mime)
        response.headers["Content-Disposition"] = f'attachment; filename="solwise-{export}"'
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def saved_location(response: Any, upload_id: str) -> str | None:
        """Where a check route's response sends the owner when it saved a report (a redirect anywhere but this check page)."""
        if getattr(response, "status_code", 0) not in (301, 302, 303):
            return None
        location = response.headers.get("Location", "")
        return None if urlsplit(location).path == url_for("financial_check", upload_id=upload_id) else location

    def back_to_overview(upload_id: str, name: str, response: Any) -> Any:
        """2026-10-20: a file from the Add reports panel that is now saved goes back to the Overview's "Just added" list."""
        location = saved_location(response, upload_id)
        if location is None or not upload_summary.in_flow(session, g.user.id, upload_id):
            return response
        upload_summary.mark_saved(session, g.user.id, upload_id, name, location)
        return redirect(url_for("workspace", _anchor="just-added"))

    @app.post("/financials/check/<upload_id>/answers", endpoint="financial_check_answers")
    def financial_check_answers(upload_id: str) -> Any:
        """The answers, then (2026-10-20, files from the Add reports panel only) one step instead of two: when the answers
        leave nothing to ask, the file is saved by the same automatic-save rules an upload uses, so there is no separate
        "analyse" press. Anything still open, a notice to read, or auto-save off: back to the check page as before."""
        response = check_answers(upload_id)
        user = g.get("user")
        if user is None or not upload_summary.in_flow(session, user.id, upload_id) or saved_location(response, upload_id) is not None:
            return response
        if getattr(response, "status_code", 0) not in (302, 303) or auto is None or not auto_save.auto_on(environ()):
            return response
        record = held().get(user.id, upload_id)
        if record is None or record.notice or record.replaces:
            return response
        try:
            saved = auto.run(record)
        except Exception:
            log.warning("Saving after the answers failed; the check page is shown instead")
            return response
        return response if saved is None else back_to_overview(upload_id, record.filename or "Your file", saved)

    def check_answers(upload_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        if record.kind in DOC_KINDS and docs is not None:
            return docs.answers(record)
        if record.kind == "balance" and balance is not None:
            return balance.answers(record)
        if record.kind == "sales" and sales is not None:
            return sales.answers(record)
        if is_transaction_list(record.data):
            return rerender(record, 400, TRANSACTION_LIST_MESSAGE)
        form = request.form
        raw_currency = form.get("currency", "")
        if raw_currency:
            if raw_currency not in CURRENCY_CHOICES:
                return refused(record, "the currency must be US dollars, pounds or euros.")
            if raw_currency != record.currency:
                record = held().update_fields(g.user.id, upload_id, currency=raw_currency) or record
        units = record.unit_scale
        raw_units = form.get("unit_scale", "")
        if raw_units:
            if raw_units not in UNIT_CHOICES:
                return refused(record, "the units must be exact amounts, thousands or millions.")
            units = UNIT_CHOICES[raw_units]
        try:
            submitted = _read_answers(form)
        except _AnswerError as error:
            return refused(record, error.message)
        result, applied, _, questions = settle(record)  # any question asked during this check, answered ones included
        answers = dict(applied)
        for qid, value in submitted.items():
            question = questions.get(qid)
            if question is None:
                return refused(record, "it does not belong to a question on this page.")
            allowed = {o.value for o in question.options}
            if allowed and not question.free_text and value not in allowed:
                return refused(record, f"choose one of the options shown for “{question.subject or question.kind}”.")
            if not question.free_text and not allowed:
                return refused(record, "that question has no options to choose from.")
            answers[qid] = value
        decisions = {d.key: d for d in result.mapping}
        changes = dict(record.category_changes)
        cat_keys = [key for key in form.keys() if key.startswith("cat:")]
        if len(cat_keys) > MAX_CATEGORY_CHANGES:
            return refused(record, "too many changes were sent.")
        for key in cat_keys:
            decision = decisions.get(key[4:])
            value = form.get(key, "")
            if decision is None:
                return refused(record, "a changed line is not on this page.")
            if value not in OVERRIDE_VALUES:
                return refused(record, "that category is not one of the choices.")
            current = decision.target if decision.status == "mapped" else (IGNORE if decision.status == "ignored" else None)
            if value != current:  # stored by the importer's own line key: the label as written can carry an account code
                changes[decision.key] = value
        try:  # the whole set must be usable together before anything is stored
            trial = ImportOptions(currency=record.currency, unit_scale=units, category_overrides=changes)
            check_round = import_statement(record.data, trial)
            pending = {qid: v for qid, v in answers.items() if qid in _askable(check_round)}
            if pending:
                options_with_answers(trial, [_askable(check_round)[qid] for qid in pending], pending)
        except ValueError:
            return refused(record, "it does not fit this file.")
        held().update(g.user.id, upload_id, unit_scale=units, answers=answers, category_changes=changes)
        return redirect(url_for("financial_check", upload_id=upload_id))

    def save_pl(record: HeldUpload, checks: str | None = None) -> Response:
        """Save a held profit and loss that reads READY and open its report; anything else re-renders the check page.
        ``checks`` (the review label) is accepted for the same shape as the other kinds' save; a P&L report does not
        store it."""
        if is_transaction_list(record.data):
            return rerender(record, 400, TRANSACTION_LIST_MESSAGE)
        result, _applied, _, _asked = settle(record)
        if blockers(record, result) or result.status is not ImportStatus.READY or result.canonical_csv is None:
            return render_check(record, 400)  # the server repeats the page's checks: a disabled button is not the rule
        service = books()
        if len(service.list_reports(g.user.id)) >= MAX_REPORTS_PER_USER:
            return render_check(record, 400, error=f"You have reached the limit of {MAX_REPORTS_PER_USER} saved analyses. "
                                                   "Delete one to add another.")
        business = find_business(record.business_id) if record.business_id else None
        if business is not None:
            try:
                workspace = service.workspace_for_business(g.user.id, business.business_id, business.name)
            except ValueError:  # a name with nothing printable in it: fall back to the id
                workspace = service.workspace_for_business(g.user.id, business.business_id, business.business_id)
        else:  # standalone: the account's first workspace that is NOT linked to a business
            standalone = [w for w in service.list_workspaces(g.user.id) if w.business_ref is None]
            workspace = standalone[0] if standalone else service.create_workspace(g.user.id, DEFAULT_WORKSPACE)
        try:
            outcome = service.analyze_and_save(g.user.id, workspace.workspace_id, result.canonical_csv,
                                               business_label=record.business_label)
        except (ValueError, TypeError):
            return render_check(record, 422, error="The file could not be read for analysis.")
        except BooksStoreError:
            log.error("Saving a financial analysis failed")  # no file content, names or amounts in the log
            abort(500)
        if outcome is None:
            abort(500)
        if outcome.report_id is None:  # the engine blocked it: explained on the check page, nothing saved, still held
            issues = [{**i, "source_ref": _owner_ref(i.get("source_ref"), result)}
                      for i in outcome.report["validation_summary"]["issues"] if i["severity"] == "error"][:200]  # type: ignore[index]
            return render_check(record, 422, engine_issues=issues, error=(
                "This file could not be analyzed. Fix the problems marked Must fix: change how a line was read below, "
                "or correct the file and upload it again. Nothing was saved."))
        held().discard(g.user.id, record.upload_id)
        if not outcome.duplicate:
            analysis_saved()  # 2026-11-08: a new report (one analysis on the owner's plan); the same file again is not
        if outcome.duplicate:
            set_notice(outcome.report_id, "info", "You have already analyzed this exact file, so the saved report is shown.")
        if request.form.get("ai_consent") == "1":
            explain(outcome.report_id, outcome.report)
        return redirect(url_for("financial_report", report_id=outcome.report_id))

    def pl_ready(record: HeldUpload) -> bool:
        """A held profit and loss reads READY with nothing left to answer (the same rule as the analyse button)."""
        if is_transaction_list(record.data):
            return False
        result, *_ = settle(record)
        return result.status is ImportStatus.READY and result.canonical_csv is not None and not blockers(record, result)

    auto = auto_save.AutoSave(environ=environ, held=held, sales=sales, balance=balance, docs=docs, review=review, save_pl=save_pl,
                              pl_ready=pl_ready, sources=sources_store, set_notice=set_notice) if sources_store is not None else None

    def delete_source_report(owner, kind, report_id):
        if kind == "pl":
            result = books().delete_report(owner, report_id, DeletionScope.ORIGINAL_AND_DERIVED)
            ledger().delete_interpretations(owner, report_id)
            if chat_store is not None:
                chat_store().delete_for_report(owner, report_id)
            return result.found
        if kind == "sales":
            return sales_store().delete_upload(owner, report_id)
        if kind == "balance":
            return balance.store().delete(owner, report_id)
        return docs.store().delete(owner, report_id)

    source_deleters = {kind: (lambda owner, report_id, k=kind: delete_source_report(owner, k, report_id))
                       for kind in ("pl", "sales", "balance", "pipeline", "targets", "cashflow", "stock", "receivables", "payables")}

    @app.post("/account/delete-data", endpoint="account_delete_data")
    def account_delete_data() -> Any:
        """Delete all my data (2026-10-18): every report, upload, saved source, held file and conversation of the signed-in
        owner, each through the same owner-scoped delete a single report uses, so nothing linked is left behind. Only after
        the owner types DELETE. The account itself (sign-in) and the record of AI spend (no financial content) stay."""
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        owner = g.user.id
        if request.form.get("confirm", "").strip() != "DELETE":
            return make_response(render_template("account.html", page="account", user=g.user,
                                                 delete_error="Nothing was deleted. Type DELETE in capitals to confirm."), 400)
        removed = 0
        for summary in books().list_reports(owner):
            removed += bool(delete_source_report(owner, "pl", summary.report_id))
        for workspace in books().list_workspaces(owner):
            books().delete_workspace(owner, workspace.workspace_id)
        if sales_store is not None:
            for upload in sales_store().list_uploads(owner):
                removed += bool(sales_store().delete_upload(owner, upload.upload_id))
        if balance is not None:
            for item in balance.store().list_reports(owner):
                removed += bool(balance.store().delete(owner, item["report_id"]))
        if docs is not None:
            for item in docs.store().list_reports(owner):
                removed += bool(docs.store().delete(owner, item["doc_id"]))
        if sources_store is not None:
            sources_store().delete_owner(owner)
        if chat_store is not None:
            chat_store().delete_owner(owner)
        for delete in (extra_owner_deletes() if extra_owner_deletes is not None else []):   # 2026-10-20: the Workspace
            delete(owner)
        for record in held().pending(owner):
            held().discard(owner, record.upload_id)
        session["dash_notice"] = (f"Your data was deleted: {removed} report{'s' if removed != 1 else ''} and uploads, their saved "
                                  "cells, your conversations and everything in your Workspace. Your account is still open; you can upload again or close it.")
        return redirect(url_for("workspace"))

    def source_business(kind, report_id):
        if kind == "pl":
            return business_for_report(report_id)
        if kind == "sales":
            upload = sales_store().get_upload(g.user.id, report_id)
            return find_business(upload.business_ref) if upload and upload.business_ref else None
        return None

    if auto is not None:
        register_source_routes(app, auth_on=auth_on, disabled_page=disabled_page, check_csrf=check_csrf,
                               require_same_origin=require_same_origin, held=held, sources=sources_store,
                               auto_save=auto, deleters=source_deleters, set_notice=set_notice, business_for=source_business)

    @app.context_processor
    def upload_flow_context():
        """2026-10-20: check pages say "Save and continue" for a file from the Add reports panel (its answers save it)."""
        user = g.get("user")
        return {"in_upload_flow": (lambda upload_id: user is not None and upload_summary.in_flow(session, user.id, upload_id))}

    @app.context_processor
    def report_source_context():
        # Rendering a report only reads its owner-scoped source; no provider or parsing work on GET.
        if sources_store is None or g.get("user") is None:
            return {}
        endpoint = request.endpoint
        args = request.view_args or {}
        kinds = {"financial_report": ("pl", "report_id"), "sales_overview": ("sales", "sales_id"),
                 "financial_balance_report": ("balance", "report_id")}
        if endpoint == "financial_document_report" and docs is not None:
            try:
                saved = docs.loaded(args["doc_id"])
            except NotFound:  # another owner's or missing report: let the 404 page render without a strip
                return {}
            kind, report_id = saved["kind"], args["doc_id"]
        elif endpoint in kinds:
            kind, key = kinds[endpoint]
            report_id = args[key]
        else:
            return {}
        return {"read_strip": strip_view(sources_store().get(g.user.id, kind, report_id))}

    @app.post("/financials/check/<upload_id>/analyse", endpoint="financial_check_analyse")
    def financial_check_analyse(upload_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        blocked = review.gate(record)
        if blocked:
            return rerender(record, 400, blocked)
        if record.kind in DOC_KINDS and docs is not None:
            response = docs.save(record, checks=review.label_for(record) if review.required() else None)
        elif record.kind == "balance" and balance is not None:
            response = balance.save(record, checks=review.label_for(record) if review.required() else None)
        elif record.kind == "sales" and sales is not None:
            response = sales.analyse(record)
        else:
            response = save_pl(record)
        if record.replaces and auto is not None:
            return finish_replacement(record, response, sources=sources_store, auto_save=auto, deleters=source_deleters)
        return back_to_overview(upload_id, record.filename or "Your file", response)

    def sales_action(upload_id: str, action: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None or sales is None:
            return unavailable()
        if action == "kind":
            if request.form.get("kind") == "pl" and is_transaction_list(record.data):
                return rerender(record, 400, TRANSACTION_LIST_MESSAGE)   # a list of transactions is not read as a P&L
            return sales.kind(record)
        if record.kind != "sales":
            abort(400)
        return getattr(sales, action)(record)

    @app.post("/financials/check/<upload_id>/sheet", endpoint="financial_check_sheet")
    def financial_check_sheet(upload_id: str) -> Any:
        """M11: read another sheet of the held workbook (the owner's choice; nothing decided about the old one is kept)."""
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        choice = request.form.get("sheet", "")
        if record.workbook is None or not choice.isdigit() or not 0 <= int(choice) < len(record.sheets):
            abort(400)
        try:
            data = xlsx.sheet_to_csv(record.workbook, int(choice))
        except xlsx.XlsxError:
            abort(400)
        found = classify_table(data, filename=record.filename, sales=sales is not None, docs=docs is not None, balance=balance is not None)
        kind = found.kind or "pl"
        if found.refusal == "transaction_list":   # the old sheet stays; nothing about it changes
            return rerender(record, 400, TRANSACTION_LIST_MESSAGE)
        held().switch_sheet(g.user.id, upload_id, data=data, sheet_index=int(choice), kind=kind)
        if kind == "balance":
            balance.hold_options(g.user.id, upload_id)
        if kind in DOC_KINDS:
            docs.hold_options(g.user.id, upload_id, kind)
        return redirect(url_for("financial_check", upload_id=upload_id))

    @app.post("/financials/check/<upload_id>/kind", endpoint="financial_check_kind")
    def financial_check_kind(upload_id: str) -> Any:
        return sales_action(upload_id, "kind")

    @app.post("/financials/check/<upload_id>/columns", endpoint="financial_check_columns")
    def financial_check_columns(upload_id: str) -> Any:
        return sales_action(upload_id, "columns")

    @app.post("/financials/check/<upload_id>/ai-suggest", endpoint="financial_check_ai_suggest")
    def financial_check_ai_suggest(upload_id: str) -> Any:
        return sales_action(upload_id, "ai_suggest")

    @app.post("/financials/check/<upload_id>/review", endpoint="financial_check_review")
    def financial_check_review(upload_id: str) -> Any:
        """Layer 2: one click, one metered request per file (1 credit). GET and refresh never call the model."""
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        if request.form.get("ai_consent") != "1":
            return rerender(record, 400, "Tick the box to send a masked view of this file to Groq, an AI provider. Nothing was sent.")
        reason = review.run(g.user.id, record) if record.kind in review_flow.REVIEWED_KINDS else "This file cannot be checked."
        return redirect(url_for("financial_check", upload_id=upload_id) + "#second-check") if not reason else             rerender(owned_record(upload_id) or record, 200, reason)

    @app.post("/financials/check/<upload_id>/review/decide", endpoint="financial_check_review_decide")
    def financial_check_review_decide(upload_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        if not review.decide(g.user.id, record, request.form.get("concern", "")):
            return rerender(record, 400, "That concern is not on this page. Nothing was changed.")
        return redirect(url_for("financial_check", upload_id=upload_id) + "#second-check")

    @app.get("/financials/batch/<batch_id>", endpoint="financial_batch")
    def financial_batch(batch_id: str) -> Any:
        """Several files uploaded together: one row per file with both checks, each saved on its own page."""
        if not auth_on():
            return disabled_page()
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,24}", batch_id):
            return unavailable()
        ensure_csrf()
        records = held().batch(g.user.id, batch_id)
        summary = session.get("batch_summary") or session.get("batch_refused") or {}
        summary = summary if summary.get("id") == batch_id and summary.get("owner", g.user.id) == g.user.id else {}
        refused, saved_reports = summary.get("files", []), summary.get("saved", [])
        if not records and not refused and not saved_reports:
            return unavailable()
        rows = []
        for record in records:
            ctx = review.context(record) if record.kind in review_flow.REVIEWED_KINDS else {"applicable": False}
            if record.kind == "pdf":
                status, ai = "Text read; waiting for you to send it to the AI", "Not yet"
            elif ctx.get("applicable"):
                status = "Ready" if not any(c["source"] == "python" and c["open"] for c in ctx["concerns"]) else "Python found a disagreement"
                ai = {"done": "Done" + (f", {ctx['open_count']} open concern(s)" if ctx["open_count"] else ", no open concerns"),
                      "incomplete": "Incomplete, not counted as agreement" + (f", {ctx['open_count']} open concern(s)" if ctx["open_count"] else ""),
                      "unavailable": "Could not run", "failed": "Could not run"}.get(ctx["status"], "Not run yet")
            else:
                status, ai = "Needs your answers first", "Starts once ready"
            rows.append({"record": record, "kind": {"pl": "Profit and loss", "sales": "Sales", "balance": "Balance sheet", "pdf": "PDF", "pipeline": "Sales pipeline", "targets": "Targets and commission", "cashflow": "Cash flow", "stock": "Stock report", "receivables": "Receivables aging", "payables": "Payables aging"}.get(record.kind, record.kind),
                         "status": status, "ai": ai, "can_review": bool(ctx.get("applicable")) and ctx.get("status") != "done" and ctx.get("ai_possible")})
        runnable = [r for r in rows if r["can_review"]]
        return make_response(render_template("batch.html", page="financials", rows=rows, refused=refused, saved_reports=saved_reports, batch_id=batch_id,
                                             runnable=len(runnable), credits=review_credits(), ai_possible=review.ai_possible(),
                                             notice=session.pop("batch_notice", None)))

    @app.post("/financials/batch/<batch_id>/review", endpoint="financial_batch_review")
    def financial_batch_review(batch_id: str) -> Any:
        """Layer 2 for every ready file of the batch: one tick, one metered request per file, stops when the allowance is used."""
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        records = held().batch(g.user.id, batch_id) if re.fullmatch(r"[A-Za-z0-9_-]{8,24}", batch_id) else []
        if not records:
            return unavailable()
        if request.form.get("ai_consent") != "1":
            session["batch_notice"] = "Tick the box to send a masked view of each file to Groq. Nothing was sent."
            return redirect(url_for("financial_batch", batch_id=batch_id))
        ran, notes = 0, []
        for record in records:
            ctx = review.context(record) if record.kind in review_flow.REVIEWED_KINDS else {"applicable": False}
            if not ctx.get("applicable") or ctx.get("status") == "done":
                continue
            reason = review.run(g.user.id, record)
            if reason:
                notes.append(f"{record.filename or 'A file'}: {reason}")
                if "allowance" in reason:
                    break
            else:
                ran += 1
        session["batch_notice"] = f"The second check ran on {ran} file{'s' if ran != 1 else ''}." + ("".join(" " + n for n in notes))[:400]
        return redirect(url_for("financial_batch", batch_id=batch_id))

    @app.post("/financials/check/<upload_id>/pdf-read", endpoint="financial_check_pdf_read")
    def financial_check_pdf_read(upload_id: str) -> Any:
        """One click, one metered request (2 credits). GET and refresh never call the model."""
        if not auth_on() or pdf is None:
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        if record.kind != "pdf":
            abort(400)
        return pdf.read(record, request.form.get("ai_consent") == "1")

    @app.post("/financials/check/<upload_id>/help", endpoint="financial_check_help")
    def financial_check_help(upload_id: str) -> Any:
        """G3: one click, one metered request, answered from a fact sheet built here (never a cell value or the file)."""
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record = owned_record(upload_id)
        if record is None:
            return unavailable()
        if record.kind == "balance":
            abort(400)  # balance sheets use no AI
        if request.form.get("ai_consent") != "1":
            error = "Tick the box to send the list of what is left to Groq, an AI provider. Nothing was sent."
            return sales.render(record, 400, error) if record.kind == "sales" and sales is not None else render_check(record, 400, error=error)
        if record.kind == "sales" and sales is not None:
            sheet = sales.help_sheet(record)
        else:
            result, _applied, _error, _asked = settle(record)
            sheet = fact_sheet(file_kind="profit and loss", steps=[(reason, False) for reason in blockers(record, result)],
                               headings=[], refusal_codes=[i.code for i in result.issues if i.blocking])
        key = groq.api_key_from(environ())
        factory = client_factory()
        client = factory(key) if key and factory is not None else (groq.GroqClient(key) if key else None)
        answer = upload_help.ask(sheet, request.form.get("question", ""), owner_id=g.user.id, client=client, ledger=ledger(),
                                 pricing=pricing, limits=limits)
        held().update_fields(g.user.id, upload_id, help=answer)
        return redirect(url_for("financial_check", upload_id=upload_id) + "#upload-help")

    @app.post("/financials/check/<upload_id>/cancel", endpoint="financial_check_cancel")
    def financial_check_cancel(upload_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        if owned_record(upload_id) is None:
            return unavailable()
        held().discard(g.user.id, upload_id)
        if from_files_list():
            set_notice(None, "info", "Your file was deleted. Nothing was saved.")
            return redirect(url_for("financials"))
        if request.form.get("next") == "upload":  # "Wrong file? Upload a different one": straight back to the upload box
            session["dash_notice"] = "That file was deleted. Nothing was saved. Choose the right file below."
            return redirect(url_for("workspace") + "#upload")
        session["dash_notice"] = "Your file was deleted. Nothing was saved."
        return redirect(url_for("workspace"))


    @app.get("/financials/documents/<doc_id>", endpoint="financial_document_report")
    def financial_document_report(doc_id: str) -> Any:
        if not auth_on() or docs is None:
            return disabled_page()
        return docs.report(doc_id)

    @app.post("/financials/documents/<doc_id>/delete", endpoint="financial_document_delete")
    def financial_document_delete(doc_id: str) -> Any:
        if not auth_on() or docs is None:
            return disabled_page()
        require_same_origin()
        check_csrf()
        kind = docs.loaded(doc_id)["kind"]   # 404 unless it is this account's
        response = docs.delete(doc_id)
        if sources_store is not None:   # the cells behind the report go with it
            sources_store().delete(g.user.id, kind, doc_id)
        if from_files_list():
            session.pop("dash_notice", None)
            set_notice(None, "info", "The report was deleted.")
            return redirect(url_for("financials"))
        return response

    @app.get("/financials/balance/<report_id>", endpoint="financial_balance_report")
    def financial_balance_report(report_id: str) -> Any:
        if not auth_on() or balance is None:
            return disabled_page()
        return balance.report(report_id)

    @app.post("/financials/balance/<report_id>/delete", endpoint="financial_balance_delete")
    def financial_balance_delete(report_id: str) -> Any:
        if not auth_on() or balance is None:
            return disabled_page()
        require_same_origin()
        check_csrf()
        response = balance.delete(report_id)
        if sources_store is not None:   # the cells behind the report go with it
            sources_store().delete(g.user.id, "balance", report_id)
        if from_files_list():
            session.pop("dash_notice", None)
            set_notice(None, "info", "The balance sheet report was deleted.")
            return redirect(url_for("financials"))
        return response

    @app.get("/financials/reports/<report_id>", endpoint="financial_report")
    def financial_report(report_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        return render_report(report_id, load_report(report_id))

    @app.post("/financials/reports/<report_id>/explain", endpoint="financial_explain")
    def financial_explain(report_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        report = load_report(report_id)
        if request.form.get("ai_consent") != "1":
            return render_report(report_id, report, 400, {"kind": "ai", "message":
                                 "Tick the box to confirm you agree to send the calculated results to Groq."})
        explain(report_id, report)
        return redirect(url_for("financial_report", report_id=report_id))

    # ---------------------------------------------------------------- D4: ask about this report

    def chat_refused(report_id: str, report: dict[str, object], status: int, message: str, draft: str) -> Response:
        """The report page with the reason by the question box and the typed question kept. Nothing was sent."""
        return render_report(report_id, report, status, chat_state={"error": message, "draft": draft})

    @app.post("/financials/reports/<report_id>/chat", endpoint="financial_chat")
    def financial_chat(report_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        report = load_report(report_id)  # 404 unless it is this account's
        owner = g.user.id
        typed = chat.clean_question(request.form.get("question", "")[:4000])
        draft = typed[:chat.MAX_QUESTION_CHARS]
        if not chat.chat_available(report) or chat_store is None:
            return chat_refused(report_id, report, 400, chat.NO_FIGURES, "")
        patterns = notable_patterns(report)
        starter = request.form.get("starter")
        if starter is not None:  # the server maps the index to the question it computes; a tampered value is refused
            starters = chat.starter_questions(report, patterns)
            if starter not in ("0", "1", "2") or int(starter) >= len(starters):
                return chat_refused(report_id, report, 400, "That suggested question is not available. Choose one shown "
                                                            "below or type your own.", draft)
            question = starters[int(starter)]
        else:
            question = chat.clean_question(request.form.get("suggested", "")[:4000]) or typed
        if not question:
            return chat_refused(report_id, report, 400, "Type a question, or choose one of the suggested questions.", draft)
        if len(question) > chat.MAX_QUESTION_CHARS:
            return chat_refused(report_id, report, 400, f"Questions can be up to {chat.MAX_QUESTION_CHARS} characters. "
                                                        f"Yours has {len(question)}; make it shorter.", draft)
        conversation = chat.exchanges(chat_store().history(owner, report_id))
        if not conversation and request.form.get("ai_consent") != "1":  # D12: one tick per conversation
            return chat_refused(report_id, report, 400, "Tick the box to agree to send the calculated results and your "
                                                        "question to Groq.", question)
        limiter = chat_limit()
        limited = limiter.check(owner)
        if limited is not None:
            kind, wait = limited
            response = chat_refused(report_id, report, 429, chat_limit_message(kind, wait, limiter), question)
            response.headers["Retry-After"] = str(wait)
            return response
        if not limiter.try_begin(owner):
            return chat_refused(report_id, report, 429, "Solwise is still answering your last question. Wait for it, "
                                                        "then ask again.", question)
        try:
            sales_context = None
            upload = linked_sales(report_id)
            # The owner's tick, remembered for this report so a suggested follow-up keeps it; a form without the
            # choice never counts as a fresh yes to adding the sales file.
            if request.form.get("sales_offered") == "1":
                session[_sales_choice_key(report_id)] = wanted = request.form.get("use_sales") == "1"
            else:
                wanted = session.get(_sales_choice_key(report_id), False) is True
            if upload is not None and wanted and sales_store is not None:
                sales_context = chat.SalesContext(build_overview(upload, sales_store().lines(owner, upload.upload_id)),
                                                  sales_flow.upload_currency(upload), upload.date_from, upload.date_to)
            outcome = chat.ask(
                ledger=ledger(), owner_id=owner, report_id=report_id, report=report, patterns=patterns, question=question,
                history=conversation, store=chat_store(), client_factory=client_factory(),
                api_key=groq.api_key_from(environ()), pricing=pricing, limits=limits, sales=sales_context,
                line_refs=saved_owner_refs(report, books().line_sources(owner, report_id)),  # where each figure is in the file
            )
        finally:
            limiter.end(owner)
        if outcome.reserved:  # counted when a provider request was reserved (D5)
            limiter.record(owner)
        if outcome.status in ("ok", "saved"):
            return redirect(url_for("financial_report", report_id=report_id, _anchor="chat-latest"), 303)
        if outcome.status == "unsaved" and outcome.answer is not None:  # shown once, directly: it could not be stored
            return render_report(report_id, report, 200, chat_state={
                "error": outcome.message, "draft": "",
                "unsaved": {"question": question, "answer": outcome.answer.to_dict()}})
        set_notice(report_id, "chat", outcome.message)
        session["chat_draft"] = question[:chat.MAX_QUESTION_CHARS]  # the question goes back in the box
        return redirect(url_for("financial_report", report_id=report_id, _anchor="chat"), 303)

    @app.post("/financials/reports/<report_id>/chat/clear", endpoint="financial_chat_clear")
    def financial_chat_clear(report_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        load_report(report_id)  # 404 unless it is this account's
        if chat_store is not None:
            chat_store().delete_for_report(g.user.id, report_id)
        set_notice(report_id, "chat", "Conversation cleared. Solwise no longer keeps it.")
        return redirect(url_for("financial_report", report_id=report_id, _anchor="chat"), 303)

    @app.post("/financials/reports/<report_id>/delete", endpoint="financial_delete")
    def financial_delete(report_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        scope = request.form.get("scope")
        if scope not in ("all", "original"):
            abort(400)
        load_report(report_id)  # 404 unless it is this account's
        business = business_for_report(report_id)  # read before the deletion, while the report still exists
        if scope == "original":
            # v1 never stores the uploaded file, so there is nothing to remove; the analysis stays.
            set_notice(report_id, "info", "Solwise deleted your uploaded file when this analysis was saved, so there is no original to delete. "
                                          "Your analysis is unchanged. Use \"Delete report and analysis\" to remove the analysis.")
            return redirect(url_for("financial_report", report_id=report_id))
        result = books().delete_report(g.user.id, report_id, DeletionScope.ORIGINAL_AND_DERIVED)
        if not result.found:
            abort(404)
        ledger().delete_interpretations(g.user.id, report_id)  # the cost record stays: it holds no financial content
        if chat_store is not None:
            chat_store().delete_for_report(g.user.id, report_id)  # D6: the conversation goes with its report
        if sources_store is not None:
            sources_store().delete(g.user.id, "pl", report_id)  # the cells behind the report go with it
        set_notice(None, "info", "Report and analysis deleted. The record of AI spend, which holds no financial content, is kept.")
        if business is not None:
            return redirect(url_for("financials", business_id=business.business_id))
        return redirect(url_for("financials"))
