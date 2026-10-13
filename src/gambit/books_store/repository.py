"""The database-neutral storage contract for financial analyses.

Nothing here knows about SQL or a database driver. ``SQLiteBooksRepository`` implements the
:class:`BooksRepository` protocol today. A PostgreSQL implementation must implement the same
protocol and pass the same contract tests.

Ownership rules every implementation follows:

* Every private operation takes ``owner_id`` first and filters on it.
* A record that does not exist and a record owned by someone else look the same: ``None``,
  or a :class:`DeletionResult` with ``found=False``. Nothing reveals another owner's data.
* An id that is not a well-formed record id is simply "not found".
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from gambit.books.contracts import Money

if TYPE_CHECKING:
    from gambit.books.report import Analysis
    from gambit.books_store.records import AnalysisRecords

MAX_OWNER_ID_CHARS = 128
MAX_WORKSPACE_NAME_CHARS = 80
MAX_BUSINESS_REF_CHARS = 64
_RECORD_ID = re.compile(r"[0-9a-f]{32}")
# The shape of a saved business id (``biz_`` + hex) as the web layer validates it. The books store never
# looks the business up (that lives in gambit.db); it only stores this opaque reference, so it is kept to
# plain ASCII with no whitespace, quotes or separators.
_BUSINESS_REF = re.compile(r"[A-Za-z0-9_-]{1,64}")


class BooksStoreError(Exception):
    """Something could not be stored or read. Messages never contain financial content."""


class BooksIntegrityError(BooksStoreError):
    """Stored data failed verification. The report must not be served."""


class BooksSchemaVersionError(BooksStoreError):
    """The database file is not a books.db this code can use (schema v2, or a v1 file it can upgrade),
    or it is another application's database."""


def require_owner_id(owner_id: object) -> str:
    """Return a valid owner id or raise ValueError. Ids are opaque (e.g. a Supabase user UUID)."""
    if not isinstance(owner_id, str) or not 1 <= len(owner_id) <= MAX_OWNER_ID_CHARS:
        raise ValueError("owner_id must be a non-empty string of at most 128 characters.")
    if any(ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf") for ch in owner_id):
        raise ValueError("owner_id must not contain whitespace or control characters.")
    return owner_id


def is_record_id(value: object) -> bool:
    return isinstance(value, str) and _RECORD_ID.fullmatch(value) is not None


def clean_workspace_name(name: object) -> str:
    if not isinstance(name, str):
        raise ValueError("A workspace name must be text.")
    # control and invisible format characters become spaces, then whitespace is collapsed
    spaced = "".join(" " if unicodedata.category(ch) in ("Cc", "Cf") else ch for ch in name)
    cleaned = re.sub(r"\s+", " ", spaced).strip()
    if not cleaned:
        raise ValueError("A workspace name is required.")
    return cleaned[:MAX_WORKSPACE_NAME_CHARS]


class DeletionScope(StrEnum):
    """What a deletion removes.

    books.db v1 never stores original uploads, so ORIGINAL_ONLY has nothing to delete and leaves
    the analysis in place; ORIGINAL_AND_DERIVED removes the analysis (and, once originals are
    stored in a later version, the original too). The two scopes exist now so callers and tests
    already use the shape the retention work will need.
    """

    ORIGINAL_ONLY = "original_only"
    ORIGINAL_AND_DERIVED = "original_and_derived"


def clean_business_ref(value: object) -> str:
    """Return a well-formed business reference or raise ValueError. Nothing is cleaned up or guessed: a
    reference is an exact id, so anything but plain ``[A-Za-z0-9_-]`` up to 64 characters is refused."""
    if not isinstance(value, str) or _BUSINESS_REF.fullmatch(value) is None:
        raise ValueError("A business reference must be 1 to 64 letters, digits, underscores or hyphens.")
    return value


ORIGINAL_NOT_STORED = "not_stored"


@dataclass(frozen=True, slots=True)
class WorkspaceRecord:
    workspace_id: str
    name: str
    created_at: str
    # The saved business this workspace belongs to (an id in gambit.db), or None for a standalone workspace.
    # Set when the workspace is created and never changed.
    business_ref: str | None = None


@dataclass(frozen=True, slots=True)
class ReportSummary:
    """Listing metadata only. Open the report to get verified content."""

    report_id: str
    workspace_id: str
    business_label: str
    generated_at: str
    result_status: str
    created_at: str


@dataclass(frozen=True, slots=True)
class SavedReport:
    report_id: str
    workspace_id: str
    created: bool  # False when identical content was already stored in this workspace


@dataclass(frozen=True, slots=True)
class EvidenceLine:
    """One source line behind a metric, with its exact amount (None means no value, not zero)."""

    line_id: str
    source_ref: str
    period_id: str
    account_label: str
    category: str | None
    subcategory: str | None
    line_role: str
    value_state: str
    amount: Money | None


@dataclass(frozen=True, slots=True)
class DeletionResult:
    found: bool
    scope: DeletionScope
    derived_rows_deleted: Mapping[str, int] = field(default_factory=dict)
    original_file: str = ORIGINAL_NOT_STORED


class BooksRepository(Protocol):
    """Owner-scoped storage of validated financial analyses."""

    def create_workspace(self, owner_id: str, name: str, business_ref: str | None = None) -> WorkspaceRecord:
        """Create a workspace, optionally linked to one business. An owner has at most one workspace per
        business: a second one raises BooksStoreError."""
        ...

    def get_workspace(self, owner_id: str, workspace_id: str) -> WorkspaceRecord | None: ...

    def get_workspace_for_business(self, owner_id: str, business_ref: str) -> WorkspaceRecord | None:
        """This owner's workspace for that business, or None. Never creates anything."""
        ...

    def get_or_create_workspace_for_business(self, owner_id: str, business_ref: str, name: str) -> WorkspaceRecord:
        """The owner's workspace for that business, created (atomically, once) if it does not exist yet.
        An existing workspace is returned as it is: it is never renamed or re-linked."""
        ...

    def list_workspaces(self, owner_id: str) -> list[WorkspaceRecord]: ...

    def find_report_id(self, owner_id: str, workspace_id: str, content_hash: str) -> str | None: ...

    def save_analysis(
        self, owner_id: str, workspace_id: str, analysis: Analysis, report_json: str
    ) -> SavedReport | None:
        """Store a complete or partial analysis and its canonical report in one transaction.

        Returns None when the workspace is not this owner's. Raises BooksStoreError for a blocked
        analysis or anything that cannot be stored exactly; nothing is written in that case.
        """
        ...

    def load_records(self, owner_id: str, report_id: str) -> AnalysisRecords | None:
        """Return the stored rows and canonical report, verified. Raises BooksIntegrityError."""
        ...

    def list_reports(self, owner_id: str, workspace_id: str | None = None) -> list[ReportSummary]: ...

    def delete_report(
        self, owner_id: str, report_id: str, scope: DeletionScope = DeletionScope.ORIGINAL_AND_DERIVED
    ) -> DeletionResult: ...

    def delete_workspace(self, owner_id: str, workspace_id: str) -> DeletionResult: ...
