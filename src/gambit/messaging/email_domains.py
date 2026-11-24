"""A client's sending domain in Amazon SES: create the identity, list the DNS records to add, check verification."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import Principal
from gambit.messaging.numbers import require

_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_LOCAL = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,40}$")
DOMAIN_IN_USE = "That domain cannot be added here. Check the spelling, or ask Solwise support if the domain is yours."


def records_for(domain: str, tokens: list[str]) -> list[dict[str, str]]:
    records = [{"type": "CNAME", "name": f"{t}._domainkey.{domain}", "value": f"{t}.dkim.amazonses.com"} for t in tokens]
    records += [{"type": "MX", "name": f"mail.{domain}", "value": "10 feedback-smtp.us-west-2.amazonses.com"},
                {"type": "TXT", "name": f"mail.{domain}", "value": "v=spf1 include:amazonses.com ~all"},
                {"type": "TXT", "name": f"_dmarc.{domain}", "value": "v=DMARC1; p=none;",
                 "note": "Only if the domain has no DMARC record yet."}]
    return records


def add(rt: Any, actor: Actor, agency_id: int, client_id: int, domain: str, from_name: str,
        local_part: str = "hello") -> list[dict[str, str]]:
    require(rt, actor, agency_id, client_id)
    domain = (domain or "").strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").strip("/")
    local = (local_part or "hello").strip().lower()
    if not _DOMAIN.match(domain):
        raise Invalid("Type the domain only, like valleyplumbing.com.")
    if not _LOCAL.match(local):
        raise Invalid("The address before the @ can use letters, numbers, dots and dashes.")
    with rt.crm._reading() as conn:   # refused before Amazon is asked; the words never say who else has it
        if conn.execute("SELECT 1 FROM email_domains WHERE domain = ? AND client_id <> ?", (domain, client_id)).fetchone():
            raise Invalid(DOMAIN_IN_USE)
    aws = rt.providers(agency_id, client_id).aws
    made = aws.create_identity(domain)
    aws.put_mail_from(domain, f"mail.{domain}")
    records = records_for(domain, list(made.get("DkimAttributes", {}).get("Tokens", [])))

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        conn.execute("DELETE FROM email_domains WHERE client_id = ?", (client_id,))
        try:
            conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, from_name, local_part, dns_records, "
                         "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (agency_id, client_id, domain, (from_name or "").strip()[:80], local, json.dumps(records),
                          rt.msg.now()))
        except sqlite3.IntegrityError:
            raise Invalid(DOMAIN_IN_USE) from None
        rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                    action="messaging.setup", target_type="email_domain", target_id=None, summary=f"Email domain {domain}")
    rt.crm._run(actor, agency_id, "messaging.setup", client_id=client_id, apply=go)
    return records


def check(rt: Any, actor: Actor, agency_id: int, client_id: int) -> str:
    require(rt, actor, agency_id, client_id)
    with rt.crm._reading() as conn:
        row = conn.execute("SELECT domain FROM email_domains WHERE client_id = ?", (client_id,)).fetchone()
    if row is None:
        raise NotFound()
    reply = rt.providers(agency_id, client_id).aws.get_identity(row["domain"])
    status = "verified" if reply.get("VerifiedForSendingStatus") else (
        "failed" if str(reply.get("DkimAttributes", {}).get("Status", "")).upper() == "FAILED" else "pending")
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE email_domains SET status = ?, last_checked = ?, verified_at = CASE WHEN ? = 'verified' AND "
                     "verified_at = '' THEN ? ELSE verified_at END WHERE client_id = ?",
                     (status, rt.msg.now(), status, rt.msg.now(), client_id))
    return status
