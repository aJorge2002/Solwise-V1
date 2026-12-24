"""Who can reach Discover in every mode, and what the page does when its files or a plan are not as they should be (security review 1,
2026-12-23). The day edge, more than 200 saved, two presses at once and a damaged file are here too."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing

import pytest
from opportunity_fixtures import DAY, FakeHttp, build, freeze_day
from test_agency_tiers_checkout import owner_of_new_agency, tier_env
from test_agency_tiers_gate import give
from test_agency_web import AgencyEnv
from test_discover_web import INTERN, PAGE, page, post, rows, seen
from test_outreach_web import OutEnv

from gambit.opportunities.catalog import Catalog, local_day

GETS = (PAGE, f"{PAGE}/you", f"{PAGE}?for=business")
POSTS = (("save", {"op": "save", "id": INTERN}), ("matching", {"op": "on"}), ("you", {"skill": "python"}), ("searches", {"op": "keep", "back": "type=grant"}), ("progress", {"id": INTERN, "stage": "applied"}), ("resume", {"resume": "x"}))


@pytest.fixture(autouse=True)
def the_day(monkeypatch):
    freeze_day(monkeypatch)


@pytest.fixture
def opp(tmp_path):
    build(tmp_path / "opportunities.db", FakeHttp())
    return {"GAMBIT_OPPORTUNITIES_DB": str(tmp_path / "opportunities.db")}


def token(client):
    with client.session_transaction() as s:
        return s["csrf"]


def codes(client, csrf="", headers=None):
    return [client.get(u, headers=headers).status_code for u in GETS], [client.post(f"{PAGE}/{u}", data={"csrf": csrf, **d}, headers=headers).status_code for u, d in POSTS]


def test_with_accounts_off_there_is_no_discover(tmp_path, opp):
    gets, posts = codes(AgencyEnv(tmp_path, extra_env=opp, auth=False).app.test_client())
    assert set(gets) == {404} and set(posts) <= {404, 403, 400}


def test_signed_out_and_without_the_access_code_nothing_opens(tmp_path, opp):
    gets, posts = codes(OutEnv(tmp_path, opp).app.test_client())
    assert set(gets) == {302} and not {200, 303} & set(posts)
    waiting = OutEnv(tmp_path, {**opp, "GAMBIT_ACCESS_CODE": "abc"}).signed_in("new@test.co")
    gets, posts = codes(waiting, token(waiting))
    assert 200 not in gets and not {200, 303} & set(posts)


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}])
def test_a_press_from_elsewhere_is_refused(tmp_path, opp, headers):
    c = OutEnv(tmp_path, opp).signed_in("solo@test.co")
    c.get(PAGE)
    assert set(codes(c, token(c), headers)[1]) == {403}
    assert set(codes(c)[1]) == {403}     # no token


@pytest.fixture
def paid(tmp_path, opp):
    return tier_env(tmp_path, {**opp, "GAMBIT_OUTREACH_MODE": "demo", "GAMBIT_OUTREACH_OUTBOX_DIR": str(tmp_path / "ob")})


def test_without_a_plan_discover_leads_to_the_plans(paid):
    c = paid.signed_in("nobody@test.co")
    gets, posts = codes(c, token(c))
    assert set(gets) == {302} and "/pricing" in c.get(PAGE).headers["Location"] and not {200} & set(posts)


def test_staff_of_an_agency_with_a_plan_can_open_what_the_menu_offers(paid):
    _, agency, uid = owner_of_new_agency(paid)
    give(paid, uid, "solwise")
    paid.svc.add_member(agency, "pat@bright.example", "staff")
    pat = paid.signed_in("pat@bright.example")
    assert f'href="{PAGE}"' in pat.get("/agency").get_data(as_text=True)
    assert pat.get("/work/outreach").status_code == 200 and pat.get(f"{PAGE}?for=research").status_code == 200


def test_after_a_plan_ends_what_was_kept_can_still_be_removed_and_nothing_new_made(paid):
    from test_billing import stripe_sub  # noqa: F401 - the same gateway fixtures

    from gambit.billing.sync import reconcile
    boss, _, uid = owner_of_new_agency(paid)
    give(paid, uid, "solwise")
    csrf = token(boss)
    store = paid.app.extensions["discover_store"]()
    press = lambda url, **form: boss.post(f"{PAGE}/{url}", data={"csrf": csrf, **form})  # noqa: E731
    assert press("save", op="save", id=INTERN).status_code == 303 and press("matching", op="on").status_code == 303 and press("searches", op="keep", back="type=grant").status_code == 303
    paid.gateway().subscriptions[f"sub_{uid}"]["status"] = "canceled"
    reconcile(paid.billing.store, paid.gateway(), f"sub_{uid}")
    press("matching", op="on"), press("save", op="save", id="somethingelse")
    assert press("matching", op="off").status_code == 303 and not store.prefs(uid).matching
    kept = store.searches(uid)[0]["id"]
    assert press("searches", op="drop", search=str(kept)).status_code == 303 and store.searches(uid) == []
    assert press("save", op="unsave", id=INTERN).status_code == 303 and store.saved(uid) == []
    assert press("save", op="save", id=INTERN).status_code != 303 and store.saved(uid) == []
    answer = boss.post(f"{PAGE}/save", data={"csrf": csrf, "op": "save", "id": INTERN}, headers={"Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin"})
    assert answer.status_code == 402 and answer.get_json()["message"] and answer.get_json()["url"].startswith("/")   # what discover.js shows


# ---- the files

@pytest.fixture
def env(tmp_path, opp):
    e = OutEnv(tmp_path, opp)
    e.app.testing, e.app.config["PROPAGATE_EXCEPTIONS"] = False, False
    return e


def damage(path, how):
    for extra in ("-wal", "-shm"):
        path.with_name(path.name + extra).unlink(missing_ok=True)
    if how == "garbage":
        path.write_bytes(b"garbage " * 4000)
    elif how == "empty":
        path.write_bytes(b"")
    elif how == "cut":
        data = path.read_bytes()
        path.write_bytes(data[:len(data) // 3])
    else:
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("ALTER TABLE opportunities RENAME COLUMN facts TO facts_v1")


@pytest.mark.parametrize("how", ["garbage", "empty", "cut", "renamed"])
def test_a_damaged_catalogue_says_so_and_still_shows_what_was_saved(env, tmp_path, how):
    c = env.signed_in("solo@test.co")
    post(env, c, f"{PAGE}/save", op="save", id=INTERN)
    with closing(sqlite3.connect(tmp_path / "opportunities.db")) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    damage(tmp_path / "opportunities.db", how)
    words = seen(page(c))
    assert "cannot load research and science opportunities" in words
    assert "Computational Biology Intern" in words
    assert c.get("/workspace").status_code == 200 and c.get(f"{PAGE}?for=business").status_code == 200 and c.get(f"{PAGE}/you").status_code == 200


def test_a_damaged_leads_file_breaks_only_leads(env, tmp_path):
    c = env.signed_in("solo@test.co")
    damage(tmp_path / "outreach.db", "garbage")
    assert [c.get(u).status_code for u in ("/workspace", "/account", "/help")] == [200, 200, 200]


def test_more_than_two_hundred_saved_are_all_shown_as_what_they_are(env, tmp_path):
    from test_opportunities_robust import science

    from gambit.opportunities import sync
    http = FakeHttp()
    http.greenhouse = {"jobs": [science(n) for n in range(1, 261)]}
    cat = Catalog(tmp_path / "opportunities.db")
    assert sync.run(cat, http, today=DAY, boards=(("greenhouse", "big", "Big Lab"),), only="boards")[0].ok
    c, store = env.signed_in("solo@test.co"), env.app.extensions["discover_store"]()
    c.get(PAGE)
    owner = "id-solo@test.co"
    big = [o for o in cat.all() if o["org"] == "Big Lab"]
    assert len(big) == 260
    for o in big:
        store.save(owner, o)
    html = page(c, f"{PAGE}?saved=1")
    assert len(rows(html)) == 260 and "No longer in the list" not in html


def test_two_presses_at_once_both_count(env):
    store = env.app.extensions["discover_store"]()
    from dataclasses import replace
    skills = ["python", "sql", "pcr", "crispr", "docker", "git", "matlab", "java"]
    threads = [threading.Thread(target=store.change_prefs, args=("solo", lambda p, k=k: replace(p, removed=(*p.removed, k)))) for k in skills]
    [t.start() for t in threads], [t.join() for t in threads]
    assert set(store.prefs("solo").removed) == set(skills)


def test_an_address_with_too_many_parts_is_only_ignored(env):
    c = env.signed_in("solo@test.co")
    r = post(env, c, f"{PAGE}/save", op="save", id=INTERN, back="&".join(f"about=x{n}" for n in range(300)))
    assert r.status_code == 303 and r.headers["Location"].endswith(PAGE)


def test_looking_from_another_site_does_not_mark_a_kept_search_as_seen(env):
    c, store = env.signed_in("solo@test.co"), env.app.extensions["discover_store"]()
    post(env, c, f"{PAGE}/searches", op="keep", back="type=grant")
    kept = store.searches("id-solo@test.co")[0]
    store.looked("id-solo@test.co", kept["id"], "2020-01-01")
    c.get(f"{PAGE}?type=grant", headers={"Sec-Fetch-Site": "cross-site"})
    assert store.searches("id-solo@test.co")[0]["looked_at"] == "2020-01-01"
    c.get(f"{PAGE}?type=grant", headers={"Sec-Fetch-Site": "same-origin"})
    assert store.searches("id-solo@test.co")[0]["looked_at"] > "2020-01-01"


def test_a_notice_stays_until_its_closing_day_is_over_in_california(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    from opportunity_fixtures import grant
    http = FakeHttp()
    http.grants = [grant(1, "Genomics Program", "<p>Genomics research.</p>", close="12/23/2026")]
    build(tmp_path / "opportunities.db", http, sources="grants_gov")
    half_past_four = datetime(2026, 12, 24, 0, 30, tzinfo=timezone.utc)      # 4:30 pm on December 23 in California
    freeze_day(monkeypatch, local_day(half_past_four))
    c = OutEnv(tmp_path, {"GAMBIT_OPPORTUNITIES_DB": str(tmp_path / "opportunities.db")}).signed_in("solo@test.co")
    assert "Closes Dec 23, 2026, today" in seen(page(c))


def test_see_all_says_how_many_there_really_are(env, tmp_path):
    from opportunity_fixtures import grant

    from gambit.opportunities import sync
    http = FakeHttp()
    http.grants = [grant(n, f"Genomics Program {n}", "<p>Genomics research.</p>") for n in range(1, 71)]
    sync.run(Catalog(tmp_path / "opportunities.db"), http, today=DAY, only="grants_gov")
    c = env.signed_in("solo@test.co")
    html = page(c, f"{PAGE}?type=grant")
    import re
    said = re.search(r'href="([^"]+)"[^>]*>See all (\d+) from National Institutes of Health', html)
    assert said and int(said[2]) == 70
    found = re.search(r'data-say="([\d,]+) results', page(c, said[1].replace("&amp;", "&")))
    assert found and int(found[1]) == 70


def test_a_sync_while_pages_are_read_breaks_none(env, tmp_path):
    from gambit.opportunities import sync
    c, bad, stop = env.signed_in("solo@test.co"), [], threading.Event()

    def write():
        for n in range(6):
            http = FakeHttp()
            http.greenhouse["jobs"][0]["title"] = f"Computational Biology Intern {n}"
            sync.run(Catalog(tmp_path / "opportunities.db"), http, today=DAY, only="boards", boards=(("greenhouse", "westbridge", "Westbridge Test Bio"),))
        stop.set()
    worker = threading.Thread(target=write)
    worker.start()
    while not stop.is_set():
        bad += [r.status_code for u in (PAGE, f"{PAGE}?about=genomics") if (r := c.get(u)).status_code != 200]
    worker.join()
    assert bad == []
