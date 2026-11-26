"""Google Calendar and Calendly, as plain functions over ``http.call`` (2026-10-20). Each returns Solwise's own small shapes;
nothing a provider sends is trusted as markup or instructions.

Google: OAuth 2.0 with PKCE and offline access; scopes ``openid email`` (to name the account) and ``calendar.events`` (read
and write events). Only the owner's primary calendar is read or written. Calendly: OAuth 2.0 with PKCE; the owner's scheduled
meetings (start, end, event name; never invitees) and active booking links (event types). Calendly's API does not book on
anyone's behalf, and Solwise never shares a link for the owner."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from gambit.integrations.http import Opener, ProviderError, call

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
GOOGLE_EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GOOGLE_SCOPES = "openid email https://www.googleapis.com/auth/calendar.events"
CALENDLY_AUTH = "https://auth.calendly.com/oauth/authorize"
CALENDLY_TOKEN = "https://auth.calendly.com/oauth/token"
CALENDLY_REVOKE = "https://auth.calendly.com/oauth/revoke"
CALENDLY_API = "https://api.calendly.com"
MAX_PAGES = 3
MAX_TITLE = 160


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


@dataclass(frozen=True, slots=True)
class Tokens:
    access: str
    refresh: str | None
    expires_at: int            # unix seconds
    account: str = ""          # the email or name shown as "Connected as"
    user_uri: str = ""         # Calendly's user resource


@dataclass(frozen=True, slots=True)
class External:
    external_id: str
    title: str
    start_utc: str             # ISO 8601 in UTC, "" for an all-day event
    end_utc: str
    all_day: bool
    date: str                  # YYYY-MM-DD for an all-day event (Google's own date), "" otherwise
    end_date: str
    link: str                  # a provider page to open it, when it gives one


def _now() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def _clean(text: Any, limit: int = MAX_TITLE) -> str:
    return " ".join(str(text or "").split())[:limit]


def _utc(value: Any) -> str:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        return ""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _token_reply(reply: Any) -> Tokens:
    if not isinstance(reply, dict) or not isinstance(reply.get("access_token"), str):
        raise ProviderError("malformed")
    expires = reply.get("expires_in") if isinstance(reply.get("expires_in"), int) else 3600
    return Tokens(reply["access_token"], reply.get("refresh_token") if isinstance(reply.get("refresh_token"), str) else None,
                  _now() + max(60, expires))


# ---------------------------------------------------------------- Google

def google_auth_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    return GOOGLE_AUTH + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": GOOGLE_SCOPES,
        "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def _google_email(id_token: Any) -> str:
    """The email in Google's ID token. It came straight from Google's token endpoint over TLS, so only its payload is read."""
    try:
        payload = str(id_token).split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return _clean(data.get("email"), 120) if data.get("email_verified", True) else ""
    except (IndexError, ValueError, AttributeError):
        return ""


def google_exchange(opener: Opener, client_id: str, secret: str, code: str, redirect_uri: str, verifier: str) -> Tokens:
    reply = call(opener, "POST", GOOGLE_TOKEN, form={"client_id": client_id, "client_secret": secret, "code": code,
                                                     "redirect_uri": redirect_uri, "grant_type": "authorization_code",
                                                     "code_verifier": verifier})
    tokens = _token_reply(reply)
    if "calendar.events" not in str(reply.get("scope", "")):
        raise ProviderError("denied")   # the owner unticked calendar access on Google's screen
    return Tokens(tokens.access, tokens.refresh, tokens.expires_at, _google_email(reply.get("id_token")))


def google_refresh(opener: Opener, client_id: str, secret: str, refresh: str) -> Tokens:
    reply = call(opener, "POST", GOOGLE_TOKEN, form={"client_id": client_id, "client_secret": secret, "refresh_token": refresh,
                                                     "grant_type": "refresh_token"})
    tokens = _token_reply(reply)
    return Tokens(tokens.access, tokens.refresh or refresh, tokens.expires_at)


def google_list(opener: Opener, token: str, time_min: str, time_max: str) -> list[External]:
    out: list[External] = []
    page: str | None = None
    for _ in range(MAX_PAGES):
        query = {"timeMin": time_min, "timeMax": time_max, "singleEvents": "true", "orderBy": "startTime", "maxResults": "250"}
        if page:
            query["pageToken"] = page
        reply = call(opener, "GET", GOOGLE_EVENTS, token=token, query=query)
        for item in reply.get("items") or [] if isinstance(reply, dict) else []:
            if not isinstance(item, dict) or item.get("status") == "cancelled" or not item.get("id"):
                continue
            start, end = item.get("start") or {}, item.get("end") or {}
            all_day = "date" in start
            out.append(External(_clean(item["id"], 200), _clean(item.get("summary")) or "(No title)",
                                "" if all_day else _utc(start.get("dateTime")), "" if all_day else _utc(end.get("dateTime")),
                                all_day, str(start.get("date", ""))[:10] if all_day else "", str(end.get("date", ""))[:10] if all_day else "",
                                str(item.get("htmlLink") or "")[:500] if str(item.get("htmlLink") or "").startswith("https://") else ""))
        page = reply.get("nextPageToken") if isinstance(reply, dict) else None
        if not page:
            break
    return out


def google_body(event: dict[str, Any]) -> dict[str, Any]:
    """A Solwise event as Google's event resource (in the event's own timezone)."""
    body: dict[str, Any] = {"summary": event["title"], "description": (event.get("notes") or "")
                            + ("\n\n" if event.get("notes") else "") + "Added from Solwise."}
    if event["all_day"]:
        from datetime import date, timedelta
        day = date.fromisoformat(event["date"])
        body["start"], body["end"] = {"date": day.isoformat()}, {"date": (day + timedelta(days=1)).isoformat()}
    else:
        end = event.get("end_time") or ""
        if not end:   # Google needs an end time, and Solwise never makes one up: the caller asks the owner first
            raise ProviderError("needs_end")
        body["start"] = {"dateTime": f"{event['date']}T{event['start_time']}:00", "timeZone": event["timezone"]}
        body["end"] = {"dateTime": f"{event['date']}T{end}:00", "timeZone": event["timezone"]}
    return body


def google_insert(opener: Opener, token: str, event: dict[str, Any]) -> str:
    reply = call(opener, "POST", GOOGLE_EVENTS, token=token, body=google_body(event))
    if not isinstance(reply, dict) or not isinstance(reply.get("id"), str):
        raise ProviderError("malformed")
    return reply["id"]


def google_update(opener: Opener, token: str, external_id: str, event: dict[str, Any]) -> None:
    call(opener, "PATCH", f"{GOOGLE_EVENTS}/{urllib.parse.quote(external_id, safe='')}", token=token, body=google_body(event))


def google_delete(opener: Opener, token: str, external_id: str) -> None:
    try:
        call(opener, "DELETE", f"{GOOGLE_EVENTS}/{urllib.parse.quote(external_id, safe='')}", token=token)
    except ProviderError as error:
        if error.code != "not_found":   # already gone from Google: that is what was asked
            raise


def google_revoke(opener: Opener, token: str) -> None:
    call(opener, "POST", GOOGLE_REVOKE, form={"token": token})


# ---------------------------------------------------------------- Gmail (outreach tab, 2026-11-21)
# A separate consent from Calendar: connecting Calendar never grants sending, and this asks for sending only.

GMAIL_SCOPES = "openid email https://www.googleapis.com/auth/gmail.send"
GMAIL_SEND = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


def gmail_auth_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    return GOOGLE_AUTH + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": GMAIL_SCOPES,
        "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256"})


def gmail_exchange(opener: Opener, client_id: str, secret: str, code: str, redirect_uri: str, verifier: str) -> Tokens:
    reply = call(opener, "POST", GOOGLE_TOKEN, form={"client_id": client_id, "client_secret": secret, "code": code,
                                                     "redirect_uri": redirect_uri, "grant_type": "authorization_code",
                                                     "code_verifier": verifier})
    tokens = _token_reply(reply)
    if "gmail.send" not in str(reply.get("scope", "")):
        raise ProviderError("denied")   # the owner unticked sending on Google's screen
    return Tokens(tokens.access, tokens.refresh, tokens.expires_at, _google_email(reply.get("id_token")))


def gmail_send(opener: Opener, token: str, raw_b64url: str) -> str:
    return gmail_send_thread(opener, token, raw_b64url)[0]


def gmail_send_thread(opener: Opener, token: str, raw_b64url: str, thread_id: str = "") -> tuple[str, str]:
    """(message id, thread id). With thread_id, the message joins that thread in the sender's Gmail (2026-11-26)."""
    body = {"raw": raw_b64url, **({"threadId": thread_id} if thread_id else {})}
    reply = call(opener, "POST", GMAIL_SEND, token=token, body=body)
    if not isinstance(reply, dict) or not isinstance(reply.get("id"), str):
        raise ProviderError("malformed")
    return reply["id"], str(reply.get("threadId") or "")


