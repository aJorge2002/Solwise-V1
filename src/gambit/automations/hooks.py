"""Connect other apps (2026-11-24, easier automations part E; the N8N part).

In: an automation whose trigger is "Another app sends it" has one secret address ``/hooks/automation/<token>``. Only the
token's SHA-256 is kept (a lookup by hash, so no timing compare on the secret); the full address is shown once, when an
owner or admin makes it, and making a new one replaces the old. A POST with an email or a phone finds or makes the
contact in that client (consent stays unknown, source "webhook") and starts that automation only.

Out: the "Send to another app" step only adds a row to ``webhook_deliveries`` inside the run's transaction. The
messaging worker calls ``deliver_due``, which looks the host up, refuses private, local and reserved addresses, connects
to the address it checked, POSTs the JSON signed with ``X-Solwise-Signature: sha256=<hmac>`` (a key per automation,
derived from the server secret), never follows a redirect, and tries 3 times (then 1 minute, then 10 minutes later).
The opener and the resolver are injected, so tests never touch the network. Neither the token nor a reply's text is
ever logged."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import sqlite3
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from gambit.automations import workflows
from gambit.capture.booking import _naive, match_or_create_contact
from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import CrmService, Principal
from gambit.research.safe_fetch import is_public_ip, system_resolver

SECRET_VAR = "GAMBIT_WEBHOOK_SIGNING_SECRET"
KEY_VAR = "GAMBIT_INTEGRATIONS_KEY"
SIGNATURE_HEADER = "X-Solwise-Signature"
USER_AGENT = "Solwise/1.0 (automations)"
MAX_URL = 500
MAX_BODY = 20 * 1024
PER_MINUTE = 60
TIMEOUT = 10
TRIES = 3
WAITS = (60, 600)   # after the first and the second failed try
BATCH = 20
BAD_URL = ("The other app's address starts with https:// and is a public web address, 500 characters at most, "
           "with no login in it and no local or private address.")
Opener = Callable[[str, str, bytes, Mapping[str, str], float], int]
Resolver = Callable[[str, int], list[str]]


def token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8", "replace")).hexdigest()


# ------------------------------------------------------------------ the "Send to another app" address
def check_app_url(url: str) -> str:
    """The address, trimmed, when it may be saved; else Invalid. DNS is checked only when sending."""
    url = (url or "").strip()
    if not url or len(url) > MAX_URL or any(ch.isspace() for ch in url):
        raise Invalid(BAD_URL)
    try:
        parts = urlsplit(url)
        _port = parts.port
        host = (parts.hostname or "").rstrip(".").lower()
        host.encode("idna")
    except (ValueError, UnicodeError):
        raise Invalid(BAD_URL) from None
    if parts.scheme != "https" or not host or "@" in parts.netloc:
        raise Invalid(BAD_URL)
    if host == "localhost" or host.endswith(".localhost"):
        raise Invalid(BAD_URL)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return url
    if not is_public_ip(host):
        raise Invalid(BAD_URL)
    return url


# ------------------------------------------------------------------ signing
def server_secret(environ: Mapping[str, str]) -> bytes | None:
    """GAMBIT_WEBHOOK_SIGNING_SECRET, else one derived from GAMBIT_INTEGRATIONS_KEY; None when neither is set."""
    own = str(environ.get(SECRET_VAR) or "").strip()
    if own:
        return own.encode()
    key = str(environ.get(KEY_VAR) or "").strip()
    if key:
        return hmac.new(key.encode(), b"solwise automation webhook signing", hashlib.sha256).digest()
    return None


def key_from_root(root: bytes | None, workflow_id: int) -> str | None:
    """The signing key of one automation (shown to its owners so the other app can check the header)."""
    if not root:
        return None
    return hmac.new(root, f"automation:{int(workflow_id)}".encode(), hashlib.sha256).hexdigest()


def signing_key(workflow_id: int, environ: Mapping[str, str] | None = None) -> str | None:
    return key_from_root(server_secret(os.environ if environ is None else environ), workflow_id)


def sign(body: bytes, key: str) -> str:
    return "sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ the secret address (in)
def new_address(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_id: int) -> str:
    """A new secret token for this automation (owners and admins); the old one stops working. Returns the token,
    which is never stored."""
    token = secrets.token_urlsafe(32)

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        workflows._require_manage(p)
        crm._client(conn, p, client_id)
        wf = conn.execute("SELECT trigger FROM workflows WHERE id = ? AND client_id = ?", (workflow_id, client_id)).fetchone()
        if wf is None:
            raise NotFound()
        if wf["trigger"] != "webhook":
            raise Invalid("Only an automation another app starts has an address. Set Starts when to "
                          f"{workflows.TRIGGERS['webhook']} and save first.")
        conn.execute("INSERT INTO workflow_hooks (workflow_id, client_id, agency_id, token_hash, created_at) VALUES "
                     "(?, ?, ?, ?, ?) ON CONFLICT(workflow_id) DO UPDATE SET token_hash = excluded.token_hash, "
                     "created_at = excluded.created_at, last_used_at = ''",
                     (workflow_id, client_id, agency_id, token_hash(token), crm._now()))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="workflow.manage",
                 target_type="workflow", target_id=workflow_id, summary="New address for other apps")
    crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go)
    return token


def address_info(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_id: int) -> dict[str, Any] | None:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any] | None:
        row = conn.execute("SELECT created_at, last_used_at FROM workflow_hooks WHERE workflow_id = ? AND client_id = ?",
                           (workflow_id, client_id)).fetchone()
        return dict(row) if row else None
    return crm._read(actor, agency_id, go, client_id=client_id)


def _field(data: Mapping[str, Any], key: str, limit: int) -> str:
    value = data.get(key)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value if value is not None else "").strip()[:limit]


def receive(crm: CrmService, token: str, data: Mapping[str, Any]) -> bool:
    """Another app sent a contact: find or make it and start the automation. NotFound for an unknown address, an
    automation that is off or no longer started by another app, an archived client or a suspended agency; Invalid
    without an email or a phone. True when a run started (False: the contact is already in it)."""
    digest = token_hash(token)
    with crm._reading() as conn:
        row = conn.execute("SELECT h.workflow_id, h.client_id, h.agency_id FROM workflow_hooks h JOIN workflows w ON "
                           "w.id = h.workflow_id JOIN client_accounts c ON c.id = h.client_id WHERE h.token_hash = ? AND "
                           "w.active = 1 AND w.trigger = 'webhook' AND c.archived_at = ''", (digest,)).fetchone()
    if row is None or not crm.agency_active(row["agency_id"]):
        raise NotFound()
    email, phone = _field(data, "email", 200), _field(data, "phone", 40)
    first, last = _field(data, "first_name", 100), _field(data, "last_name", 100)
    if email and not normalize.email(email):
        raise Invalid("That email does not look right.")
    if not (email or phone):
        raise Invalid("Send an email or a phone number.")
    with crm.transaction() as conn:
        wf = conn.execute("SELECT * FROM workflows WHERE id = ? AND active = 1 AND trigger = 'webhook'",
                          (row["workflow_id"],)).fetchone()
        if wf is None:
            raise NotFound()
        contact, _textable = match_or_create_contact(crm, conn, row["agency_id"], row["client_id"], name="", email=email,
                                                     phone=phone, source="webhook")
        if first or last:   # names fill a contact that has none; a known contact's name is never changed
            conn.execute("UPDATE contacts SET first_name = ?, last_name = ?, updated_at = ? WHERE id = ? AND first_name = '' "
                         "AND last_name = '' AND company = ''", (first, last, crm._now(), contact))
        conn.execute("UPDATE workflow_hooks SET last_used_at = ? WHERE token_hash = ?", (crm._now(), digest))
        return workflows._enter(conn, wf, contact, workflows._now(crm))


# ------------------------------------------------------------------ sending (out)
def queue_delivery(conn: sqlite3.Connection, run: sqlite3.Row, step: Mapping[str, Any], *, automation: str, now: str) -> int:
    """Called by the engine inside the run's transaction: one row, no network."""
    contact = conn.execute("SELECT first_name, last_name, email, phone FROM contacts WHERE id = ?",
                           (run["contact_id"],)).fetchone()
    client = conn.execute("SELECT name FROM client_accounts WHERE id = ?", (run["client_id"],)).fetchone()
    payload = {"event": "automation.step", "automation": automation, "client": client["name"] if client else "",
               "run_id": run["id"], "queued_at": now + "Z",
               "contact": {k: (contact[k] if contact else "") or "" for k in ("first_name", "last_name", "email", "phone")}}
    return int(conn.execute("INSERT INTO webhook_deliveries (agency_id, client_id, workflow_id, run_id, url, payload, next_at, "
                            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (run["agency_id"], run["client_id"], run["workflow_id"], run["id"], step["url"],
                             json.dumps(payload), now, now)).lastrowid)


