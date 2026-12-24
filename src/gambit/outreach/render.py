"""Render the exact final email (2026-11-21): greeting, body, signature, postal address, advertising line and opt out.
The same function is used for review, the send checks and sending. Ported from the Outreach Agent engine (commit 97e0b77);
the advertising line names the user's service and the opt out is a reply or a link."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gambit.outreach.buyers import RunInputs
from gambit.outreach.textrules import has_dash, service_name


@dataclass
class Rendered:
    subject: str
    text: str
    from_name: str
    reply_to: str
    to: str
    identity_dash_fields: list[str] = field(default_factory=list)


def _alt(sender: dict[str, Any], value: str) -> str:
    return (sender.get("alternatives") or {}).get(value, value)


def greeting(contact_name: str | None) -> str:
    first = (contact_name or "").split(" ")[0].strip()
    if not first or has_dash(first) or not first[:1].isalpha():
        return "Hello,"   # a natural rewrite; the person's name is never altered
    return f"Hi {first},"


def render(sender: dict[str, Any], inputs: RunInputs, prospect: dict[str, Any], subject: str, body: str, *,
           unsubscribe_url: str, audit_url: str = "") -> Rendered:
    business = _alt(sender, sender.get("business_name", ""))
    name = _alt(sender, sender.get("sender_name", ""))
    address = _alt(sender, sender.get("postal_address", ""))
    service = _alt(sender, inputs.service)
    dash_fields = [label for label, value in (("business name", business), ("sender name", name), ("postal address", address),
                                               ("service", service)) if has_dash(value)]
    org = str(prospect.get("organization") or "")
    who = org if org and not has_dash(org) else "your business"   # review I1: a dashed name never reaches the footer
    found = [f"What we found about {who}: {audit_url}", ""] if audit_url else []   # value lift
    parts = [greeting(prospect.get("contact_name")), "", body.strip(), "", *found, name, business, address, "",
             f"This email is an advertisement from {business} about {service_name(service) or 'what we offer'}.",
             f"To stop receiving email from {business}, reply unsubscribe or use this link: {unsubscribe_url}"]
    return Rendered(subject=subject.strip(), text="\n".join(p for p in parts if p is not None).strip() + "\n", from_name=name,
                    reply_to=sender.get("reply_to") or "", to=prospect.get("contact_email") or "",
                    identity_dash_fields=dash_fields)