# ---------------------------------------------------------------- Calendly

def calendly_auth_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    return CALENDLY_AUTH + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def calendly_exchange(opener: Opener, client_id: str, secret: str, code: str, redirect_uri: str, verifier: str) -> Tokens:
    tokens = _token_reply(call(opener, "POST", CALENDLY_TOKEN, form={
        "client_id": client_id, "client_secret": secret, "code": code, "redirect_uri": redirect_uri,
        "grant_type": "authorization_code", "code_verifier": verifier}))
    me = call(opener, "GET", f"{CALENDLY_API}/users/me", token=tokens.access)
    resource = me.get("resource") if isinstance(me, dict) else None
    if not isinstance(resource, dict) or not str(resource.get("uri", "")).startswith(CALENDLY_API + "/users/"):
        raise ProviderError("malformed")
    return Tokens(tokens.access, tokens.refresh, tokens.expires_at, _clean(resource.get("email") or resource.get("name"), 120),
                  resource["uri"])


def calendly_refresh(opener: Opener, client_id: str, secret: str, refresh: str) -> Tokens:
    tokens = _token_reply(call(opener, "POST", CALENDLY_TOKEN, form={"client_id": client_id, "client_secret": secret,
                                                                    "refresh_token": refresh, "grant_type": "refresh_token"}))
    return Tokens(tokens.access, tokens.refresh or refresh, tokens.expires_at)


