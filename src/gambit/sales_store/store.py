"""Owner-scoped SQLite store for sales uploads (M6, spec section 4.2). Standard library only.

Every read and write is scoped to ``owner_id``: another owner's id gives ``None``, an empty list or ``False``.
``secure_delete`` is on, so deleted names are overwritten in the file's freed pages (not a guarantee for copies in
journals, backups or the disk's remapped blocks). Every connection is closed after use."""

from __future__ import annotations

import os
import secrets
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from gambit.books.report import utc_now_text
from gambit.books_import.values import decimal_text
from gambit.db.connection import connect, default_db_path, resolve_db_path
from gambit.sales_import.contracts import SalesKind, SalesLine

SALES_DB_PATH_ENV_VAR = "GAMBIT_SALES_DB_PATH"
SCHEMA_VERSION = 3   # 2: sales_lines.product_cost; 3: sales_lines.shipping and order_total
MAX_UPLOADS_PER_OWNER = 50
_UPGRADE_1_TO_2 = "ALTER TABLE sales_lines ADD COLUMN product_cost TEXT; PRAGMA user_version = 2;"
_UPGRADE_2_TO_3 = ("ALTER TABLE sales_lines ADD COLUMN shipping TEXT; ALTER TABLE sales_lines ADD COLUMN order_total TEXT; "
                   "PRAGMA user_version = 3;")
_SCHEMA = Path(__file__).with_name("schema_v1.sql").read_text(encoding="utf-8")


class SalesStoreError(Exception):
    pass


class UploadLimitReached(SalesStoreError):
    pass


@dataclass(frozen=True, slots=True)
class SavedUpload:
    upload_id: str
    owner_id: str
    business_ref: str | None
    kind: SalesKind
    layout: str | None
    layout_label: str | None
    matching_source: str
    source_sha256: str
    matching_json: str
    date_from: date
    date_to: date
    rows_read: int
    rows_left_out: int
    created_at: str


@dataclass(frozen=True, slots=True)
class StoredLine:
    source_row: int
    amount: Decimal
    sale_date: date | None
    period_start: date | None
    period_end: date | None
    gross_amount: Decimal | None
    discount: Decimal | None
    tax: Decimal | None
    tip: Decimal | None
    refund: bool
    quantity: Decimal | None
    unit_price: Decimal | None
    item: str | None
    item_category: str | None
    order_id: str | None
    channel: str | None
    location: str | None
    customer_code: int | None
    customer_name: str | None
    product_cost: Decimal | None = None
    shipping: Decimal | None = None
    order_total: Decimal | None = None


def _d(text: str | None) -> Decimal | None:
    return Decimal(text) if text is not None else None


def _text(value: Decimal | None) -> str | None:
    return decimal_text(value) if value is not None else None


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def _upload(row: sqlite3.Row) -> SavedUpload:
    return SavedUpload(row["upload_id"], row["owner_id"], row["business_ref"], SalesKind(row["kind"]), row["layout"],
                       row["layout_label"], row["matching_source"], row["source_sha256"], row["matching_json"],
                       date.fromisoformat(row["date_from"]), date.fromisoformat(row["date_to"]), row["rows_read"],
                       row["rows_left_out"], row["created_at"])


class SalesStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text):
        chosen = path or os.environ.get(SALES_DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name("sales.db"))
        self._clock = clock
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            if version == 0 and tables == 0:
                conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA + "\n" + _UPGRADE_1_TO_2 + "\n" + _UPGRADE_2_TO_3 + "\nCOMMIT;")
            elif version in (1, 2):   # in place: saved lines stay as they were, the new columns start empty
                steps = (_UPGRADE_1_TO_2, _UPGRADE_2_TO_3) if version == 1 else (_UPGRADE_2_TO_3,)
                conn.executescript("BEGIN IMMEDIATE;\n" + "\n".join(steps) + "\nCOMMIT;")
            elif version != SCHEMA_VERSION:
                raise SalesStoreError(f"This file is not a Solwise sales database (version {version}). It was not changed.")

    def _open(self) -> sqlite3.Connection:
        conn = connect(self.path)   # row_factory = sqlite3.Row and foreign_keys = ON
        try:
            conn.isolation_level = None   # transactions are explicit below
            conn.execute("PRAGMA secure_delete = ON")
            if conn.execute("PRAGMA secure_delete").fetchone()[0] != 1:
                raise SalesStoreError("SQLite did not enable secure_delete.")
        except BaseException:
            conn.close()
            raise
        return conn

    def _customer(self, conn: sqlite3.Connection, owner_id: str, business_ref: str | None, name: str) -> int:
        row = conn.execute("SELECT customer_id FROM customers WHERE owner_id = ? AND business_ref IS ? AND display_name = ?",
                           (owner_id, business_ref, name)).fetchone()
        if row:
            return row["customer_id"]
        code = conn.execute("SELECT COALESCE(MAX(code), 0) + 1 FROM customers WHERE owner_id = ? AND business_ref IS ?",
                            (owner_id, business_ref)).fetchone()[0]
        return conn.execute("INSERT INTO customers (owner_id, business_ref, code, display_name) VALUES (?, ?, ?, ?)",
                            (owner_id, business_ref, code, name)).lastrowid

    def save_upload(self, owner_id: str, business_ref: str | None, *, kind: SalesKind, layout: str | None,
                    layout_label: str | None, matching_source: str, source_sha256: str, matching_json: str,
                    rows_left_out: int, lines: Sequence[SalesLine], replace_upload_id: str | None = None) -> str:
        if not owner_id or not lines:
            raise SalesStoreError("An upload needs an owner and at least one line.")
        days = [d for l in lines for d in (l.sale_date, l.period_start, l.period_end) if d]
        if not days:
            raise SalesStoreError("An upload needs at least one date.")
        upload_id = secrets.token_urlsafe(16)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                count = conn.execute("SELECT COUNT(*) FROM sales_uploads WHERE owner_id = ? AND upload_id IS NOT ?",
                                     (owner_id, replace_upload_id)).fetchone()[0]
                if count >= MAX_UPLOADS_PER_OWNER:
                    raise UploadLimitReached(
                        f"You have {MAX_UPLOADS_PER_OWNER} saved sales uploads. Delete one to add another.")
                conn.execute(
                    "INSERT INTO sales_uploads (upload_id, owner_id, business_ref, kind, layout, layout_label, "
                    "matching_source, source_sha256, matching_json, date_from, date_to, rows_read, rows_left_out, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (upload_id, owner_id, business_ref, str(kind), layout, layout_label, matching_source, source_sha256,
                     matching_json, min(days).isoformat(), max(days).isoformat(), len({l.source_row for l in lines}), rows_left_out,
                     self._clock()))
                for number, l in enumerate(lines, 1):
                    customer = self._customer(conn, owner_id, business_ref, l.customer_name) if l.customer_name else None
                    conn.execute(
                        "INSERT INTO sales_lines (upload_id, line_no, source_row, sale_date, period_start, period_end, "
                        "amount, gross_amount, discount, tax, tip, refund, quantity, unit_price, item, item_category, "
                        "order_id, channel, location, customer_id, product_cost, shipping, order_total) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (upload_id, number, l.source_row,
                         *(d.isoformat() if d else None for d in (l.sale_date, l.period_start, l.period_end)),
                         decimal_text(l.amount), *(_text(v) for v in (l.gross_amount, l.discount, l.tax, l.tip)),
                         int(l.refund), _text(l.quantity), _text(l.unit_price),
                         l.item, l.item_category, l.order_id, l.channel, l.location, customer, _text(l.product_cost),
                         _text(l.shipping), _text(l.order_total)))
                # The earlier upload goes after the new lines are in, so a returning customer keeps their code.
                if replace_upload_id:
                    self._delete(conn, owner_id, replace_upload_id)
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return upload_id

    def find_duplicate(self, owner_id: str, business_ref: str | None, source_sha256: str, kind: SalesKind,
                       matching_json: str) -> str | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT upload_id FROM sales_uploads WHERE owner_id = ? AND business_ref IS ? AND "
                               "source_sha256 = ? AND kind = ? AND matching_json = ?",
                               (owner_id, business_ref, source_sha256, str(kind), matching_json)).fetchone()
        return row["upload_id"] if row else None

    def overlapping(self, owner_id: str, business_ref: str | None, date_from: date, date_to: date) -> list[SavedUpload]:
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT * FROM sales_uploads WHERE owner_id = ? AND business_ref IS ? AND "
                                "date_from <= ? AND date_to >= ? ORDER BY created_at, upload_id",
                                (owner_id, business_ref, date_to.isoformat(), date_from.isoformat())).fetchall()
        return [_upload(r) for r in rows]

    def get_upload(self, owner_id: str, upload_id: str) -> SavedUpload | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM sales_uploads WHERE owner_id = ? AND upload_id = ?",
                               (owner_id, upload_id)).fetchone()
        return _upload(row) if row else None

    def list_uploads(self, owner_id: str) -> list[SavedUpload]:
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT * FROM sales_uploads WHERE owner_id = ? ORDER BY created_at DESC, upload_id",
                                (owner_id,)).fetchall()
        return [_upload(r) for r in rows]

    def lines(self, owner_id: str, upload_id: str) -> list[StoredLine]:
        with closing(self._open()) as conn:
            rows = conn.execute(
                "SELECT l.*, c.code, c.display_name FROM sales_lines l JOIN sales_uploads u USING (upload_id) "
                "LEFT JOIN customers c ON c.customer_id = l.customer_id WHERE u.owner_id = ? AND l.upload_id = ? "
                "ORDER BY l.line_no", (owner_id, upload_id)).fetchall()
        return [StoredLine(r["source_row"], Decimal(r["amount"]), _day(r["sale_date"]), _day(r["period_start"]),
                           _day(r["period_end"]), _d(r["gross_amount"]), _d(r["discount"]), _d(r["tax"]), _d(r["tip"]),
                           bool(r["refund"]), _d(r["quantity"]), _d(r["unit_price"]), r["item"], r["item_category"],
                           r["order_id"], r["channel"], r["location"], r["code"], r["display_name"], _d(r["product_cost"]), _d(r["shipping"]), _d(r["order_total"]))
                for r in rows]

    @staticmethod
    def _delete(conn: sqlite3.Connection, owner_id: str, upload_id: str) -> bool:
        owned = conn.execute("SELECT business_ref FROM sales_uploads WHERE owner_id = ? AND upload_id = ?",
                             (owner_id, upload_id)).fetchone()
        if not owned:
            return False
        conn.execute("DELETE FROM sales_uploads WHERE upload_id = ?", (upload_id,))   # lines go by ON DELETE CASCADE
        conn.execute("DELETE FROM customers WHERE owner_id = ? AND business_ref IS ? AND customer_id NOT IN "
                     "(SELECT DISTINCT customer_id FROM sales_lines WHERE customer_id IS NOT NULL)",
                     (owner_id, owned["business_ref"]))
        return True

    def delete_upload(self, owner_id: str, upload_id: str) -> bool:
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                done = self._delete(conn, owner_id, upload_id)
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return done

    def delete_customer_names(self, owner_id: str, business_ref: str | None) -> int:
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                changed = conn.execute("UPDATE customers SET display_name = NULL WHERE owner_id = ? AND "
                                       "business_ref IS ? AND display_name IS NOT NULL", (owner_id, business_ref)).rowcount
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")   # no-op in the default rollback-journal mode
        return changed