def https_opener(url: str, ip: str, body: bytes, headers: Mapping[str, str], timeout: float) -> int:
    """One POST to ``ip`` (already checked), TLS checked against the real host name; never follows a redirect.
    Returns the status; the reply's text is read (a little) and dropped."""
    from gambit.research.safe_fetch import _PinnedHTTPSConnection
    parts = urlsplit(url)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    connection = _PinnedHTTPSConnection(parts.hostname or "", parts.port or 443, ip, timeout)
    try:
        connection.request("POST", target, body=body, headers=dict(headers))
        reply = connection.getresponse()
        reply.read(65536)
        return int(reply.status)
    finally:
        connection.close()


def _stamp(moment: Any) -> str:
    return moment.replace(microsecond=0).isoformat()


def deliver_due(crm: CrmService, *, opener: Opener | None, now: Any, resolver: Resolver | None = None,
                environ: Mapping[str, str] | None = None, limit: int = BATCH) -> int:
    """Send the due rows; returns how many were tried. ``opener`` None (demo messaging) sends nothing: the rows fail
    with a note. A suspended agency's rows wait."""
    at = _naive(now if isinstance(now, str) else now.isoformat())
    stamp = _stamp(at)
    with crm._reading() as conn:
        rows = conn.execute("SELECT * FROM webhook_deliveries WHERE status = 'queued' AND next_at <= ? ORDER BY next_at, id",
                            (stamp,)).fetchall()
    active: dict[int, bool] = {}
    due = [r for r in rows if active.setdefault(r["agency_id"], crm.agency_active(r["agency_id"]))][:limit]
    root = server_secret(os.environ if environ is None else environ)
    for row in due:
        outcome, error = _attempt(row, opener, resolver or system_resolver, root, stamp)
        tries = row["tries"] + (0 if outcome == "skipped" else 1)
        if outcome == "sent":
            values = ("sent", tries, row["next_at"], "", stamp)
        elif outcome == "retry" and tries < TRIES:
            values = ("queued", tries, _stamp(at + timedelta(seconds=WAITS[tries - 1])), error[:120], "")
        else:
            values = ("failed", tries, row["next_at"], error[:120], "")
        with crm.transaction() as conn:
            conn.execute("UPDATE webhook_deliveries SET status = ?, tries = ?, next_at = ?, last_error = ?, sent_at = ? "
                         "WHERE id = ? AND status = 'queued'", (*values, row["id"]))
    return len(due)


