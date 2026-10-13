"""BooksService: the offline interface a Flask route can call. No web code is imported here.

The caller (a future Flask route) is responsible for authentication, CSRF and same-origin checks,
request size limits and ``Cache-Control: no-store``. It passes the verified user's id as
``owner_id``. Everything the service returns is owner-scoped:

* ``None`` (or ``DeletionResult.found == False``) means "not found or not yours"; map it to 404.
* ``ValueError`` means a malformed argument (for example an empty workspace name); map it to 400.
* ``BooksIntegrityError`` means stored data failed verification; the report is never returned.
  Map it to a generic 500 and log the report id only.

Blocked analyses are returned to the caller but never stored.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from gambit.books.contracts import ResultStatus
from gambit.books.csv_reader import Limits
from gambit.books.report import analyze_csv, build_report, to_json, utc_now_text
from gambit.books_store.records import evidence_lines
from gambit.books_store.repository import (
    BooksRepository,
    DeletionResult,
    DeletionScope,
    EvidenceLine,
    ReportSummary,
    WorkspaceRecord,
    require_owner_id,
)


@dataclass(frozen=True, slots=True)
class SaveOutcome:
    saved: bool  # this call stored a new report
    duplicate: bool  # identical content was already stored in the workspace; that report is returned
    report_id: str | None  # None when nothing is stored (blocked analysis)
    workspace_id: str
    result_status: str  # complete | partial | blocked
    report: dict[str, object]


class BooksService:
    def __init__(
        self,
        repository: BooksRepository,
        *,
        clock: Callable[[], str] | None = None,
        limits: Limits = Limits(),
    ) -> None:
        self._repository = repository
        self._clock = clock or utc_now_text
        self._limits = limits

    # ---- workspaces

    def create_workspace(self, owner_id: str, name: str) -> WorkspaceRecord:
        return self._repository.create_workspace(owner_id, name)

    def list_workspaces(self, owner_id: str) -> list[WorkspaceRecord]:
        return self._repository.list_workspaces(owner_id)

    def find_workspace_for_business(self, owner_id: str, business_ref: str) -> WorkspaceRecord | None:
        """This owner's workspace for a saved business, or None. Reading never creates anything.

        ``business_ref`` is an opaque id from gambit.db; this store does not check that the business exists
        (that is the web layer's job), it only keeps the link, one workspace per owner and business.
        """
        return self._repository.get_workspace_for_business(owner_id, business_ref)

    def workspace_for_business(self, owner_id: str, business_ref: str, name: str) -> WorkspaceRecord:
        """This owner's workspace for a saved business, created once (and safely under concurrent requests)
        if it does not exist yet. An existing workspace is returned as it is, never renamed or re-linked."""
        return self._repository.get_or_create_workspace_for_business(owner_id, business_ref, name)

    # ---- analysis

    def analyze_and_save(
        self, owner_id: str, workspace_id: str, csv_bytes: bytes, *, business_label: str = ""
    ) -> SaveOutcome | None:
        """Analyse a CSV statement and store it if it is complete or partial.

        Returns None when the workspace is not this owner's. Identical content already stored in
        the workspace is not stored twice; the existing (verified) report is returned instead.
        """
        owner = require_owner_id(owner_id)
        if not isinstance(csv_bytes, (bytes, bytearray)):
            raise TypeError("csv_bytes must be bytes.")
        if self._repository.get_workspace(owner, workspace_id) is None:
            return None
        analysis = analyze_csv(bytes(csv_bytes), self._limits)
        if analysis.result_status is ResultStatus.BLOCKED:
            report = build_report(analysis, business_label=business_label, generated_at=self._clock())
            return SaveOutcome(False, False, None, workspace_id, str(analysis.result_status), report)

        existing = self._repository.find_report_id(owner, workspace_id, analysis.snapshot.content_hash)
        if existing is None:
            report_json = to_json(
                build_report(analysis, business_label=business_label, generated_at=self._clock())
            )
            saved = self._repository.save_analysis(owner, workspace_id, analysis, report_json)
            if saved is None:
                return None  # the workspace was deleted in the meantime
            report_id, created = saved.report_id, saved.created
        else:
            report_id, created = existing, False
        report = self.get_report(owner, report_id)  # read back and verify before returning
        if report is None:
            return None
        return SaveOutcome(created, not created, report_id, workspace_id, str(report["result_status"]), report)

    # ---- reports

    def get_report_json(self, owner_id: str, report_id: str) -> str | None:
        """The canonical report text, byte for byte as stored, after verification."""
        records = self._repository.load_records(owner_id, report_id)
        return None if records is None else records.report.report_json

    def get_report(self, owner_id: str, report_id: str) -> dict[str, object] | None:
        text = self.get_report_json(owner_id, report_id)
        return None if text is None else json.loads(text)

    def list_reports(self, owner_id: str, workspace_id: str | None = None) -> list[ReportSummary]:
        return self._repository.list_reports(owner_id, workspace_id)

    def get_evidence(
        self, owner_id: str, report_id: str, metric_id: str
    ) -> tuple[EvidenceLine, ...] | None:
        """The stored source lines behind one metric. None when the report or metric is unknown."""
        records = self._repository.load_records(owner_id, report_id)
        if records is None or not isinstance(metric_id, str):
            return None
        return evidence_lines(records, metric_id)

    def line_sources(self, owner_id: str, report_id: str) -> dict[str, str | None] | None:
        """Where each stored line came from in the owner's own file, by line id: the ``source_id`` the importer
        recorded (a cell such as ``C7``, ``row 12``, the file's own line id, or a ``declared:``/``netprofit:`` id for
        a zero that is not in the file), or None when none was recorded. Read only (V1 2A, owner-approved
        2026-10-12). None when the report is unknown or not this owner's, the same answer as ``get_report``."""
        records = self._repository.load_records(owner_id, report_id)
        if records is None:
            return None
        return {line.line_id: line.source_id for line in records.lines}

    # ---- deletion

    def delete_report(
        self,
        owner_id: str,
        report_id: str,
        scope: DeletionScope = DeletionScope.ORIGINAL_AND_DERIVED,
    ) -> DeletionResult:
        return self._repository.delete_report(owner_id, report_id, scope)

    def delete_workspace(self, owner_id: str, workspace_id: str) -> DeletionResult:
        return self._repository.delete_workspace(owner_id, workspace_id)
