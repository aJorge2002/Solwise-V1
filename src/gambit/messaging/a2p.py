"""Texting registration (A2P 10DLC) for one client: Standard brand (with an EIN) or Sole Proprietor (no EIN; the owner
answers Twilio's text on their cell). Solwise creates the messaging service, the Trust Hub profiles and the brand; the
campaign is created once the brand is approved; ``refresh`` follows the status. The details (with the EIN) are stored
sealed. Owner and admin only.

Phase 2 (2026-11-23), following Twilio's ISV onboarding docs (onboarding-isv-api and onboarding-isv-api-sole-prop-new):
the address goes in through a supporting document; a standard client gets a secondary customer profile with its business
information (industry and regions included) and authorized representative; a sole proprietor gets a starter profile and
a sole proprietor trust bundle; both profiles are assigned the agency's primary customer profile and evaluated before
review; the campaign text is checked before Twilio sees it."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.crm.service import Principal
from gambit.integrations.http import ProviderError
from gambit.messaging.numbers import add_usage, ensure_subaccount, require
from gambit.messaging.rules import stamp, utc_naive
from gambit.messaging.secrets import SealError
from gambit.messaging.twilio import (A2P_PROFILE_POLICY, SECONDARY_PROFILE_POLICY, SOLE_PROP_TRUST_POLICY,
                                     STARTER_PROFILE_POLICY)

log = logging.getLogger(__name__)
USE_CASES = {"standard": "CUSTOMER_CARE", "sole_proprietor": "SOLE_PROPRIETOR"}
USE_CASE = USE_CASES["standard"]
# One time (Twilio, 2026): sole proprietor brand $4.50 + campaign vetting $15; standard brand $4.50 + secondary vetting
# $41.50 + campaign vetting $15.
REGISTRATION_MICRO = {"sole_proprietor": 19_500_000, "standard": 61_000_000}
# Monthly campaign fee: $2 for a sole proprietor. A standard campaign's fee depends on its use case and volume; $10 is a
# conservative estimate, not a quote.
CAMPAIGN_MONTHLY_MICRO = {"sole_proprietor": 2_000_000, "standard": 10_000_000}
DEMO_PRIMARY_PROFILE = "BUdemoprimaryprofile"   # demo mode only: stands in for the agency's primary customer profile
DESCRIPTION = "Customer care and missed-call follow-up texts for a local service business and its customers."
INDUSTRIES = ("AUTOMOTIVE", "AGRICULTURE", "BANKING", "CONSTRUCTION", "CONSUMER", "EDUCATION", "ENGINEERING", "ENERGY",
              "FINANCIAL", "FOOD_AND_BEVERAGE", "GOVERNMENT", "HEALTHCARE", "HOSPITALITY", "INSURANCE", "LEGAL",
              "MANUFACTURING", "MEDIA", "ONLINE", "PROFESSIONAL_SERVICES", "REAL_ESTATE", "RETAIL", "TECHNOLOGY",
              "TRANSPORTATION", "TRAVEL", "NOT_FOR_PROFIT")
POSITIONS = ("Director", "GM", "VP", "CEO", "CFO", "General Counsel", "Other")
COMMON = ("industry", "street", "city", "region", "postal_code", "sample_1", "sample_2", "opt_in")
NEEDED = {"standard": ("legal_name", "ein", "business_type", "website", "contact_name", "contact_email", "contact_phone",
                       "rep_first_name", "rep_last_name", "rep_email", "rep_phone", "rep_title", "rep_position"),
          "sole_proprietor": ("first_name", "last_name", "mobile", "email")}
BRAND_STATES = {"PENDING": "in_review", "IN_REVIEW": "in_review", "APPROVED": "approved", "FAILED": "rejected",
                "SUSPENDED": "rejected"}
MIN_FLOW, MIN_SAMPLE = 40, 20


def campaign_problem(data: dict[str, str]) -> str | None:
    """Twilio's campaign limits, checked before any call: description and opt in text 40 characters or more, 2 to 5
    sample messages of 20 characters or more."""
    samples = [data.get(k, "") for k in ("sample_1", "sample_2") if data.get(k)]
    if len(DESCRIPTION) < MIN_FLOW or len(data.get("opt_in", "")) < MIN_FLOW:
        return "Say how customers agree to get texts in 40 characters or more (for example, the form box they tick)."
    if not 2 <= len(samples) <= 5 or any(len(s) < MIN_SAMPLE for s in samples):
        return "Each sample message needs 20 characters or more."
    return None


def _clean(form: dict[str, Any]) -> dict[str, str]:
    kind = str(form.get("kind", ""))
    if kind not in NEEDED:
        raise Invalid("Pick whether the business has an EIN.")
    data = {k: str(form.get(k, "") or "").strip() for k in (*COMMON, *NEEDED[kind])}
    missing = [k.removeprefix("rep_").replace("_", " ") for k, v in data.items() if not v]
    if missing:
        raise Invalid("Fill in: " + ", ".join(missing) + ".")
    if data["industry"] not in INDUSTRIES:
        raise Invalid("Pick the business's industry from the list.")
    if kind == "standard":
        ein = re.sub(r"\D", "", data["ein"])
        if len(ein) != 9:
            raise Invalid("An EIN has 9 digits, like 12-3456789.")
        data["ein"] = ein
        if data["rep_position"] not in POSITIONS:
            raise Invalid("Pick the authorized person's position from the list.")
    for phone_key in ("contact_phone", "rep_phone") if kind == "standard" else ("mobile",):
        number, ok = normalize.phone(data[phone_key])
        if not ok:
            raise Invalid("Use a US mobile number.")
        data[phone_key] = number
    for sample in ("sample_1", "sample_2"):
        if "STOP" not in data[sample].upper():
            raise Invalid('Each sample message must say how to opt out, like "Reply STOP to opt out."')
    problem = campaign_problem(data)
    if problem:
        raise Invalid(problem)
    data["kind"] = kind
    return data


def primary_profile(rt: Any, agency_id: int) -> str:
    """The agency's own (ISV) primary customer profile, BU..., set with set-messaging --primary-profile."""
    settings = rt._agency_settings(agency_id) if hasattr(rt, "_agency_settings") else {}
    found = str(settings.get("primary_profile_sid", "") or "").strip()
    if found:
        return found
    if getattr(rt.config, "live", False):
        raise Invalid("Texting registration needs the agency's primary Twilio customer profile first. Ask the Solwise "
                      "admin to add it to the agency's messaging settings.")
    return DEMO_PRIMARY_PROFILE