def _attempt(row: sqlite3.Row, opener: Opener | None, resolver: Resolver, root: bytes | None,
             stamp: str) -> tuple[str, str]:
    """("sent" | "retry" | "failed" | "skipped", short error in Solwise's own words)."""
    if opener is None:
        return "skipped", "not sent: messaging is in demo mode, so nothing leaves this server"
    key = key_from_root(root, row["workflow_id"])
    if key is None:
        return "skipped", "not sent: no signing secret is set on this server"
    try:
        url = check_app_url(row["url"])
    except Invalid:
        return "failed", "refused: the address is not allowed"
    parts = urlsplit(url)
    try:
        addresses = [str(a) for a in resolver(parts.hostname or "", parts.port or 443)]
    except (OSError, UnicodeError, ValueError):
        return "retry", "the address could not be looked up"
    if not addresses:
        return "failed", "refused: no public address was found for that host"
    if not all(is_public_ip(a) for a in addresses):
        return "failed", "refused: that host has a private, local or reserved address"
    payload = json.loads(row["payload"] or "{}")
    payload.update({"delivery_id": row["id"], "sent_at": stamp + "Z"})
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT, SIGNATURE_HEADER: sign(body, key)}
    try:
        status = int(opener(url, addresses[0], body, headers, TIMEOUT))
    except TimeoutError:
        return "retry", "the app did not answer in time"
    except Exception:   # noqa: BLE001 - connection, TLS or protocol trouble; its text is never kept (it can echo the URL)
        return "retry", "the connection to the app failed"
    if 200 <= status < 300:
        return "sent", ""
    if 300 <= status < 400:
        return "retry", f"the app answered with a redirect ({status}); redirects are not followed"
    return "retry", f"the app answered {status}"
