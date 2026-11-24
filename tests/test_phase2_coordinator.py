"""Phase 2 (2026-11-23), changes other helpers needed in the CRM: the agency's primary Trust Hub profile for texting
registrations (set with set-messaging --primary-profile), and STOP cannot be undone by a member setting "unknown"."""

from __future__ import annotations

import pytest
from agency_support import Clock, make_service, member
from cryptography.fernet import Fernet

from gambit.crm import admin
from gambit.crm.errors import Invalid
from gambit.messaging.secrets import Sealer


@pytest.fixture
def world(tmp_path):
    svc = make_service(tmp_path, Clock())
    a = svc.create_agency("Agency A", "owner@a.com")
    owner = member(svc, a, "owner@a.com", "owner")
    return svc, a, owner, tmp_path / "crm.db"


def test_phase2_primary_profile_is_an_agency_messaging_setting(world, monkeypatch):
    svc, a, _owner, path = world
    key = Fernet.generate_key().decode()
    sealer = Sealer(key)
    svc.set_agency_messaging(a, sealer, primary_profile="BU0123456789abcdef0123456789abcdef")
    assert svc.agency_messaging(a, sealer)["primary_profile_sid"] == "BU0123456789abcdef0123456789abcdef"
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", key)
    assert admin.main(["--db", str(path), "set-messaging", "--agency", str(a), "--primary-profile", "BUfedcba"]) == 0
    assert svc.agency_messaging(a, sealer)["primary_profile_sid"] == "BUfedcba"


def test_phase2_after_stop_a_member_cannot_set_sms_back_to_unknown(world):
    svc, a, owner, _path = world
    c = svc.create_client(owner, a, name="Acme")
    contact = svc.create_contact(owner, a, c, first_name="Ann", phone="559-555-0100")
    # an inbound STOP text is stored as an sms opt-out with source "stop"
    svc.record_consent(owner, a, c, contact, channel="sms", status="opted_out", source="stop", evidence="STOP")
    for status in ("unknown", "opted_in"):
        with pytest.raises(Invalid):
            svc.record_consent(owner, a, c, contact, channel="sms", status=status, source="manual", evidence="they said yes on the phone")
    svc.record_consent(owner, a, c, contact, channel="sms", status="opted_out", source="manual")   # confirming the opt-out still works
