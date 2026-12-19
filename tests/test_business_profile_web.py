"""Business profile pages (2026-12-19): setup, editing, services, customer suggestions, supporting facts, the search
page and the explanations, through the real app with fictional owners. Demo mode, a temporary data folder, no network:
no page load searches, fetches or loads a model, and nothing is ever sent or queued."""

from __future__ import annotations

import html as htmllib
import re

import pytest
from test_outreach_web import OutEnv, text

from gambit.outreach.business_profile import DB_FILENAME, BusinessProfileStore

PROFILE = "/work/outreach/profile"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def page(client, url):
    response = client.get(url)
    assert response.status_code == 200, (url, response.status_code, text(response)[:300])
    return htmllib.unescape(text(response))


def pstore(env) -> BusinessProfileStore:
    return BusinessProfileStore(env.app.config["OUTREACH_STORE"]().path.with_name(DB_FILENAME))


def main_text(html_):
    """The words of the profile section of a page (tags dropped)."""
    body = html_[html_.find('class="bp"'):]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))


def owner(email):
    return f"id-{email}"


def revision(html_):
    found = re.search(r'name="revision" value="(\d+)"', html_)
    return found.group(1) if found else ""


def setup(env, client, csrf, **over):
    form = {"csrf": csrf, "revision": "", "about": "We service commercial heating and cooling systems.",
            "service_name": "Commercial HVAC maintenance",
            "service_description": "Preventive maintenance and repair of rooftop units for commercial buildings",
            "customer_types": ["business"], "delivery": ["onsite"], "areas": "Fresno, Clovis", "reach": "local",
            "opportunities": "both", "provider_type": "contractor", "team_size": "2-5", **over}
    response = client.post(f"{PROFILE}/setup", data=form)
    assert response.status_code == 303, text(response)[:600]
    return response.headers["Location"]


def test_every_page_is_private(env):
    client = env.app.test_client()
    for url in (PROFILE, f"{PROFILE}/edit", f"{PROFILE}/facts", f"{PROFILE}/find", f"{PROFILE}/services/new",
                f"{PROFILE}/services/V1", f"{PROFILE}/services/V1/customers", f"{PROFILE}/results/1"):
        assert client.get(url).status_code in (302, 401), url
    for url in (f"{PROFILE}/setup", f"{PROFILE}/save", f"{PROFILE}/find/preview", f"{PROFILE}/find/prospects",
                f"{PROFILE}/facts/add", f"{PROFILE}/services/V1/decide", f"{PROFILE}/services/V1/meaning"):
        assert client.post(url).status_code in (302, 400, 401, 403), url


def test_a_fresh_owner_sees_the_short_setup_and_every_page_renders(env):
    client = env.signed_in("hvac@test.co")
    csrf = env.csrf(client)
    first = page(client, PROFILE)
    assert "What do you do?" in first or "what you do" in first.lower()
    where = setup(env, client, csrf)
    assert "/services/V1/customers" in where
    customers = page(client, where)
    assert "Property management companies" in customers and "Strong category fit" in customers
    assert not re.search(r"\d\s*%", main_text(customers))   # no confidence numbers
    for url in (PROFILE, f"{PROFILE}/edit", f"{PROFILE}/facts", f"{PROFILE}/find", f"{PROFILE}/services/new",
                f"{PROFILE}/services/V1"):
        page(client, url)


def test_the_search_preview_is_a_post_and_keeps_the_token_out_of_the_address(env):
    client = env.signed_in("hvac@test.co")
    csrf = env.csrf(client)
    setup(env, client, csrf)
    find = page(client, f"{PROFILE}/find")
    assert 'formmethod="get"' not in find
    response = client.post(f"{PROFILE}/find/preview", data={"csrf": csrf, "services": ["V1"], "override_areas": "1",
                                                            "search_areas": "Visalia"})
    assert response.status_code == 200
    body = htmllib.unescape(text(response))
    assert "Visalia" in body and "This search" in body
    assert pstore(env).profile(owner("hvac@test.co"))["areas"] == ["Fresno", "Clovis"]   # never saved


def test_every_form_on_every_profile_page_carries_the_session_token_and_the_rendered_token_is_accepted(env):
    """2026-12-19 browser walkthrough: the pages imported the token macro without the page's context, so every form
    sent an empty token and was refused. Tests that typed the token in themselves could not see it."""
    client = env.signed_in("forms@test.co")
    first = page(client, PROFILE)
    with client.session_transaction() as sess:
        token = sess["csrf"]
    form = re.search(r'<form[^>]+id="setup-form".*?</form>', first, re.S).group(0)
    rendered = re.search(r'name="csrf" value="([^"]*)"', form).group(1)
    assert rendered == token and token
    fields = dict(re.findall(r'<input type="hidden" name="(csrf|revision)" value="([^"]*)"', form))
    response = client.post(f"{PROFILE}/setup", data={**fields, "service_name": "Audits", "areas": "Fresno",
                                                      "customer_types": "business"})
    assert response.status_code == 303 and pstore(env).profile(owner("forms@test.co"))
    for url in (PROFILE, f"{PROFILE}/edit", f"{PROFILE}/facts", f"{PROFILE}/find", f"{PROFILE}/services/new",
                f"{PROFILE}/services/V1", f"{PROFILE}/services/V1/customers"):
        html_ = page(client, url)
        posts = re.findall(r'<form[^>]*method="post".*?</form>', html_, re.S)
        assert posts, url
        for f in posts:
            assert f'name="csrf" value="{token}"' in f, (url, f[:200])