def _bundle(twilio: Any, bundle: str, policy: str, objects: list[str], *, trust_product: bool = False) -> None:
    for sid in objects:
        twilio.attach(bundle, sid, trust_product=trust_product)
    twilio.create_evaluation(bundle, policy, trust_product=trust_product)
    twilio.submit_bundle(bundle, trust_product=trust_product)


def submit(rt: Any, actor: Actor, agency_id: int, client_id: int, form: dict[str, Any]) -> None:
    require(rt, actor, agency_id, client_id)
    data = _clean(form)
    if rt.sealer is None:
        raise Invalid("Messaging secrets cannot be stored: GAMBIT_INTEGRATIONS_KEY is not set.")
    primary = primary_profile(rt, agency_id)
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
    address = twilio.create_address(name=name[:64], street=data["street"], city=data["city"], region=data["region"],
                                    postal_code=data["postal_code"])["sid"]
    address_doc = twilio.create_supporting_document(f"{name} address"[:64], "customer_profile_address",
                                                    {"address_sids": address})["sid"]
    if sole:
        profile = twilio.create_customer_profile(f"{name} profile"[:64], email, policy_sid=STARTER_PROFILE_POLICY)["sid"]
        person = twilio.create_end_user("starter_customer_profile_information", name[:64], {
            "first_name": data["first_name"], "last_name": data["last_name"], "email": data["email"],
            "phone_number": data["mobile"]})["sid"]
        _bundle(twilio, profile, STARTER_PROFILE_POLICY, [person, address_doc, primary])
        trust = twilio.create_trust_product(f"{name} A2P"[:64], email, policy_sid=SOLE_PROP_TRUST_POLICY)["sid"]
        info = twilio.create_end_user("sole_proprietor_information", name[:64], {
            "brand_name": name[:255], "vertical": data["industry"], "mobile_phone_number": data["mobile"]})["sid"]
        _bundle(twilio, trust, SOLE_PROP_TRUST_POLICY, [info, profile], trust_product=True)
    else:
        profile = twilio.create_customer_profile(f"{name} profile"[:64], email,
                                                 policy_sid=SECONDARY_PROFILE_POLICY)["sid"]
        business = twilio.create_end_user("customer_profile_business_information", name[:64], {
            "business_name": data["legal_name"], "business_type": data["business_type"],
            "business_industry": data["industry"], "business_registration_identifier": "EIN",
            "business_registration_number": data["ein"], "business_regions_of_operation": "USA_AND_CANADA",
            "website_url": data["website"], "business_identity": "direct_customer"})["sid"]
        rep = twilio.create_end_user("authorized_representative_1", data["rep_last_name"][:64], {
            "first_name": data["rep_first_name"], "last_name": data["rep_last_name"], "email": data["rep_email"],
            "phone_number": data["rep_phone"], "business_title": data["rep_title"],
            "job_position": data["rep_position"]})["sid"]
        _bundle(twilio, profile, SECONDARY_PROFILE_POLICY, [business, rep, address_doc, primary])
        trust = twilio.create_trust_product(f"{name} A2P"[:64], email, policy_sid=A2P_PROFILE_POLICY)["sid"]
        messaging_info = twilio.create_end_user("us_a2p_messaging_profile_information", name[:64],
                                                {"company_type": "private"})["sid"]
        _bundle(twilio, trust, A2P_PROFILE_POLICY, [messaging_info, profile], trust_product=True)
    brand = twilio.create_brand(profile, trust, sole_proprietor=sole)["sid"]

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        conn.execute("UPDATE messaging_accounts SET messaging_service_sid = ?, a2p_kind = ?, a2p_details = ?, "
                     "a2p_profile_sid = ?, a2p_brand_sid = ?, a2p_status = ?, a2p_reason = '', updated_at = ? "
                     "WHERE client_id = ?", (service, data["kind"], rt.sealer.seal(json.dumps(data)), profile, brand,
                                             "waiting_for_code" if sole else "submitted", rt.msg.now(), client_id))
        add_usage(conn, agency_id, client_id, rt.msg.now()[:7], "a2p", REGISTRATION_MICRO[data["kind"]])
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


