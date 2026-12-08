"""Email (project 2): client domains, sending with reply token and unsubscribe, inbound replies, bounces, complaints."""

from __future__ import annotations

import email
import email.policy
import json
from email.message import EmailMessage

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.service import Invalid
from gambit.messaging import email_domains, email_inbound, email_send
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.worker import Worker

BUCKET = "solwise-inbound"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.solwise.example", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.aws = world.rt.msg, world.rt.fake_aws
    world.crm.update_client(world.owner, world.a, world.client, address="1 Main St, Fresno, CA 93721")
    world.crm.set_agency_messaging(world.a, world.rt.sealer, bucket=BUCKET, aws_account="1")
    world.bo = world.contact(first_name="Bo", email="bo@customer.example")
    return world


def verified(w):
    email_domains.add(w.rt, w.owner, w.a, w.client, "valleyplumbing.example", "Valley Plumbing", "hello")
    w.aws.identities["valleyplumbing.example"] = "SUCCESS"
    assert email_domains.check(w.rt, w.owner, w.a, w.client) == "verified"


def sent_mail(w):
    return email.message_from_bytes(w.aws.sent[-1]["raw"], policy=email.policy.default)


def test_dns_records_listed(w):
    records = email_domains.add(w.rt, w.owner, w.a, w.client, "valleyplumbing.example", "Valley Plumbing", "hello")
    kinds = [(r["type"], r["name"]) for r in records]
    assert ("CNAME", "tok1._domainkey.valleyplumbing.example") in kinds
    assert ("MX", "mail.valleyplumbing.example") in kinds and ("TXT", "mail.valleyplumbing.example") in kinds
    assert ("TXT", "_dmarc.valleyplumbing.example") in kinds
    with pytest.raises(Invalid):
        email_domains.add(w.rt, w.owner, w.a, w.client, "not a domain", "X", "hello")


def test_cannot_send_until_verified(w):
    email_domains.add(w.rt, w.owner, w.a, w.client, "valleyplumbing.example", "Valley Plumbing", "hello")
    with pytest.raises(Invalid):
        w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body="Hello", subject="Quote")


def test_needs_postal_address(w):
    verified(w)
    w.crm.update_client(w.owner, w.a, w.client, address="")
    with pytest.raises(Invalid) as err:
        w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body="Hello", subject="Quote")
    assert "postal address" in str(err.value)


def test_message_has_reply_to_token_footer_and_list_unsubscribe(w):
    verified(w)
    w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body="Your quote is attached below.", subject="Quote")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    mail = sent_mail(w)
    assert mail["From"] == "Valley Plumbing <hello@valleyplumbing.example>" and mail["To"] == "bo@customer.example"
    assert mail["Reply-To"].endswith("@reply.solwise.example") and mail["Reply-To"].startswith("c")
    assert "/u/e/" in mail["List-Unsubscribe"] and mail["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    text = mail.get_body(("plain",)).get_content()
    assert "Your quote is attached below." in text and "1 Main St, Fresno" in text and "/u/e/" in text
    assert w.rows("SELECT kind FROM usage WHERE kind = 'email_out'")


def stored_reply(w, *, to, sender="bo@customer.example", key="mail/1", body="Thanks!\n\nOn Mon, Valley wrote:\n> old"):
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = sender, to, "Re: Quote"
    mail["Message-ID"] = f"<{key}@customer.example>"
    mail.set_content(body)
    w.aws.objects[(BUCKET, key)] = mail.as_bytes()
    return {"Type": "Notification", "MessageId": "sns-" + key, "TopicArn": "arn:aws:sns:us-west-2:1:solwise-inbound",
            "Message": json.dumps({"notificationType": "Received", "receipt": {"action": {"type": "S3",
                                   "bucketName": BUCKET, "objectKey": key}}, "mail": {"source": sender}})}


def test_reply_lands_in_conversation_with_quote_trimmed(w):
    verified(w)
    w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body="Quote", subject="Quote")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    reply_to = sent_mail(w)["Reply-To"]
    email_inbound.handle_notification(w.rt, stored_reply(w, to=reply_to))
    email_inbound.handle_notification(w.rt, stored_reply(w, to=reply_to))   # duplicate: once
    rows = w.rows("SELECT body, subject FROM messages WHERE direction = 'in'")
    assert rows == [{"body": "Thanks!", "subject": "Re: Quote"}]


