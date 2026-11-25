"""Forms and website chat (project 4): building a form, public submissions with text opt-in as evidence, website chat
from the first message to a reply, and both showing in the inbox conversation."""

from __future__ import annotations

import pytest
from messaging_support import World

from gambit.capture import chat, forms
from gambit.capture.booking import Capture
from gambit.crm.errors import Forbidden, Invalid, NotFound

QUOTE = [{"key": "name", "label": "Your name", "required": True}, {"key": "phone", "label": "Phone", "required": False},
         {"key": "email", "label": "Email", "required": True}, {"key": "message", "label": "What do you need?",
                                                                  "required": False}]
SMS_TEXT = "Text me about my request. Reply STOP to opt out."


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.cap = Capture(world.crm, msg=None)
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    return world


# ---------------------------------------------------------------- forms
def test_form_submission_creates_contact_submission_and_inbox_entry(w):
    form = forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote request", fields=QUOTE, sms_text=SMS_TEXT)
    slug = forms.list_forms(w.cap, w.owner, w.a, w.client)[0]["slug"]
    assert slug == "quote-request" and form
    forms.submit(w.cap, w.slug, slug, {"name": "Ann Lee", "phone": "559-555-0101", "email": "ann@x.example",
                                       "message": "Water heater"}, sms_ok=True)
    contact = w.rows("SELECT id, first_name, source FROM contacts")[0]
    assert contact["first_name"] == "Ann" and contact["source"] == "form: Quote request"
    consent = w.crm.get_contact(w.owner, w.a, w.client, contact["id"])
    assert consent["consent"]["sms"] == "opted_in" and SMS_TEXT in consent["consent_history"][0]["evidence"]
    conv = w.rows("SELECT id, unread FROM conversations")[0]
    assert conv["unread"] == 1
    items = w.msg.get_conversation(w.owner, w.a, w.client, conv["id"])["items"]
    assert [i["kind"] for i in items] == ["form"] and items[0]["answers"]["message"] == "Water heater"


def test_unticked_box_records_no_opt_in(w):
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote request", fields=QUOTE, sms_text=SMS_TEXT)
    forms.submit(w.cap, w.slug, "quote-request", {"name": "Ann", "email": "ann@x.example"}, sms_ok=False)
    contact = w.rows("SELECT id FROM contacts")[0]["id"]
    assert w.crm.current_consent(w.owner, w.a, w.client, contact)["sms"] == "unknown"


def test_required_fields_and_unknown_forms(w):
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote request", fields=QUOTE)
    with pytest.raises(Invalid):
        forms.submit(w.cap, w.slug, "quote-request", {"name": "Ann"}, sms_ok=False)
    with pytest.raises(NotFound):
        forms.submit(w.cap, w.slug, "nope", {"name": "Ann", "email": "a@x.example"}, sms_ok=False)
    with pytest.raises(Invalid):
        forms.add_form(w.cap, w.owner, w.a, w.client, name="No way to reach", fields=[{"key": "name", "label": "Name"}])


def test_custom_fields_are_saved_on_the_contact(w):
    field = w.crm.create_field(w.owner, w.a, w.client, key="job", label="Job type", type="text")
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE + [{"key": f"field:{field}",
                                                                                 "label": "Job type"}])
    forms.submit(w.cap, w.slug, "quote", {"name": "Ann", "email": "ann@x.example", f"field:{field}": "Heater"},
                 sms_ok=False)
    contact = w.rows("SELECT id FROM contacts")[0]["id"]
    assert [f["value"] for f in w.crm.get_contact(w.owner, w.a, w.client, contact)["fields"]] == ["Heater"]


def test_staff_cannot_build_forms_and_other_agency_cannot_read(w):
    with pytest.raises(Forbidden):
        forms.add_form(w.cap, w.staff(), w.a, w.client, name="X", fields=QUOTE)
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    with pytest.raises(NotFound):
        forms.list_forms(w.cap, w.owner_b, w.b, w.client)


# ---------------------------------------------------------------- chat
def test_chat_from_first_message_to_reply(w):
    chat.set_chat(w.cap, w.owner, w.a, w.client, on=True, greeting="Hi! How can we help?")
    assert chat.widget(w.cap, w.slug)["greeting"] == "Hi! How can we help?"
    token, _ = chat.visitor_send(w.cap, w.slug, None, "Do you fix heaters?")
    contact = w.rows("SELECT first_name, source FROM contacts")[0]
    assert contact == {"first_name": "Website visitor", "source": "website chat"}
    conv = w.rows("SELECT id, unread FROM conversations")[0]
    assert conv["unread"] == 1 and chat.is_open(w.cap, conv["id"])
    chat.reply(w.cap, w.owner, w.a, w.client, conv["id"], "Yes we do!")
    seen = chat.poll(w.cap, w.slug, token, after=0)
    assert [(m["direction"], m["body"]) for m in seen] == [("in", "Do you fix heaters?"), ("out", "Yes we do!")]
    items = w.msg.get_conversation(w.owner, w.a, w.client, conv["id"])["items"]
    assert [i["kind"] for i in items] == ["chat", "chat"]


def test_chat_details_fill_the_visitor_contact(w):
    chat.set_chat(w.cap, w.owner, w.a, w.client, on=True, greeting="")
    token, _ = chat.visitor_send(w.cap, w.slug, None, "Hello")
    chat.visitor_details(w.cap, w.slug, token, name="Bo Diaz", email="bo@x.example", phone="")
    assert w.rows("SELECT first_name, email FROM contacts") == [{"first_name": "Bo", "email": "bo@x.example"}]
    assert w.rows("SELECT last_inbound_email FROM conversations")[0]["last_inbound_email"]


def test_chat_off_or_wrong_token_is_refused(w):
    with pytest.raises(NotFound):
        chat.visitor_send(w.cap, w.slug, None, "Hi")
    chat.set_chat(w.cap, w.owner, w.a, w.client, on=True, greeting="")
    token, _ = chat.visitor_send(w.cap, w.slug, None, "Hi")
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    chat.set_chat(w.cap, w.owner, w.a, other, on=True, greeting="")
    other_slug = w.crm.get_client(w.owner, w.a, other)["slug"]
    assert chat.poll(w.cap, other_slug, token, after=0) == []   # a token only works for its own client
    with pytest.raises(Invalid):
        chat.visitor_send(w.cap, w.slug, token, "x" * 2001)