def errors_text(reply: dict[str, Any]) -> str:
    """Twilio's ``errors`` list (each with a description), or the older ``failure_reason``."""
    found = []
    for error in reply.get("errors") or []:
        if isinstance(error, dict):
            text = error.get("description") or error.get("message") or ""
        else:
            text = str(error)
        if text:
            found.append(str(text))
    return "; ".join(found) or str(reply.get("failure_reason") or "")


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
        reason = errors_text(brand) if status == "rejected" else ""
        if status == "approved":
            data = json.loads(rt.sealer.open(account["a2p_details"])) if rt.sealer and account["a2p_details"] else {}
            problem = campaign_problem(data)
            if problem:   # never sent to Twilio: the member fixes the registration and sends it again
                status, reason = "rejected", problem
            else:
                campaign = twilio.create_campaign(
                    account["messaging_service_sid"], account["a2p_brand_sid"], description=DESCRIPTION,
                    message_flow=data.get("opt_in", ""), samples=[data.get("sample_1", ""), data.get("sample_2", "")],
                    use_case=USE_CASES.get(account["a2p_kind"] or data.get("kind", ""), USE_CASE))["sid"]
                status = "in_review"
    else:
        reply = twilio.get_campaign(account["messaging_service_sid"], campaign)
        state = str(reply.get("campaign_status", "")).upper()
        status = {"VERIFIED": "approved", "FAILED": "rejected", "SUSPENDED": "rejected"}.get(state, "in_review")
        reason = errors_text(reply) if status == "rejected" else ""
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
                                                 "('submitted', 'waiting_for_code', 'in_review') ORDER BY client_id")]
    for row in pending:   # one client's failure never stops the others (phase 2)
        try:
            refresh(rt, row["agency_id"], row["client_id"])
        except (ProviderError, SealError) as error:
            log.warning("Texting registration check for client %s failed (%s)", row["client_id"],
                        getattr(error, "code", type(error).__name__))


def charge_campaigns(msg: Any) -> None:
    """The worker's 15 minute job: an approved texting campaign costs its monthly fee once each month (idempotent)."""
    month = stamp(utc_naive(msg.now()))[:7]
    with msg.crm.transaction() as conn:
        for row in conn.execute("SELECT agency_id, client_id, a2p_kind FROM messaging_accounts WHERE a2p_status = "
                                "'approved' AND a2p_campaign_sid <> ''").fetchall():
            fee = CAMPAIGN_MONTHLY_MICRO.get(row["a2p_kind"] or "standard", CAMPAIGN_MONTHLY_MICRO["standard"])
            conn.execute("INSERT INTO usage (agency_id, client_id, month, kind, quantity, cost_micro) VALUES "
                         "(?, ?, ?, 'a2p_monthly', 1, ?) ON CONFLICT(client_id, month, kind) DO NOTHING",
                         (row["agency_id"], row["client_id"], month, fee))
