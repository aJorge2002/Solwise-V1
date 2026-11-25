"""Connected calendars (2026-10-20): Google Calendar two-way on request, Calendly booked meetings and booking links. A fake
opener stands in for both providers: no test touches the network, and every call is recorded."""

from __future__ import annotations

import base64
import io
import json
import re
import sqlite3
import urllib.error
import urllib.parse
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet
from test_auth import AUTH_ENV, FakeAuthClient
from test_financial_upload_web import FinEnv, text

from gambit.integrations.store import IntegrationsStore
from gambit.web.app import DeploymentConfigurationError, create_app
from gambit.workspace.store import WorkspaceStore

KEY = Fernet.generate_key().decode()
SETTINGS = {"GAMBIT_INTEGRATIONS_KEY": KEY, "GOOGLE_OAUTH_CLIENT_ID": "g-id", "GOOGLE_OAUTH_CLIENT_SECRET": "g-secret",
            "CALENDLY_OAUTH_CLIENT_ID": "c-id", "CALENDLY_OAUTH_CLIENT_SECRET": "c-secret"}
LA = "America/Los_Angeles"
TODAY = date.today()
DAY1 = (TODAY + timedelta(days=15)).isoformat()    # inside the refresh window (60 days ahead)
DAY2 = (TODAY + timedelta(days=17)).isoformat()
SOON = (TODAY + timedelta(days=3)).isoformat()     # inside the assistant's two-week view


def id_token(email):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email, "email_verified": True}).encode()).decode().rstrip("=")
    return f"x.{payload}.y"


class Reply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return json.dumps(self.data).encode() if self.data is not None else b""


