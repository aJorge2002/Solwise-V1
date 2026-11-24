"""Public webhooks for Twilio and Amazon SNS (project 2). No sign-in and no CSRF: the provider's signature is the
authority. Every request is verified, then stored as an event, then handed to its handler. A refused request is logged
by route only, never with its fields (they hold customers' numbers and words). A Twilio voice handler that fails answers
500 so Twilio runs the number's fallback (forward to the client's Retell receptionist)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from flask import abort, make_response, request

from gambit.integrations.http import ProviderError
from gambit.messaging import email_inbound, email_send
from gambit.messaging.events import EventStore
from gambit.messaging.verify import sns_ok, twilio_ok

log = logging.getLogger(__name__)
EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response/>'
TWILIO_ROUTES = {"voice": "/hooks/twilio/voice", "voice_after": "/hooks/twilio/voice/after",
                 "whisper": "/hooks/twilio/voice/whisper", "screen": "/hooks/twilio/voice/screen",
                 "status": "/hooks/twilio/status", "sms": "/hooks/twilio/sms"}
SES_ROUTES = {"ses_inbound": "/hooks/ses/inbound", "ses_events": "/hooks/ses/events"}
SES_TOPIC = {"ses_inbound": "inbound", "ses_events": "events"}   # solwise-inbound / solwise-events
ENDPOINTS = tuple(f"hook_{k}" for k in (*TWILIO_ROUTES, *SES_ROUTES)) + ("email_unsubscribe",)
_UNSUB_PAGE = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" "
               "content=\"width=device-width, initial-scale=1\"><title>Email preferences</title></head><body "
               "style=\"font-family:system-ui,sans-serif;max-width:32rem;margin:3rem auto;padding:0 1rem\">{body}</body></html>")


@dataclass
class HookDeps:
    events: EventStore
    public_url: str
    token_for: Callable[[str], str | None]            # AccountSid -> auth token, None if unknown
    fetch_cert: Callable[[str], bytes]
    handle: Callable[[str, dict[str, Any]], str | None]   # (kind, payload) -> TwiML or None
    runtime: Any = None
    sns_account_ok: Callable[[str], bool] = lambda account: False   # an agency's own AWS account id (none: refuse)


def _event_id(kind: str, form: dict[str, str]) -> str:
    if kind == "sms":
        return "sms:" + form.get("MessageSid", "")
    if kind == "status" and form.get("RecordingSid"):   # a recording finished (its own callback)
        return f"recording:{form['RecordingSid']}:{form.get('RecordingStatus', '')}"
    if kind == "status":
        sid = form.get("MessageSid") or form.get("CallSid", "")
        return f"status:{sid}:{form.get('MessageStatus') or form.get('CallStatus', '')}"
    return f"{kind}:{form.get('CallSid', '')}:{form.get('DialCallStatus') or form.get('CallStatus', '')}"


def _log_failure(what: str, event: int, error: Exception) -> None:
    """A provider failure is a WARNING with its code only (phase 2); anything else keeps its traceback."""
    if isinstance(error, ProviderError):
        log.warning("%s handler failed (event %s): provider said %s", what, event, error.code)
    else:
        log.exception("%s handler failed (event %s)", what, event)


def register_hook_routes(app: Any, *, deps: Callable[[], HookDeps | None]) -> None:

    def reply(body: str, status: int = 200, xml: bool = True) -> Any:
        response = make_response(body, status)
        response.mimetype = "text/xml" if xml else ("text/html" if body.startswith("<!doctype") else "text/plain")
        response.headers["Cache-Control"] = "no-store"
        return response

    def twilio_view(kind: str) -> Callable[[], Any]:
        def view() -> Any:
            d = deps()
            if d is None:
                abort(404)
            form = request.form.to_dict()
            url = d.public_url + request.full_path.rstrip("?")
            token = d.token_for(form.get("AccountSid", ""))
            if token is None or not twilio_ok(url, form, request.headers.get("X-Twilio-Signature", ""), token):
                log.warning("Refused an unsigned or wrongly signed Twilio request at %s", request.path)
                abort(403)
            event = d.events.record("twilio", _event_id(kind, form), kind, form)
            if event is None:
                return reply(EMPTY_TWIML)
            try:
                twiml = d.handle(kind, form)
                d.events.mark(event, "done")
                return reply(twiml or EMPTY_TWIML)
            except Exception as error:   # noqa: BLE001 - the worker retries it; Twilio gets a clean failure
                _log_failure(f"Twilio {kind}", event, error)
                d.events.mark(event, "failed", type(error).__name__)
                return reply(EMPTY_TWIML, 500 if kind in ("voice", "voice_after", "whisper", "screen") else 200)
        return view

    def ses_view(kind: str) -> Callable[[], Any]:
        def view() -> Any:
            d = deps()
            if d is None:
                abort(404)
            try:
                message = json.loads(request.get_data(as_text=True) or "{}")
            except ValueError:
                abort(400)
            if not isinstance(message, dict) or not sns_ok(message, d.fetch_cert):
                log.warning("Refused an unsigned SNS request at %s", request.path)
                abort(403)
            topic = email_inbound.SOLWISE_TOPICS.match(str(message.get("TopicArn", "")))
            if topic is None or SES_TOPIC[kind] != topic.group(2) or not d.sns_account_ok(topic.group(1)):
                # only our own topic name, on its own route, in an agency's own AWS account
                log.warning("Refused an SNS request from another topic at %s", request.path)
                abort(403)
            event = d.events.record("sns", str(message.get("MessageId", "")), kind, message)
            if event is None:
                return reply("", xml=False)
            try:
                d.handle(kind, message)
                d.events.mark(event, "done")
            except Exception as error:   # noqa: BLE001
                _log_failure(f"SNS {kind}", event, error)
                d.events.mark(event, "failed", type(error).__name__)
            return reply("", xml=False)
        return view

    def unsubscribe_view(token: str) -> Any:
        d = deps()
        runtime = getattr(d, "runtime", None) if d is not None else None
        if runtime is None:
            abort(404)
        if request.method == "POST":   # one-click (RFC 8058) or the button below; the signed token is the authority
            done = email_inbound.unsubscribe(runtime, token)
            body = "<h1>You are unsubscribed</h1><p>You will not get these emails again.</p>" if done else \
                "<h1>This link is not valid</h1>"
        else:
            body = ("<h1>Stop these emails?</h1><form method=\"post\"><button type=\"submit\">Unsubscribe</button></form>"
                    if email_send.read_unsubscribe(runtime.msg.secret, token) else "<h1>This link is not valid</h1>")
        return reply(_UNSUB_PAGE.format(body=body), xml=False)

    app.add_url_rule("/u/e/<token>", endpoint="email_unsubscribe", view_func=unsubscribe_view, methods=["GET", "POST"])

    for kind, path in TWILIO_ROUTES.items():
        app.add_url_rule(path, endpoint=f"hook_{kind}", view_func=twilio_view(kind), methods=["POST"])
    for kind, path in SES_ROUTES.items():
        app.add_url_rule(path, endpoint=f"hook_{kind}", view_func=ses_view(kind), methods=["POST"])
