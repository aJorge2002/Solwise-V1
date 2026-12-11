"""The agency's shared sending domain (2026-12-07, like GoHighLevel's shared mail domain): a client with no verified
domain of its own sends from it right away. Set up once per agency with ``python -m gambit.crm.admin shared-domain``."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from gambit.crm.errors import Invalid, NotFound
from gambit.messaging.email_domains import _DOMAIN, records_for

_NOT_SLUG = re.compile(r"[^a-z0-9]+")
SLUG_MAX = 30


def local_part(client_name: str, client_id: int) -> str:
    """The client's address before the @ on the shared domain: a slug of its name and its id (unique per client)."""
    plain = unicodedata.normalize("NFKD", client_name or "").encode("ascii", "ignore").decode().lower()
    slug = _NOT_SLUG.sub("-", plain).strip("-")[:SLUG_MAX].strip("-") or "client"
    return f"{slug}-{client_id}"


def setup(aws: Any, crm: Any, agency_id: int, domain: str) -> list[dict[str, str]]:
    """Create the shared domain's SES identity (with its MAIL FROM) and store it as pending. Returns the DNS records."""
    domain = (domain or "").strip().lower()
    if not _DOMAIN.match(domain):
        raise Invalid("Type the domain only, like send.solwise.org.")
    with crm._reading() as conn:   # never the agency's main domain (the spec's first anti-goal)
        main = conn.execute("SELECT sender_domain, sender_email FROM agency_messaging WHERE agency_id = ?",
                            (agency_id,)).fetchone()
    if main is not None and domain in {main["sender_domain"].strip().lower(),
                                       main["sender_email"].strip().lower().rpartition("@")[2]}:
        raise Invalid("Use a subdomain (like send.solwise.org), not the agency's main domain.")
    made = aws.create_identity(domain)
    aws.put_mail_from(domain, f"mail.{domain}")
    records = records_for(domain, list(made.get("DkimAttributes", {}).get("Tokens", [])))
    now = crm._now()
    with crm.transaction() as conn:
        conn.execute("INSERT INTO agency_messaging (agency_id, updated_at) VALUES (?, ?) ON CONFLICT(agency_id) DO NOTHING",
                     (agency_id, now))
        conn.execute("UPDATE agency_messaging SET shared_domain = ?, shared_status = 'pending', shared_records = ?, "
                     "updated_at = ? WHERE agency_id = ?", (domain, json.dumps(records), now, agency_id))
    return records


def check(aws: Any, crm: Any, agency_id: int) -> str:
    """Ask SES whether the shared domain is verified; store and return 'verified', 'failed' or 'pending'."""
    with crm._reading() as conn:
        row = conn.execute("SELECT shared_domain FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is None or not row["shared_domain"]:
        raise NotFound()
    reply = aws.get_identity(row["shared_domain"])
    status = "verified" if reply.get("VerifiedForSendingStatus") else (
        "failed" if str(reply.get("DkimAttributes", {}).get("Status", "")).upper() == "FAILED" else "pending")
    with crm.transaction() as conn:
        conn.execute("UPDATE agency_messaging SET shared_status = ?, updated_at = ? WHERE agency_id = ?",
                     (status, crm._now(), agency_id))
    return status


def turn_off(crm: Any, agency_id: int) -> None:
    """Stop shared sending for the agency at once (status 'off'); setting it up again turns it back on."""
    with crm.transaction() as conn:
        done = conn.execute("UPDATE agency_messaging SET shared_status = 'off', updated_at = ? WHERE agency_id = ? AND "
                            "shared_domain <> ''", (crm._now(), agency_id)).rowcount
    if not done:
        raise NotFound()