class Provider:
    """Answers like Google and Calendly would. ``fail`` maps (method, path) -> HTTP status for the next calls."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.fail: dict[tuple[str, str], int] = {}
        self.google_events = [
            {"id": "g1", "summary": "Dentist", "status": "confirmed", "htmlLink": "https://calendar.google.com/event?eid=g1",
             "start": {"dateTime": f"{DAY1}T17:00:00Z"}, "end": {"dateTime": f"{DAY1}T18:00:00Z"}},
            {"id": "g2", "summary": "Trade fair", "start": {"date": DAY1}, "end": {"date": DAY2}},
            {"id": "g3", "summary": "Cancelled thing", "status": "cancelled", "start": {"date": DAY1}, "end": {"date": DAY2}}]
        self.inserted = 0

    def __call__(self, request, timeout=None):
        parts = urllib.parse.urlsplit(request.full_url)
        body = request.data.decode() if request.data else ""
        fields = dict(urllib.parse.parse_qsl(body)) if "x-www-form-urlencoded" in (request.headers.get("Content-type") or "") else (
            json.loads(body) if body else {})
        key = (request.get_method(), parts.netloc + parts.path)
        self.calls.append((key[0], key[1], fields))
        status = self.fail.pop(key, None)
        if status:
            raise urllib.error.HTTPError(request.full_url, status, "x", {}, io.BytesIO(b"{}"))
        if key == ("POST", "oauth2.googleapis.com/token"):
            if fields.get("grant_type") == "refresh_token":
                return Reply({"access_token": "g-access-2", "expires_in": 3600})
            return Reply({"access_token": "g-access-SECRET", "refresh_token": "g-refresh-SECRET", "expires_in": 3600,
                          "scope": "openid email https://www.googleapis.com/auth/calendar.events", "id_token": id_token("owner@gmail.test")})
        if key == ("GET", "www.googleapis.com/calendar/v3/calendars/primary/events"):
            return Reply({"items": self.google_events})
        if key == ("POST", "www.googleapis.com/calendar/v3/calendars/primary/events"):
            self.inserted += 1
            return Reply({"id": f"pushed{self.inserted}"})
        if key[0] in ("PATCH", "DELETE") and key[1].startswith("www.googleapis.com/calendar/v3/calendars/primary/events/"):
            return Reply({"id": key[1].rsplit("/", 1)[1]} if key[0] == "PATCH" else None)
        if key == ("POST", "oauth2.googleapis.com/revoke") or key == ("POST", "auth.calendly.com/oauth/revoke"):
            return Reply(None)
        if key == ("POST", "auth.calendly.com/oauth/token"):
            return Reply({"access_token": "c-access-SECRET", "refresh_token": "c-refresh", "expires_in": 7200})
        if key == ("GET", "api.calendly.com/users/me"):
            return Reply({"resource": {"uri": "https://api.calendly.com/users/U1", "email": "owner@calendly.test", "name": "Owner"}})
        if key == ("GET", "api.calendly.com/scheduled_events"):
            return Reply({"collection": [{"uri": "https://api.calendly.com/scheduled_events/E1", "name": "Intro call with a lead",
                                          "start_time": f"{SOON}T16:00:00.000000Z", "end_time": f"{SOON}T16:30:00.000000Z"}],
                          "pagination": {"next_page": None}})
        if key == ("GET", "api.calendly.com/event_types"):
            return Reply({"collection": [{"name": "30 Minute Meeting", "duration": 30, "active": True,
                                          "scheduling_url": "https://calendly.com/owner/30min"}], "pagination": {}})
        raise AssertionError(f"unexpected call {key}")


class CalEnv(FinEnv):
    def __init__(self, tmp_path, settings=SETTINGS):
        self.provider = Provider()
        self.settings = dict(settings)
        super().__init__(tmp_path)

    def build(self):
        holder: dict = {}

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        self.app = create_app(
            db_path=str(self.tmp_path / "live.db"), demo_db_path=str(self.tmp_path / "demo.db"),
            books_db_path=str(self.tmp_path / "books.db"), ai_db_path=str(self.tmp_path / "ai.db"),
            auth_client_factory=auth_factory, client_factory=lambda key: self.model, calendar_opener=self.provider,
            environ={**AUTH_ENV, "GROQ_API_KEY": "gsk_FAKE_TEST_KEY", "GAMBIT_AUTO_SAVE": "off", **self.settings})
        self.app.testing = True


@pytest.fixture
def env(tmp_path):
    return CalEnv(tmp_path)


def signed_in(env, email="alice@test.co"):
    client = env.signed_in(email)
    client.post("/work/settings", data={"csrf": env.csrf(client), "timezone": LA})
    return client


def connect(env, client, provider="google"):
    start = client.post(f"/work/connections/{provider}/connect", data={"csrf": env.csrf(client)})
    assert start.status_code == 302
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(start.headers["Location"]).query))
    return client.get(f"/work/connections/{provider}/callback", query_string={"state": query["state"], "code": "the-code"}), query


def owner(email="alice@test.co"):
    return f"id-{email}"


def store():
    return IntegrationsStore(KEY)


# ---------------------------------------------------------------- offered only when set up

def test_without_settings_nothing_is_offered_and_nothing_can_be_connected(tmp_path):
    env = CalEnv(tmp_path, settings={})
    client = signed_in(env)
    page = text(client.get("/work/connections"))
    assert page.count("Not set up on this server") == 2 and "Connect Google Calendar</button>" not in page
    assert client.post("/work/connections/google/connect", data={"csrf": env.csrf(client)}).status_code == 404
    assert env.provider.calls == []


def test_a_half_set_or_invalid_setting_stops_startup(tmp_path):
    for bad in ({"GOOGLE_OAUTH_CLIENT_ID": "only-the-id", "GAMBIT_INTEGRATIONS_KEY": KEY}, {"GAMBIT_INTEGRATIONS_KEY": "not-a-key"}):
        with pytest.raises(DeploymentConfigurationError):
            CalEnv(tmp_path, settings=bad)


# ---------------------------------------------------------------- connecting Google

def test_connecting_google_uses_pkce_a_one_time_state_and_saves_only_encrypted_tokens(env):
    client = signed_in(env)
    done, query = connect(env, client)
    assert query["access_type"] == "offline" and query["code_challenge_method"] == "S256" and "calendar.events" in query["scope"]
    assert done.status_code == 302 and done.headers["Location"].endswith("/work/calendar")
    exchange = next(f for m, u, f in env.provider.calls if u == "oauth2.googleapis.com/token")
    assert exchange["code"] == "the-code" and len(exchange["code_verifier"]) >= 43 and exchange["redirect_uri"].endswith(
        "/work/connections/google/callback")
    connection = store().connection(owner(), "google")
    assert connection["account"] == "owner@gmail.test" and connection["status"] == "ok"
    with sqlite3.connect(store().path) as conn:
        raw = " ".join(str(v) for row in conn.execute("SELECT * FROM connections") for v in row)
    assert "SECRET" not in raw   # sealed with the server's key
    assert "connected as owner@gmail.test" in text(client.get("/work/calendar"))   # the notice after connecting


def test_a_wrong_or_replayed_state_connects_nothing(env):
    client = signed_in(env)
    client.post("/work/connections/google/connect", data={"csrf": env.csrf(client)})
    forged = client.get("/work/connections/google/callback", query_string={"state": "forged", "code": "x"})
    assert forged.status_code == 302 and store().connection(owner(), "google") is None
    done, query = connect(env, client)
    replay = client.get("/work/connections/google/callback", query_string={"state": query["state"], "code": "again"})
    assert sum(1 for m, u, f in env.provider.calls if u == "oauth2.googleapis.com/token") == 1   # the state worked once only
    assert replay.status_code == 302


# ---------------------------------------------------------------- reading: only on request, shown in local time

def test_google_events_appear_in_local_time_and_viewing_never_calls_google(env):
    client = signed_in(env)
    connect(env, client)
    before = len(env.provider.calls)
    week = text(client.get(f"/work/calendar?view=week&date={DAY1}"))
    assert len(env.provider.calls) == before   # a page view never calls out
    local = datetime.fromisoformat(f"{DAY1}T17:00:00+00:00").astimezone(ZoneInfo(LA))
    assert "Dentist" in week and f"{local.hour % 12 or 12} am" in week   # 17:00 UTC, in Los Angeles time
    assert "Trade fair" in week and "Cancelled thing" not in week and "Google Calendar (read only here)" in week
    client.post("/work/connections/google/refresh", data={"csrf": env.csrf(client)})
    assert len(env.provider.calls) == before + 1


def test_an_expired_token_is_refreshed_and_a_withdrawn_one_asks_to_reconnect(env):
    client = signed_in(env)
    connect(env, client)
    with sqlite3.connect(store().path) as conn:
        conn.execute("UPDATE connections SET expires_at = 0")
    client.post("/work/connections/google/refresh", data={"csrf": env.csrf(client)})
    assert any(f.get("grant_type") == "refresh_token" for m, u, f in env.provider.calls)
    with sqlite3.connect(store().path) as conn:
        conn.execute("UPDATE connections SET expires_at = 0")
    env.provider.fail[("POST", "oauth2.googleapis.com/token")] = 400   # invalid_grant
    client.post("/work/connections/google/refresh", data={"csrf": env.csrf(client)})
    assert store().connection(owner(), "google")["status"] == "reconnect"
    assert "Needs reconnecting" in text(client.get("/work/connections"))


# ---------------------------------------------------------------- writing: only on request, never twice

def _event(env, client, **extra):
    form = {"csrf": env.csrf(client), "title": "Pricing review", "date": DAY1, "start_time": "10:00", "end_time": "11:00",
            "timezone": LA, "request_key": "form-pricingreview0001", **extra}
    client.post("/work/calendar/events/new", data=form)
    return WorkspaceStore().events(owner(), DAY1, DAY1)[0]


def test_adding_to_google_happens_on_request_once_and_edits_offer_an_update(env):
    client = signed_in(env)
    connect(env, client)
    event = _event(env, client)
    assert not any(m == "POST" and u.endswith("/primary/events") for m, u, f in env.provider.calls)   # saving alone sends nothing
    page = text(client.get(f"/work/calendar/events/{event['id']}"))
    assert "Also add to Google Calendar" in page
    for _ in range(2):
        client.post(f"/work/calendar/events/{event['id']}/google", data={"csrf": env.csrf(client)})
    inserts = [f for m, u, f in env.provider.calls if m == "POST" and u.endswith("/primary/events")]
    assert len(inserts) == 1 and inserts[0]["start"] == {"dateTime": f"{DAY1}T10:00:00", "timeZone": LA}
    assert "On Google Calendar" in text(client.get(f"/work/calendar/events/{event['id']}"))
    client.post(f"/work/calendar/events/{event['id']}/edit", data={"csrf": env.csrf(client), "title": "Pricing review (moved)",
                                                                   "date": DAY1, "start_time": "13:00", "end_time": "14:00",
                                                                   "timezone": LA, "notes": ""})
    assert "Update on Google Calendar" in text(client.get(f"/work/calendar/events/{event['id']}"))
    client.post(f"/work/calendar/events/{event['id']}/google", data={"csrf": env.csrf(client)})
    assert [m for m, u, f in env.provider.calls if u.endswith("/primary/events/pushed1")] == ["PATCH"]
    client.post(f"/work/calendar/events/{event['id']}/delete", data={"csrf": env.csrf(client), "also_google": "1"})
    assert [m for m, u, f in env.provider.calls if u.endswith("/primary/events/pushed1")] == ["PATCH", "DELETE"]


def test_an_event_without_an_end_time_is_not_sent_and_the_owner_is_told_why(env):
    client = signed_in(env)
    connect(env, client)
    event = _event(env, client, end_time="", request_key="form-noendtime00000001")
    client.post(f"/work/calendar/events/{event['id']}/google", data={"csrf": env.csrf(client)})
    assert not any(m == "POST" and u.endswith("/primary/events") for m, u, f in env.provider.calls)
    assert "Google Calendar needs an end time" in text(client.get(f"/work/calendar/events/{event['id']}"))


# ---------------------------------------------------------------- Calendly

def test_calendly_meetings_and_booking_links_and_what_the_assistant_may_see(env):
    client = signed_in(env)
    done, query = connect(env, client, "calendly")
    assert done.status_code == 302 and query["code_challenge_method"] == "S256"
    week = text(client.get(f"/work/calendar?view=week&date={SOON}"))
    local = datetime.fromisoformat(f"{SOON}T16:00:00+00:00").astimezone(ZoneInfo(LA))
    assert "Intro call with a lead" in week and f"{local.hour % 12 or 12} am" in week   # 16:00 UTC, in Los Angeles time
    assert "30 Minute Meeting" in week and "https://calendly.com/owner/30min" in week and 'data-copy=' in week
    env.model.calls = []
    form = {"csrf": env.csrf(client), "text": "When am I free next week?", "conversation_id": "", "consent": "1"}

    class Model:
        usage = {"prompt_tokens": 1, "completion_tokens": 1}
        prompts = []

        def generate_json(self, system, prompt, **kwargs):
            self.prompts.append(prompt)
            return json.dumps({"blocks": [{"kind": "answer", "text": "Here is your week.", "uses": [], "calc_op": "none",
                                           "calc_figures": []}], "executes": False,
                               "proposal": {"type": "none", "title": "", "description": "", "tags": [], "goal": "", "rationale": "",
                                            "steps": [], "target_date": "", "tasks": [],
                                            "event": {"title": "", "date": "", "start_time": "", "end_time": "", "all_day": False, "notes": ""}}})
    model = Model()
    env.model = model
    env.build()
    client = env.signed_in("alice@test.co")
    client.post("/work/chat/send", data={**form, "csrf": env.csrf(client)}, headers={"Accept": "application/json"})
    sent = model.prompts[-1]
    assert "30 Minute Meeting" in sent and "Busy (Calendly)" in sent and "Intro call with a lead" not in sent   # never titles


# ---------------------------------------------------------------- privacy and other accounts

def test_another_account_sees_and_changes_nothing(env):
    alice = signed_in(env)
    connect(env, alice)
    event = _event(env, alice)
    bob = signed_in(env, "bob@test.co")
    assert "Dentist" not in text(bob.get(f"/work/calendar?view=week&date={DAY1}"))
    assert bob.post(f"/work/calendar/events/{event['id']}/google", data={"csrf": env.csrf(bob)}).status_code == 404
    assert bob.post("/work/connections/google/disconnect", data={"csrf": env.csrf(bob)}).status_code == 404
    assert store().connection(owner(), "google") is not None


def test_disconnect_and_delete_all_data_remove_access_and_copies(env):
    client = signed_in(env)
    connect(env, client)
    connect(env, client, "calendly")
    client.post("/work/connections/google/disconnect", data={"csrf": env.csrf(client)})
    assert ("POST", "oauth2.googleapis.com/revoke") in [(m, u) for m, u, f in env.provider.calls]
    assert store().connection(owner(), "google") is None and all(e["provider"] != "google" for e in store().events(owner()))
    client.post("/account/delete-data", data={"csrf": env.csrf(client), "confirm": "DELETE"})
    assert store().connection(owner(), "calendly") is None and store().events(owner()) == [] and store().links(owner()) == []
    assert ("POST", "auth.calendly.com/oauth/revoke") in [(m, u) for m, u, f in env.provider.calls]


def test_only_the_provider_hosts_can_be_called():
    from gambit.integrations.http import ProviderError, call
    with pytest.raises(ProviderError):
        call(lambda *a, **k: None, "GET", "https://evil.example/steal")
    with pytest.raises(ProviderError):
        call(lambda *a, **k: None, "GET", "http://www.googleapis.com/calendar")   # https only


def test_a_failed_connect_is_logged_where_production_shows_it(env, caplog):
    """2026-11-23 (live): Connect Gmail failed with invalid_client and nothing showed in the server log, because the failure
    was logged at INFO and production shows WARNING and up. A failed connect is a WARNING naming the provider and the error
    code only: never the code from the address, a token or the client secret."""
    import logging

    client = signed_in(env)
    env.provider.fail[("POST", "oauth2.googleapis.com/token")] = 401
    with caplog.at_level(logging.INFO):
        page, _query = connect(env, client)
    assert page.status_code == 302
    failures = [r for r in caplog.records if "failed" in r.getMessage().lower()]
    assert failures and all(r.levelno == logging.WARNING for r in failures)
    text = " ".join(r.getMessage() for r in failures)
    assert "auth" in text and "the-code" not in text and "SECRET" not in text