def test_unknown_token_matched_by_sender_or_unmatched(w):
    verified(w)
    email_inbound.handle_notification(w.rt, stored_reply(w, to="c999.badtoken@reply.solwise.example", key="mail/2"))
    assert w.rows("SELECT body FROM messages WHERE direction = 'in'")[0]["body"] == "Thanks!"
    email_inbound.handle_notification(w.rt, stored_reply(w, to="guess@reply.solwise.example", sender="stranger@x.example",
                                                         key="mail/3"))
    assert [r["s3_key"] for r in w.rows("SELECT s3_key FROM unmatched_email")] == ["mail/3"]


def test_bounce_marks_undeliverable_complaint_opts_out(w):
    verified(w)
    w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body="Quote", subject="Quote")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    sent_id = w.rows("SELECT provider_id FROM messages WHERE direction = 'out'")[0]["provider_id"]
    bounce = {"Type": "Notification", "MessageId": "b1", "TopicArn": "arn:aws:sns:us-west-2:1:solwise-events",
              "Message": json.dumps({"notificationType": "Bounce", "mail": {"source": "hello@valleyplumbing.example",
                                                                                  "messageId": sent_id},
                                     "bounce": {"bounceType": "Permanent",
                                                "bouncedRecipients": [{"emailAddress": "bo@customer.example"}]}})}
    email_inbound.handle_event(w.rt, bounce)
    assert w.rows("SELECT channel, address FROM undeliverable") == [{"channel": "email", "address": "bo@customer.example"}]
    complaint = {"Type": "Notification", "MessageId": "c1", "TopicArn": "arn:aws:sns:us-west-2:1:solwise-events",
                 "Message": json.dumps({"notificationType": "Complaint", "mail": {"source": "hello@valleyplumbing.example",
                                                                                     "messageId": sent_id},
                                        "complaint": {"complainedRecipients": [{"emailAddress": "bo@customer.example"}]}})}
    email_inbound.handle_event(w.rt, complaint)
    assert w.crm.current_consent(w.owner, w.a, w.client, w.bo)["email"] == "opted_out"


def test_subscription_confirm_only_for_solwise_topics(w):
    sub = {"Type": "SubscriptionConfirmation", "MessageId": "s1", "Token": "t",
           "SubscribeURL": "https://sns.us-west-2.amazonaws.com/?Action=ConfirmSubscription&Token=t"}
    email_inbound.handle_notification(w.rt, {**sub, "TopicArn": "arn:aws:sns:us-west-2:1:someone-else"})
    assert not w.aws.called("confirm_subscription")
    email_inbound.handle_notification(w.rt, {**sub, "TopicArn": "arn:aws:sns:us-west-2:1:solwise-inbound"})
    assert w.aws.called("confirm_subscription")


def test_unsubscribe_token_opts_out(w):
    token = email_send.unsubscribe_token(w.msg.secret, w.client, w.bo)
    assert email_inbound.unsubscribe(w.rt, token) is True
    assert w.crm.current_consent(w.owner, w.a, w.client, w.bo)["email"] == "opted_out"
    assert email_inbound.unsubscribe(w.rt, token[:-2] + "xx") is False


def test_backfill_reads_stored_mail_once(w):
    verified(w)
    stored_reply(w, to="nobody@reply.solwise.example", key="mail/9")
    email_inbound.backfill_email(w.msg, w.a, w.rt.providers(w.a))
    email_inbound.backfill_email(w.msg, w.a, w.rt.providers(w.a))
    assert len(w.rows("SELECT id FROM messages WHERE direction = 'in'")) == 1


def test_email_that_went_out_is_sent_even_if_bookkeeping_write_fails(w, monkeypatch):
    """2026-12-07 audit: SES accepted the email, then the usage/subject write raised (e.g. "database is locked"). The
    row stayed 'sending' with no provider id and, with no email finder, was failed 10 minutes later as "uncertain":
    the inbox said failed for a delivered email and a resend would duplicate it."""
    import sqlite3
    verified(w)
    w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body="Hello", subject="Quote")

    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(email_send, "add_usage", locked)
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    assert len(w.aws.sent) == 1
    rows = w.rows("SELECT status, provider_id FROM outbox")
    assert rows[0]["status"] == "sent" and rows[0]["provider_id"]
