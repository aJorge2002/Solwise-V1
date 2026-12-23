"""Sending accepted drafts (2026-11-21). Ported from the Outreach Agent engine's ``sending.py`` (commit 97e0b77).

Only drafts the user accepted are sent, only when the user presses Send, and never by a background worker. Each draft is
re-rendered and rechecked right before sending (suppression, already contacted, sender details, dashes). A draft is claimed
with ``BEGIN IMMEDIATE`` and a unique per recipient ``send_key`` before the provider call, so a double press sends once. A
timeout marks the draft uncertain: it is never retried silently; the user marks it sent or tries again.

Adapters: ``LocalOutbox`` (demo mode only: ``.eml`` files) and ``GmailAdapter`` (the user's own Gmail, live mode)."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate
from pathlib import Path
from typing import Any

from gambit.outreach.buyers import RunInputs
from gambit.outreach.checks import send_key, send_problems
from gambit.outreach.config import OutreachConfig
from gambit.outreach.pipeline import CLOSED, LABEL, stage_of
from gambit.outreach.render import Rendered, render
from gambit.outreach.store import OutreachStore


class ProviderTimeout(Exception):
    """The provider did not answer in time: the message may or may not have gone out."""


class ProviderRejected(Exception):
    """The provider refused the message: it did not go out."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def build_message(rendered: Rendered, from_addr: str, message_id: str, unsubscribe_url: str,
                  in_reply_to: str = "") -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((rendered.from_name, from_addr))
    msg["To"] = rendered.to
    if rendered.reply_to:
        msg["Reply-To"] = rendered.reply_to
    msg["Subject"] = rendered.subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = message_id
    if in_reply_to:   # 2026-11-26: a follow up joins the first email's thread
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(rendered.text, cte="7bit" if rendered.text.isascii() else "quoted-printable")
    return msg


class LocalOutbox:
    """Demo mode only: writes each message as an .eml file. Labelled 'saved to test outbox', never 'sent'."""

    name = "test_outbox"
    from_addr = "outbox@solwise.invalid"

    def __init__(self, outbox_dir: Path, owner_id: str) -> None:
        self.dir = Path(outbox_dir) / hashlib.sha256(owner_id.encode()).hexdigest()[:16]

    last_thread_id = ""

    def send(self, msg: EmailMessage, key: str, thread_id: str = "") -> str:
        path = self.dir / f"{key}.eml"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(bytes(msg))
            tmp.replace(path)
        return key


class GmailAdapter:
    """The signed in user's own Gmail (gmail.send), through the integrations service."""

    name = "gmail"

    def __init__(self, calendars: Any, owner_id: str, account: str) -> None:
        self._calendars, self._owner, self.from_addr = calendars, owner_id, account

    last_thread_id = ""

    def send(self, msg: EmailMessage, key: str, thread_id: str = "") -> str:
        from gambit.integrations.http import ProviderError
        raw = base64.urlsafe_b64encode(bytes(msg)).decode("ascii").rstrip("=")
        try:
            if hasattr(self._calendars, "send_gmail_thread"):   # 2026-11-26: keep the thread for follow ups
                message_id, self.last_thread_id = self._calendars.send_gmail_thread(self._owner, raw, thread_id)
                return message_id
            return self._calendars.send_gmail(self._owner, raw)
        except ProviderError as error:
            # Only a clear refusal means "not sent". A timeout, a network drop, an unreadable success or a server error
            # may have gone out: those become uncertain and are never retried silently.
            if error.code in ("timeout", "network", "malformed") or (error.status or 0) >= 500:
                raise ProviderTimeout(error.code) from None
            raise ProviderRejected(error.code) from None


def adapter_for(config: OutreachConfig, calendars: Any, owner_id: str) -> LocalOutbox | GmailAdapter | None:
    """Demo: the local outbox. Live: the owner's connected Gmail, or None (Send is refused until Gmail is connected)."""
    if config.demo:
        return LocalOutbox(config.outbox_dir, owner_id)
    if calendars is None or not calendars.offered("gmail"):
        return None
    conn = calendars.store().connection(owner_id, "gmail")
    if not conn or conn.get("status") != "ok":
        return None
    return GmailAdapter(calendars, owner_id, conn.get("account") or "")


@dataclass
class SendSummary:
    sent: int = 0
    held: int = 0
    uncertain: int = 0
    failed: int = 0


