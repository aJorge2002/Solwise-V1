"""Messaging in the web app (project 2): off by default, demo wiring, signed hooks, /healthz when the worker stalls."""

from __future__ import annotations

from test_auth import AUTH_ENV, FakeAuthClient

from gambit.messaging import verify
from gambit.web.app import create_app


def make(tmp_path, **env):
    holder = {}
    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
                     books_db_path=str(tmp_path / "books.db"), ai_db_path=str(tmp_path / "ai.db"),
                     auth_client_factory=lambda cfg: holder.setdefault("c", FakeAuthClient(cfg)),
                     environ={**AUTH_ENV, "GAMBIT_AUTO_SAVE": "off", "GAMBIT_CRM_DB_PATH": str(tmp_path / "crm.db"), **env})
    app.testing = True
    return app


def test_off_by_default_hooks_404(tmp_path):
    client = make(tmp_path).test_client()
    assert client.post("/hooks/twilio/sms", data={}).status_code == 404
    assert client.get("/healthz").status_code == 200


def test_demo_hook_accepts_fake_account_signature(tmp_path):
    app = make(tmp_path, GAMBIT_MESSAGING_MODE="demo")
    client = app.test_client()
    form = {"AccountSid": "ACfake", "MessageSid": "SM1", "From": "+15595550101", "To": "+15595550000", "Body": "hi"}
    sig = verify.twilio_signature("http://localhost/hooks/twilio/sms", form, "fake-token")
    assert client.post("/hooks/twilio/sms", data=form, headers={"X-Twilio-Signature": sig}).status_code == 200
    assert client.post("/hooks/twilio/sms", data=form, headers={"X-Twilio-Signature": "bad"}).status_code == 403


def test_healthz_503_when_live_worker_stale(tmp_path):
    from cryptography.fernet import Fernet
    app = make(tmp_path, GAMBIT_MESSAGING_MODE="live", GAMBIT_INTEGRATIONS_KEY=Fernet.generate_key().decode(),
               GAMBIT_SES_REPLY_DOMAIN="reply.example.com", GAMBIT_PUBLIC_URL="https://solwise.example",
               GAMBIT_MESSAGING_WORKER="off")
    client = app.test_client()
    assert client.get("/healthz").status_code == 503   # no heartbeat yet
    app.config["MESSAGING_RUNTIME"].worker._lease()
    assert client.get("/healthz").status_code == 200
