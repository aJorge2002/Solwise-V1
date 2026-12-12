"""Template scans for the migrated UI templates (spec 14). MIGRATED grows each phase."""

from __future__ import annotations

import re
from pathlib import Path

from html import unescape

import pytest
from ui_helpers import copy_text

TEMPLATES = Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates"
MIGRATED = ["_ui.html", "agency/home.html", "agency/setup.html", "agency/client_new.html",
            "agency/more_client.html", "agency/more.html", "agency/_layout.html",
            "agency/index.html", "agency/find.html", "agency/client.html",
            "agency/inbox.html", "agency/conversation.html", "agency/answer.html", "agency/results.html", "agency/calls.html",
            "agency/appointments.html", "agency/appointment.html", "agency/book.html",
            "agency/email_list.html", "agency/contacts.html", "agency/contact.html",
            "agency/import.html", "agency/settings.html", "agency/pipeline.html",
            "agency/billing.html", "agency/invoice.html", "agency/money.html",
            "agency/ai_agents.html", "agency/chat.html", "agency/sol_replies.html", "agency/brand.html",
            "agency/booking.html", "agency/_booking_type_fields.html", "agency/forms.html", "agency/messaging.html",
            "agency/activity.html", "agency/approvals.html", "agency/health.html", "agency/usage.html", "agency/unmatched_email.html", "agency/templates.html", "agency/template_edit.html", "agency/agents.html", "agency/agent_edit.html", "agency/account_templates.html", "agency/account_template.html", "agency/plans.html", "agency/tiers.html", "agency/locked.html", "agency/rebilling.html", "agency/report.html", "agency/automations.html", "agency/automation.html", "agency/start.html", "agency/report_abuse.html", "agency/not_available.html",
            "agency/agents_hub.html", "agency/agent_page.html", "agency/outreach.html", "agency/_agent_drafts.html", "agency/_agent_actions.html", "agency/agent_new.html", "agency/_agent_form.html",
            "agency/_get_started.html"]   # Stage 2 (2026-11-27)   # 3f: every agency template

_JINJA = re.compile(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", re.DOTALL)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_SKIPPED = re.compile(r"<(code|pre)\b.*?</\1>", re.DOTALL | re.IGNORECASE)
_BUTTON_VALUE = re.compile(r"<input\b[^>]*\btype=\"(?:submit|button)\"[^>]*\bvalue=\"([^\"]*)\"", re.IGNORECASE)


def source(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


def copy_words(raw: str) -> str:
    """Visible copy: comments, code and pre dropped first, then Jinja dropped, attribute words and button values kept."""
    raw = _SKIPPED.sub(" ", _HTML_COMMENT.sub(" ", raw))
    values = [unescape(v) for v in _BUTTON_VALUE.findall(_JINJA.sub(" ", raw))]
    return copy_text(raw) + " " + " ".join(values)


def dashes_in(raw: str) -> list[str]:
    words = copy_words(raw)
    return [d for d in ("-", "–", "—") if d in words]


def test_dash_scan_skips_pre_and_catches_visible_dashes():
    assert dashes_in("<p>Plain words</p><pre>a-b</pre><code>c-d</code>") == []
    assert dashes_in("<p>Not plain-words</p>") == ["-"]
    assert dashes_in('<input type="submit" value="Re&#45;send">') == ["-"]
    assert dashes_in("<p>one — two</p>") == ["—"]


@pytest.mark.parametrize("name", MIGRATED)
def test_migrated_templates_have_no_dashes_in_copy(name):
    assert dashes_in(source(name)) == [], f"{name}: dash in copy"


@pytest.mark.parametrize("name", MIGRATED)
def test_migrated_templates_have_no_inline_script_handlers_or_style(name):
    text = _SKIPPED.sub(" ", source(name))
    for attrs in re.findall(r"<script\b([^>]*)>", text):
        assert "src=" in attrs or "nonce=" in attrs, f"{name}: inline script"
    plain = _JINJA.sub(" ", text)
    assert not re.search(r"\son[a-z]+=", plain), f"{name}: on* attribute"
    for value in re.findall(r"\bstyle=\"([^\"]*)\"", text):
        assert value.strip().startswith("--ui-brand:"), f"{name}: style attribute {value!r}"


@pytest.mark.parametrize("name", MIGRATED)
def test_every_icon_a_migrated_template_uses_exists(name):
    have = set()
    for icons in ("_icons.html", "_icons_app.html"):
        have |= set(re.findall(r"<symbol\b[^>]*\bid=\"([^\"]+)\"", source(icons)))
    used = set(re.findall(r"['\"#](i-[a-z0-9-]+)", source(name)))
    # F14b (2.7): the layout's icons come from ui_nav in Python (checked in test_ui_components), so a template may use none
    assert used <= have, f"{name}: missing symbols {sorted(used - have)}"


def test_every_agency_template_is_migrated():   # 3f (spec 16): nothing left on the old classes
    names = {f"agency/{p.name}" for p in (TEMPLATES / "agency").glob("*.html")}
    assert names <= set(MIGRATED), sorted(names - set(MIGRATED))
