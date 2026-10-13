"""PDF upload: the "send this text?" page and the read action (design: .kiro/specs/solwise-pdf-upload/design.md).

A PDF is held as its masked text only. Nothing is sent to AI until the owner ticks the box on the check page. The AI proposes
rows, ``verify`` keeps only those found word for word at the place they cite, and the verified rows are rebuilt as a CSV that is
then checked by the existing P&L or balance sheet pipeline, exactly like an uploaded CSV."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from flask import g, make_response, redirect, render_template, url_for

from gambit.pdf_import import ai_read
from gambit.pdf_import.extract import PdfRefused, PdfText, extract
from gambit.pdf_import.grid import Source, build_balance, build_pl
from gambit.pdf_import.mask import mask
from gambit.pdf_import.verify import verify_rows
from gambit.research import groq

PREVIEW_CHARS = 12_000
KIND_NAMES = {"profit_and_loss": "profit and loss", "balance_sheet": "balance sheet"}


@dataclass(frozen=True)
class PdfHeld:
    """What the held upload remembers about its PDF: the masked text (never the PDF) and, once read, where each figure came from."""

    text: PdfText
    sources: tuple[Source, ...] = ()
    dropped: int = 0
    kind: str = ""


def prepare(raw: bytes) -> PdfText:
    """Extract and mask. Raises PdfRefused with a plain message."""
    return mask(extract(raw))


class PdfFlow:
    def __init__(self, *, held: Callable[[], Any], ledger: Callable[[], Any], client_factory: Callable[[], Any],
                 environ: Callable[[], Any], pricing: Any, limits: Any, ensure_csrf: Callable[[], str], balance: Any) -> None:
        self.held, self.ledger, self.client_factory, self.environ = held, ledger, client_factory, environ
        self.pricing, self.limits, self.ensure_csrf, self.balance = pricing, limits, ensure_csrf, balance

    def hold(self, owner_id: str, upload_id: str, text: PdfText) -> None:
        self.held().update_fields(owner_id, upload_id, kind="pdf", pdf=PdfHeld(text))

    def available(self) -> bool:
        return bool(groq.api_key_from(self.environ()))

    def render_check(self, record: Any, status: int = 200, error: str | None = None) -> Any:
        self.ensure_csrf()
        held = record.pdf
        preview = held.text.numbered()
        worst = self.pricing.cost_micro((len(ai_read.SYSTEM) + len(preview)) // 3 + 1500, ai_read.MAX_OUTPUT_TOKENS)
        html = render_template(
            "check_pdf.html", page="financials", record=record, pages=len(held.text.pages), chars=held.text.chars,
            preview=preview[:PREVIEW_CHARS], truncated=len(preview) > PREVIEW_CHARS, available=self.available(),
            credits=ai_read.CREDITS, max_cost=f"{worst / 1_000_000:.3f}", error=error,
            held_until=self.held().remaining_seconds(record))
        return make_response(html, status)

    def read(self, record: Any, consent: bool) -> Any:
        if not consent:
            return self.render_check(record, 400, "Tick the box to send this text to Groq, an AI provider. Nothing was sent.")
        key = groq.api_key_from(self.environ())
        factory = self.client_factory()
        client = factory(key) if key and factory is not None else (groq.GroqClient(key) if key else None)
        held: PdfHeld = record.pdf
        outcome = ai_read.read(held.text, owner_id=g.user.id, client=client, ledger=self.ledger(), pricing=self.pricing,
                               limits=self.limits)
        if outcome.state != "read":
            return self.render_check(record, 400 if outcome.state == "wrong_kind" else 200, outcome.message)
        kept, dropped = verify_rows(outcome.rows, held.text)
        if not any(row.amount for row in kept):
            return self.render_check(record, 422, "None of the figures the AI found could be confirmed in the PDF text, so "
                                                   "nothing was used. Upload a CSV or Excel file instead.")
        build = build_balance if outcome.kind == "balance_sheet" else build_pl
        data, sources = build(kept)
        new_kind = "balance" if outcome.kind == "balance_sheet" else "pl"
        self.held().switch_sheet(g.user.id, record.upload_id, data=data, sheet_index=0, kind=new_kind)
        self.held().update_fields(g.user.id, record.upload_id,
                                  pdf=PdfHeld(held.text, tuple(sources), len(dropped), outcome.kind))
        if new_kind == "balance":
            self.balance.hold_options(g.user.id, record.upload_id)
        return redirect(url_for("financial_check", upload_id=record.upload_id))
