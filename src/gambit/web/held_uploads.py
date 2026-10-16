"""Uploaded files held in memory while their owner checks how they were read (M5.2).

An upload is held for at most ``HOLD_SECONDS`` from the moment it arrives, for the account that uploaded it only. It is
deleted when the analysis is saved, when the owner cancels or uploads a replacement, when its time is up, or when the
process stops. Nothing here touches the disk, logs file content or talks to the network: the bytes live in this
process's memory and nowhere else.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any
from dataclasses import dataclass, field, replace
from types import MappingProxyType

HOLD_SECONDS = 15 * 60
MAX_HELD = 20
MAX_HELD_BYTES = 200 * 1024 * 1024  # M6: sales files can be 20 MB; all held files together stay under this
SALES_FIELDS = frozenset({"kind", "sales_options", "ai_suggestion", "matching_source", "overlap_choice", "notice",
                          "workbook", "sheets", "sheet_index", "currency", "help", "pdf", "review", "assumptions", "replaces", "rivals"})
MAX_DISPLAY_CHARS = 80


class HeldUploadsFull(Exception):
    """Too many files are being checked at once; nothing was held."""


def _frozen(mapping: Mapping[str, str]) -> Mapping[str, str]:
    return MappingProxyType(dict(mapping))


def _display_name(filename: str) -> str:
    base = re.split(r"[\\/]", filename or "")[-1]
    return re.sub(r"\s+", " ", base).strip()[:MAX_DISPLAY_CHARS]


@dataclass(frozen=True)
class HeldUpload:
    upload_id: str
    owner_id: str
    business_id: str | None
    business_label: str
    filename: str
    data: bytes = field(repr=False)
    sha256: str
    created_at: float
    hold_seconds: int = HOLD_SECONDS
    unit_scale: int | None = None
    answers: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    category_changes: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    # M6 sales files: what kind of file this is and the owner's sales choices (sales_import.SalesOptions)
    kind: str = "pl"  # "pl" | "sales"
    sales_options: Any = None
    ai_suggestion: Any = None  # sales_import.ai_suggest.Suggestion, shown pre-filled, never applied on its own
    matching_source: str = "layout"  # "layout" | "owner" | "ai_confirmed"
    overlap_choice: str | None = None  # "replace" | "keep_both", once asked
    notice: str | None = None  # one short message for the next view of the check page
    # M11 Excel: the workbook as uploaded (``data`` is the chosen sheet as CSV), its sheets and the chosen one
    workbook: bytes | None = field(default=None, repr=False)
    sheets: tuple[tuple[str, bool], ...] = ()
    sheet_index: int = 0
    # 2026-10-12: the currency the amounts are in (what the file states, else USD; the owner can change it). Never
    # converted: every figure for this upload is shown in it.
    currency: str = "USD"
    # G3: the AI help answer shown on the check page (insights.upload_help.HelpAnswer); never re-asked by a refresh
    help: Any = None
    # PDF upload: the masked text, then where each figure was found (web.pdf_flow.PdfHeld); never the PDF itself
    pdf: Any = None
    # Two-layer check: layer 2 (AI) outcome and the owner's decisions (review.model.ReviewState), and the batch this file came in
    review: Any = None
    rivals: tuple = ()  # (candidate source, ((column index, field value), ...)) for a saved amount choice
    assumptions: tuple = ()  # 2026-10-15: assumptions.Assumption items, defaults used because the file did not say
    batch_id: str | None = None
    replaces: tuple[str, str] | None = None  # saved report retained until this reading saves

    @property
    def expires_at(self) -> float:
        return self.created_at + self.hold_seconds


class HeldUploads:
    """Thread-safe, in-memory, one held upload per owner, at most ``max_held`` in all."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, *, hold_seconds: int = HOLD_SECONDS,
                 max_held: int = MAX_HELD) -> None:
        self._clock = clock
        self._hold_seconds = hold_seconds
        self._max_held = max_held
        self._records: dict[str, HeldUpload] = {}
        self._lock = threading.Lock()

    def _sweep(self) -> None:
        now = self._clock()
        for upload_id in [i for i, r in self._records.items() if now >= r.expires_at]:
            del self._records[upload_id]

    def sweep(self) -> None:
        """Delete every expired file now (the store's other methods also do this on the way in)."""
        with self._lock:
            self._sweep()

    def start_sweeper(self, interval: float = 30.0) -> threading.Event:
        """Sweep every ``interval`` seconds on a daemon thread, so an expired file is deleted even while nobody uses
        Solwise. Set the returned event to stop. Started by the real servers only, never by ``create_app``."""
        stop = threading.Event()

        def loop() -> None:
            while not stop.wait(interval):
                self.sweep()

        threading.Thread(target=loop, name="held-upload-sweeper", daemon=True).start()
        return stop

    def hold(self, *, owner_id: str, business_id: str | None, business_label: str, filename: str,
             data: bytes, batch_id: str | None = None) -> HeldUpload:
        with self._lock:
            self._sweep()
            for upload_id in [i for i, r in self._records.items()
                              if r.owner_id == owner_id and (batch_id is None or r.batch_id != batch_id)]:
                del self._records[upload_id]  # a new upload replaces this owner's older ones (but not its own batch), before the cap check
            if len(self._records) >= self._max_held:
                raise HeldUploadsFull
            if sum(len(r.data) + len(r.workbook or b"") for r in self._records.values()) + len(data) > MAX_HELD_BYTES:
                raise HeldUploadsFull
            record = HeldUpload(
                upload_id=secrets.token_urlsafe(16), owner_id=owner_id, business_id=business_id,
                business_label=re.sub(r"\s+", " ", business_label or "").strip()[:MAX_DISPLAY_CHARS],
                filename=_display_name(filename), data=bytes(data), sha256=hashlib.sha256(data).hexdigest(),
                created_at=self._clock(), hold_seconds=self._hold_seconds, batch_id=batch_id,
            )
            self._records[record.upload_id] = record
            return record

    def get(self, owner_id: str, upload_id: str) -> HeldUpload | None:
        """The owner's held upload, or None when it is unknown, expired or another owner's."""
        with self._lock:
            self._sweep()
            record = self._records.get(upload_id)
            return record if record is not None and record.owner_id == owner_id else None

    def update(self, owner_id: str, upload_id: str, *, unit_scale: int | None, answers: Mapping[str, str],
               category_changes: Mapping[str, str]) -> HeldUpload | None:
        with self._lock:
            self._sweep()
            record = self._records.get(upload_id)
            if record is None or record.owner_id != owner_id:
                return None
            updated = replace(record, unit_scale=unit_scale, answers=_frozen(answers),
                              category_changes=_frozen(category_changes))
            self._records[upload_id] = updated
            return updated

    def update_fields(self, owner_id: str, upload_id: str, **changes: Any) -> HeldUpload | None:
        """Change the sales fields of the owner's held upload (M6). Unknown fields are a programming error."""
        unknown = set(changes) - SALES_FIELDS
        if unknown:
            raise ValueError(f"not a held-upload field: {sorted(unknown)}")
        with self._lock:
            self._sweep()
            record = self._records.get(upload_id)
            if record is None or record.owner_id != owner_id:
                return None
            updated = replace(record, **changes)
            self._records[upload_id] = updated
            return updated

    def switch_sheet(self, owner_id: str, upload_id: str, *, data: bytes, sheet_index: int, kind: str) -> HeldUpload | None:
        """M11: read another sheet of the held workbook. Everything decided about the old sheet is cleared."""
        with self._lock:
            self._sweep()
            record = self._records.get(upload_id)
            if record is None or record.owner_id != owner_id:
                return None
            updated = replace(record, data=bytes(data), sha256=hashlib.sha256(data).hexdigest(), sheet_index=sheet_index,
                              kind=kind, unit_scale=None, answers=MappingProxyType({}),
                              category_changes=MappingProxyType({}), sales_options=None, ai_suggestion=None, assumptions=(),
                              matching_source="layout", overlap_choice=None, notice=None)
            self._records[upload_id] = updated
            return updated

    def batch(self, owner_id: str, batch_id: str) -> list[HeldUpload]:
        """The owner's held files that came in together, oldest first. Another owner's batch is simply empty."""
        with self._lock:
            self._sweep()
            return sorted((r for r in self._records.values() if r.owner_id == owner_id and r.batch_id == batch_id),
                          key=lambda r: r.created_at)

    def pending(self, owner_id: str) -> list[HeldUpload]:
        """Everything this owner has waiting to be checked, oldest first. Another owner's files are never listed."""
        with self._lock:
            self._sweep()
            return sorted((r for r in self._records.values() if r.owner_id == owner_id), key=lambda r: r.created_at)

    def discard(self, owner_id: str, upload_id: str) -> bool:
        with self._lock:
            self._sweep()
            record = self._records.get(upload_id)
            if record is None or record.owner_id != owner_id:
                return False
            del self._records[upload_id]
            return True

    def remaining_seconds(self, record: HeldUpload) -> int:
        return max(0, int(record.expires_at - self._clock()))

    def __len__(self) -> int:
        with self._lock:
            self._sweep()
            return len(self._records)