def send_accepted(owner: str, run_id: int, *, store: OutreachStore, adapter: Any, sender: dict[str, Any] | None,
                  audit_url: Callable[[dict[str, Any]], str] | None = None,
                  inputs: RunInputs, unsubscribe_url: Callable[[str], str], only: int | None = None) -> SendSummary:
    """Send this search's accepted emails; ``only``: just that lead's (2026-12-22). A lead marked Won or Not a fit is never
    emailed, even when its email was accepted first (audit, 2026-12-22: the stage was not checked)."""
    summary = SendSummary()
    for draft in store.drafts(owner, run_id):
        if draft["status"] != "accepted":
            continue
        prospect = store.prospect(owner, draft["prospect_id"])
        if prospect is None or (only is not None and prospect["id"] != only) or stage_of(prospect, draft) in CLOSED:
            continue
        url = unsubscribe_url(prospect["contact_email"] or "")
        rendered = render(sender or {}, inputs, prospect, draft["subject"], draft["body"], unsubscribe_url=url,
                          audit_url=audit_url(prospect) if audit_url else "")
        problems = send_problems(store, owner, prospect, sender, rendered)
        if problems:
            store.set_draft(owner, draft["id"], status="held", problems=problems)
            summary.held += 1
            continue
        key = send_key(owner, prospect["contact_email"])
        domain = adapter.from_addr.rsplit("@", 1)[-1] if "@" in adapter.from_addr else "solwise.invalid"
        try:   # built before the claim: a message that cannot be built never holds a send key
            msg = build_message(rendered, adapter.from_addr, f"<{key}@{domain}>", url)
        except (ValueError, TypeError):
            store.set_draft(owner, draft["id"], status="held", problems=["This email could not be built. Edit it and try again."])
            summary.held += 1
            continue
        if not store.claim_send(owner, draft["id"], key):
            continue
        try:
            message_id = adapter.send(msg, key)
        except ProviderRejected:
            store.finish_send(owner, draft["id"], status="failed")
            summary.failed += 1
            continue
        except Exception:   # ProviderTimeout or anything unexpected: it may have gone out, so never silently retried
            store.finish_send(owner, draft["id"], status="uncertain", provider=getattr(adapter, "name", ""))
            summary.uncertain += 1
            continue
        store.finish_send(owner, draft["id"], status="sent", message_id=message_id, provider=getattr(adapter, "name", ""))
        store.record_thread(owner, draft["id"], thread_id=str(getattr(adapter, "last_thread_id", "") or ""),
                            rfc_message_id=str(msg["Message-ID"]), from_addr=adapter.from_addr)
        summary.sent += 1
    return summary


def resolve_uncertain(owner: str, draft_id: int, outcome: str, *, store: OutreachStore) -> bool:
    """The user's answer for an uncertain send: 'sent' (it arrived, keep it) or 'retry' (it did not; accept it again)."""
    draft = store.draft(owner, draft_id)
    if draft is None or draft["status"] != "uncertain" or outcome not in ("sent", "retry"):
        return False
    store.finish_send(owner, draft_id, status="sent" if outcome == "sent" else "accepted")
    if outcome == "retry" and stage_of(store.prospect(owner, draft["prospect_id"]) or {}, None) in CLOSED:
        store.set_draft(owner, draft_id, status="proposed")   # closed meanwhile, so no longer accepted
    return True


def send_followup(owner: str, followup_id: int, *, store: OutreachStore, adapter: Any, sender: dict[str, Any] | None,
                  inputs: RunInputs, unsubscribe_url: Callable[[str], str]) -> str:
    """Send one due follow up as a reply in the first email's thread (2026-11-26). Only on the user's press; rechecked
    right before sending (unsubscribed, sender details, dashes). Returns sent | uncertain | failed | held: <why>."""
    from gambit.outreach.checks import send_problems as _problems
    due = {f["id"]: f for f in store.due_followups(owner, store._clock())}.get(followup_id)   # review 7: due now only
    if due is None:
        return "held: this follow up is not waiting any more"
    prospect = store.prospect(owner, due["prospect_id"]) or {}
    stage = stage_of(prospect, {"status": "sent"})
    if stage != "emailed":   # 2026-12-23: they replied, or the lead is closed
        return f"held: you moved this lead to {LABEL[stage]}"
    email = prospect.get("contact_email") or ""
    url = unsubscribe_url(email)
    subject = due["subject"] if due["subject"].lower().startswith("re:") else f"Re: {due['subject']}"
    rendered = render(sender or {}, inputs, prospect, subject[:120], due["text"], unsubscribe_url=url)
    problems = [p for p in _problems(store, owner, prospect, sender, rendered) if "already emailed" not in p]
    if problems:
        return "held: " + problems[0]
    if due.get("first_from") and due["first_from"].lower() != str(adapter.from_addr).lower():   # review 6
        return f"held: the first email went from {due['first_from']}; connect that Gmail to follow up"
    if not store.claim_followup(owner, followup_id):
        return "held: this follow up is not waiting any more"
    domain = adapter.from_addr.rsplit("@", 1)[-1] if "@" in adapter.from_addr else "solwise.invalid"
    first = due.get("rfc_message_id") or f"<{send_key(owner, email)}@{domain}>"
    key = hashlib.sha256(f"followup|{owner}|{due['draft_id']}|{due['step']}".encode()).hexdigest()[:32]
    msg = build_message(rendered, adapter.from_addr, f"<{key}@{domain}>", url, in_reply_to=first)
    try:
        adapter.send(msg, key, thread_id=str(due.get("thread_id") or ""))
    except ProviderRejected:
        store.finish_followup(owner, followup_id, "failed", "Gmail refused it")
        return "failed"
    except Exception:   # it may have gone out: never retried silently
        store.finish_followup(owner, followup_id, "uncertain", "Gmail did not answer in time")
        return "uncertain"
    store.finish_followup(owner, followup_id, "sent")
    return "sent"