def _calendly_pages(opener: Opener, token: str, url: str, query: dict[str, str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    next_url: str | None = url
    params: dict[str, str] | None = query
    for _ in range(MAX_PAGES):
        reply = call(opener, "GET", next_url, token=token, query=params)
        out += [i for i in (reply.get("collection") or [] if isinstance(reply, dict) else []) if isinstance(i, dict)]
        page = (reply.get("pagination") or {}) if isinstance(reply, dict) else {}
        next_url, params = page.get("next_page"), None
        if not next_url or not str(next_url).startswith(CALENDLY_API + "/"):
            break
    return out


def calendly_meetings(opener: Opener, token: str, user_uri: str, time_min: str, time_max: str) -> list[External]:
    items = _calendly_pages(opener, token, f"{CALENDLY_API}/scheduled_events",
                            {"user": user_uri, "min_start_time": time_min, "max_start_time": time_max, "status": "active",
                             "count": "100", "sort": "start_time:asc"})
    return [External(_clean(i.get("uri"), 200), _clean(i.get("name")) or "Calendly meeting", _utc(i.get("start_time")),
                     _utc(i.get("end_time")), False, "", "", "") for i in items if i.get("uri") and _utc(i.get("start_time"))]


def calendly_links(opener: Opener, token: str, user_uri: str) -> list[dict[str, Any]]:
    items = _calendly_pages(opener, token, f"{CALENDLY_API}/event_types", {"user": user_uri, "active": "true", "count": "100"})
    out = []
    for i in items:
        url = str(i.get("scheduling_url") or "")
        if url.startswith("https://calendly.com/") and i.get("active", True):
            out.append({"name": _clean(i.get("name")) or "Booking link", "url": url[:300],
                        "minutes": i.get("duration") if isinstance(i.get("duration"), int) else None})
    return out[:30]


def calendly_revoke(opener: Opener, client_id: str, secret: str, token: str) -> None:
    call(opener, "POST", CALENDLY_REVOKE, form={"client_id": client_id, "client_secret": secret, "token": token})
