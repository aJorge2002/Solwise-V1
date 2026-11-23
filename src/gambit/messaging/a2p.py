"""Texting registration (A2P 10DLC) for one client: Standard brand (with an EIN) or Sole Proprietor (no EIN; the owner
answers Twilio's text on their cell). Solwise creates the messaging service, the Trust Hub profiles and the brand; the
campaign is created once the brand is approved; ``refresh`` follows the status. The details (with the EIN) are stored
sealed. Owner and admin only."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.crm.service import Principal
from gambit.messaging.numbers import add_usage, ensure_subaccount, require

USE_CASE = "CUSTOMER_CARE"
REGISTRATION_MICRO = 19_410_000   # one time: brand registration about $4.41 + campaign vetting $15 (Twilio, 2026; estimate)
COMMON = ("street", "city", "region", "postal_code", "sample_1", "sample_2", "opt_in")
NEEDED = {"standard": ("legal_name", "ein", "business_type", "website", "contact_name", "contact_email", "contact_phone"),
          "sole_proprietor": ("first_name", "last_name", "mobile", "email")}
BRAND_STATES = {"PENDING": "in_review", "IN_REVIEW": "in_review", "APPROVED": "approved", "FAILED": "rejected",
                "SUSPENDED": "rejected"}


def _clean(form: dict[str, Any]) -> dict[str, str]:
    kind = str(form.get("kind", ""))
    if kind not in NEEDED:
        raise Invalid("Pick whether the business has an EIN.")
    data = {k: str(form.get(k, "") or "").strip() for k in (*COMMON, *NEEDED[kind])}
    missing = [k.replace("_", " ") for k, v in data.items() if not v]
    if missing:
        raise Invalid("Fill in: " + ", ".join(missing) + ".")
    if kind == "standard":
        ein = re.sub(r"\D", "", data["ein"])
        if len(ein) != 9:
            raise Invalid("An EIN has 9 digits, like 12-3456789.")
        data["ein"] = ein
    phone_key = "contact_phone" if kind == "standard" else "mobile"
    number, ok = normalize.phone(data[phone_key])
    if not ok:
        raise Invalid("Use a US mobile number.")
    data[phone_key] = number
    for sample in ("sample_1", "sample_2"):
        if "STOP" not in data[sample].upper():
            raise Invalid('Each sample message must say how to opt out, like "Reply STOP to opt out."')
    data["kind"] = kind
    return data


def submit(rt: Any, actor: Actor, agency_id: int, client_id: int, form: dict[str, Any]) -> None:
    require(rt, actor, agency_id, client_id)
    data = _clean(form)
    if rt.sealer is None:
        raise Invalid("Messaging secrets cannot be stored: GAMBIT_INTEGRATIONS_KEY is not set.")
    ensure_subaccount(rt, agency_id, client_id)
    twilio = rt.providers(agency_id, client_id).twilio
    with rt.crm._reading() as conn:
        account = dict(conn.execute("SELECT * FROM messaging_accounts WHERE client_id = ?", (client_id,)).fetchone())
        number = conn.execute("SELECT twilio_sid FROM phone_numbers WHERE client_id = ? AND status = 'active' "
                              "ORDER BY id LIMIT 1", (client_id,)).fetchone()
        name = conn.execute("SELECT name FROM client_accounts WHERE id = ?", (client_id,)).fetchone()["name"]
    if number is None:
        raise Invalid("Buy a phone number first.")
    service = account["messaging_service_sid"] or twilio.create_messaging_service(
        f"{name} texts"[:64], rt.url("/hooks/twilio/sms"), rt.url("/hooks/twilio/status"))["sid"]
    if not account["messaging_service_sid"]:
        twilio.add_number_to_service(service, number["twilio_sid"])
        with rt.crm.transaction() as conn:   # kept at once, so a later step that fails can be sent again
            conn.execute("UPDATE messaging_accounts SET messaging_service_sid = ?, updated_at = ? WHERE client_id = ?",
                         (service, rt.msg.now(), client_id))
    sole = data["kind"] == "sole_proprietor"
    email = data["email"] if sole else data["contact_email"]
    profile = twilio.create_customer_profile(f"{name} profile"[:64], email)["sid"]
    business = twilio.create_end_user("customer_profile_business_information", name[:64], {
        "business_name": data.get("legal_name") or f"{data['first_name']} {data['last_name']}",
        "business_type": data.get("business_type", "Sole Proprietorship"),
        "business_registration_identifier": "EIN" if not sole else "NONE",
        "business_registration_number": data.get("ein", ""), "website_url": data.get("website", ""),
        "business_identity": "direct_customer"})
    twilio.attach(profile, business["sid"])
    address = twilio.create_address(name=name[:64], street=data["street"], city=data["city"], region=data["region"],
                                    postal_code=data["postal_code"])
    twilio.attach(profile, address["sid"])
    twilio.submit_bundle(profile)
    trust = twilio.create_trust_product(f"{name} A2P"[:64], email)["sid"]
    messaging_info = twilio.create_end_user("us_a2p_messaging_profile_information", name[:64],
                                            {"company_type": "private" if not sole else "sole_proprietor"})
    twilio.attach(trust, messaging_info["sid"], trust_product=True)
    twilio.attach(trust, profile, trust_product=True)
    twilio.submit_bundle(trust, trust_product=True)
    brand = twilio.create_brand(profile, trust, sole_proprietor=sole)["sid"]

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        conn.execute("UPDATE messaging_accounts SET messaging_service_sid = ?, a2p_kind = ?, a2p_details = ?, "
                     "a2p_profile_sid = ?, a2p_brand_sid = ?, a2p_status = ?, a2p_reason = '', updated_at = ? "
                     "WHERE client_id = ?", (service, data["kind"], rt.sealer.seal(json.dumps(data)), profile, brand,
                                             "waiting_for_code" if sole else "submitted", rt.msg.now(), client_id))
        add_usage(conn, agency_id, client_id, rt.msg.now()[:7], "a2p", REGISTRATION_MICRO)
        rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                    action="messaging.setup", target_type="a2p", target_id=None,
                    summary="Texting registration sent" + (" (owner must answer Twilio's text)" if sole else ""))
    rt.crm._run(actor, agency_id, "messaging.setup", client_id=client_id, apply=go)


def resend_code(rt: Any, actor: Actor, agency_id: int, client_id: int) -> None:
    require(rt, actor, agency_id, client_id)
    with rt.crm._reading() as conn:
        row = conn.execute("SELECT a2p_brand_sid FROM messaging_accounts WHERE client_id = ?", (client_id,)).fetchone()
    if not row or not row["a2p_brand_sid"]:
        raise Invalid("Send the registration first.")
    rt.providers(agency_id, client_id).twilio.resend_sole_prop_code(row["a2p_brand_sid"])


def refresh(rt: Any, agency_id: int, client_id: int) -> str:
    """Follow the brand, then the campaign (created here once the brand is approved). Returns the status."""
    with rt.crm._reading() as conn:
        account = conn.execute("SELECT * FROM messaging_accounts WHERE client_id = ?", (client_id,)).fetchone()
    if account is None or not account["a2p_brand_sid"]:
        return "not_started"
    account = dict(account)
    twilio = rt.providers(agency_id, client_id).twilio
    status, reason, campaign = account["a2p_status"], "", account["a2p_campaign_sid"]
    if not campaign:
        brand = twilio.get_brand(account["a2p_brand_sid"])
        status = BRAND_STATES.get(str(brand.get("status", "")).upper(), status)
        reason = str(brand.get("failure_reason") or "")
        if status == "approved":
            data = json.loads(rt.sealer.open(account["a2p_details"])) if rt.sealer else {}
            campaign = twilio.create_campaign(
                account["messaging_service_sid"], account["a2p_brand_sid"],
                description="Customer care and missed-call follow-up for a local business.",
                message_flow=data.get("opt_in", ""), samples=[data.get("sample_1", ""), data.get("sample_2", "")],
                use_case=USE_CASE)["sid"]
            status = "in_review"
    else:
        state = str(twilio.get_campaign(account["messaging_service_sid"], campaign).get("campaign_status", "")).upper()
        status = {"VERIFIED": "approved", "FAILED": "rejected", "SUSPENDED": "rejected"}.get(state, "in_review")
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE messaging_accounts SET a2p_status = ?, a2p_reason = ?, a2p_campaign_sid = ?, last_checked = ? "
                     "WHERE client_id = ?", (status, reason[:300], campaign, rt.msg.now(), client_id))
    return status


def summary(rt: Any, actor: Actor, agency_id: int, client_id: int) -> dict[str, str]:
    require(rt, actor, agency_id, client_id)
    with rt.crm._reading() as conn:
        row = conn.execute("SELECT * FROM messaging_accounts WHERE client_id = ?", (client_id,)).fetchone()
    if row is None:
        return {"status": "not_started"}
    data = json.loads(rt.sealer.open(row["a2p_details"])) if rt.sealer and row["a2p_details"] else {}
    return {"status": row["a2p_status"], "reason": row["a2p_reason"], "kind": row["a2p_kind"],
            "ein": rt.sealer.mask(data["ein"]) if data.get("ein") else "",
            "name": data.get("legal_name") or " ".join(filter(None, (data.get("first_name"), data.get("last_name"))))}


def poll_all(msg: Any, rt: Any) -> None:
    with msg.crm._reading() as conn:
        pending = [dict(r) for r in conn.execute("SELECT client_id, agency_id FROM messaging_accounts WHERE a2p_status IN "
                                                 "('submitted', 'waiting_for_code', 'in_review')")]
    for row in pending:
        refresh(rt, row["agency_id"], row["client_id"])
