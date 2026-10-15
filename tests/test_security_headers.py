"""Security review (2026-10-15): a tester saw a macOS Safari notification "13 Viruses Detected! from solwise.org". The review
found no notification, push or service-worker code in Solwise and no difference between the live site and this repository,
but every response went out without browser security headers. These tests pin the headers: only Solwise's own scripts (and
Cloudflare's analytics beacon, added at Cloudflare's edge) may run, inline scripts only with this response's nonce, and the
site can never be framed by another site."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_auth import make_app

TEMPLATES = Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates"
STATIC = Path(__file__).parents[1] / "src" / "gambit" / "web" / "static"


@pytest.fixture
def client(tmp_path):
    app, _holder = make_app(tmp_path)
    return app.test_client()


@pytest.mark.parametrize("path", ["/", "/login", "/signup", "/help", "/demo/apple", "/about", "/no-such-page"])
def test_every_page_carries_the_security_headers(client, path):
    r = client.get(path)
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "object-src 'none'" in csp and "frame-ancestors 'none'" in csp
    assert "form-action 'self'" in csp and "base-uri 'self'" in csp
    scripts = re.search(r"script-src ([^;]+)", csp).group(1).split()
    assert scripts[0] == "'self'" and scripts[1].startswith("'nonce-") and scripts[2:] == ["https://static.cloudflareinsights.com"]
    assert "'unsafe-inline'" not in scripts and "'unsafe-eval'" not in scripts and "*" not in csp
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


@pytest.mark.parametrize("path", ["/", "/help", "/signup", "/start"])
def test_every_inline_script_carries_this_responses_nonce(client, path):
    r = client.get(path)
    nonce = re.search(r"'nonce-([^']+)'", r.headers["Content-Security-Policy"]).group(1)
    page = r.get_data(as_text=True)
    inline = re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", page)
    assert inline and all(f'nonce="{nonce}"' in attrs for attrs in inline)


def test_the_nonce_changes_on_every_response(client):
    first, second = (re.search(r"'nonce-([^']+)'", client.get("/").headers["Content-Security-Policy"]).group(1) for _ in range(2))
    assert first != second and len(first) >= 20


def test_no_template_has_an_inline_script_without_the_nonce_or_an_inline_event_handler():
    for page in TEMPLATES.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        for attrs in re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", text):
            assert 'nonce="{{ csp_nonce }}"' in attrs, page.name
        assert not re.search(r"\son(click|load|submit|change|input|error|mouseover)=", text), page.name


def test_solwise_never_asks_for_notifications_or_installs_a_service_worker():
    code = "\n".join(p.read_text(encoding="utf-8") for p in [*STATIC.glob("*.js"), *TEMPLATES.glob("*.html")])
    for api in ("Notification", "serviceWorker", "PushManager", "requestPermission", "showNotification"):
        assert api not in code, api


def test_no_page_loads_a_script_style_or_frame_from_another_site():
    for page in TEMPLATES.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        assert not re.search(r'<(script|link|iframe|img)[^>]+(src|href)="(https?:)?//', text), page.name
