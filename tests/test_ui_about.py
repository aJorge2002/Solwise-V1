"""The About page in five cards, with the archive and delete confirms (UI revamp phase 2, task 2.10; spec 4.6, 8.5)."""

from __future__ import annotations

from contextlib import closing

import pytest
from test_agency_web import AgencyEnv
from test_messaging_web import approved_number, staff_client
from ui_helpers import ClickPath, Node, card_of, find_card, find_main, forms, main_choices, parse, plain_text, text_links


@pytest.fixture
def menv(tmp_path):
    """Demo messaging: messaging, capture and money are on."""
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(menv):
    agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = menv.signed_in("owner@agency.com")
    actor = menv.owner_actor(owner, "owner@agency.com")
    c = menv.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    menv.svc.add_checklist_item(actor, agency, c, phase="free_week", title="Call them")
    return owner, agency, actor, c


def page(client, c) -> str:
    got = client.get(f"/agency/c/{c}/about")
    assert got.status_code == 200
    return got.get_data(as_text=True)


def h1(html: str) -> str:
    return plain_text(next(n for n in find_main(parse(html)).descendants() if n.tag == "h1"))


def card_headings(html: str) -> list[str]:
    cards = [n for n in find_main(parse(html)).descendants() if "ui-card" in n.classes]
    return [plain_text(next(h for h in n.descendants() if h.tag == "h2")) for n in cards]


def details_in(node: Node) -> list[Node]:
    return [n for n in node.descendants() if n.tag == "details"]


def summary_of(node: Node) -> str:
    return plain_text(next(c for c in node.elements() if c.tag == "summary"))


def closed(node: Node) -> bool:
    return "open" not in node.attrs


def inside(node: Node, tag: str) -> list[Node]:
    return [n for n in node.descendants() if n.tag == tag]


def form_to(html: str, url: str, action: str):
    [found] = [f for f in forms(html, url) if f.action == action]
    return found


def test_about_has_five_cards_for_an_owner(menv, world):
    owner, _agency, _actor, c = world
    html = page(owner, c)
    assert h1(html) == "About Valley Plumbing"
    assert card_headings(html) == ["Details", "Phone app for the owner", "Sales steps", "Template", "Archive or delete"]
    assert card_of(html, "Archive or delete").attrs["id"] == "archive"
    assert main_choices(html) == 5 and text_links(html) == []


def test_about_cards_hold_their_forms(menv, world):
    owner, _agency, _actor, c = world
    html = page(owner, c)
    about, base = f"/agency/c/{c}/about", f"/agency/c/{c}"
    # Details
    details = card_of(html, "Details")
    [form] = inside(details, "form")
    assert form.attrs["action"] == base
    saved = next(f for f in forms(html, about) if f.action == base and "website" in f.names and "op" not in f.names)
    assert [b.words for b in saved.buttons] == ["Save"] and saved.fields["back"] == [about]
    # Phone app for the owner
    invite = card_of(html, "Phone app for the owner")
    words = plain_text(invite)
    assert "Their email" in words and "They sign in on their phone with this email." in words
    [form] = inside(invite, "form")
    assert form.attrs["action"] == base and not details_in(invite)
    [invited] = [f for f in forms(html, about) if f.action == base and f.fields.get("op") == ["invite_app"]]
    assert [b.words for b in invited.buttons] == ["Give access"] and "email" in invited.names
    # Sales steps: one closed disclosure holds every form
    steps = card_of(html, "Sales steps")
    [fold] = details_in(steps)
    assert summary_of(fold) == "Show sales steps" and closed(fold)
    actions = [f.attrs["action"] for f in inside(fold, "form")]
    assert f"{base}/phase" in actions and f"{base}/checklist" in actions
    assert any(a.startswith(f"{base}/checklist/") for a in actions)
    assert len(inside(steps, "form")) == len(actions)
    assert any(n.attrs.get("id") == "checklist" for n in fold.descendants())
    # Template
    template = card_of(html, "Template")
    words = plain_text(template)
    assert "Copy in a template" in words and "Apply" in words
    [save_as] = details_in(template)
    assert summary_of(save_as) == "Save as a template" and closed(save_as)
    assert "Template name" in plain_text(save_as) and "Save" in plain_text(save_as)
    ops = [[i.attrs.get("value") for i in inside(f, "input") if i.attrs.get("name") == "op"]
           for f in inside(template, "form")]
    assert ops == [["apply"], ["create"]]
    assert {f.attrs["action"] for f in inside(template, "form")} == {"/agency/templates"}


def test_about_confirms_archive_and_delete(menv, world):
    owner, agency, actor, c = world
    approved_number((owner, agency, actor, c, menv.app.config["MESSAGING_RUNTIME"]))
    html = page(owner, c)
    about = f"/agency/c/{c}/about"
    box = card_of(html, "Archive or delete")
    confirms = [d for d in details_in(box) if "ui-confirm" in d.classes]
    assert [summary_of(d) for d in confirms] == ["Archive", "Delete"] and all(closed(d) for d in confirms)
    archive, delete = confirms
    assert "Archive Valley Plumbing? It leaves your client list. You can bring it back." in plain_text(archive)
    a_form = form_to(html, about, f"/agency/c/{c}/archive")
    assert a_form.fields["archived"] == ["1"] and a_form.fields["back"] == [about] and "csrf" in a_form.fields
    assert [b.words for b in a_form.buttons] == ["Yes, archive"]
    d_text = plain_text(delete)
    assert "Delete Valley Plumbing and all its customers for good? Type its name to confirm." in d_text
    assert "phone numbers are released" in d_text
    d_form = form_to(html, about, f"/agency/c/{c}/delete")
    assert "confirm_name" in d_form.names and [b.words for b in d_form.buttons] == ["Delete for good"]
    [field] = [i for i in inside(delete, "input") if i.attrs.get("name") == "confirm_name"]
    assert "required" in field.attrs
    # a wrong name posted: the existing refusal, and the client stays
    walk = ClickPath(owner).start(about).open("Delete", within="body").submit("Delete for good", confirm_name="Nope")
    assert walk.response.status_code == 200 and walk.url == about
    assert "Type the client's name exactly to delete it." in plain_text(parse(walk.html))
    with closing(menv.svc.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM client_accounts WHERE id = ?", (c,)).fetchone()[0] == 1


def test_about_delete_confirm_without_messaging_has_no_numbers_sentence(tmp_path):
    env = AgencyEnv(tmp_path)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    c = env.svc.create_client(env.owner_actor(owner, "owner@agency.com"), agency, name="Valley Plumbing")
    html = page(owner, c)
    assert "phone numbers are released" not in html
    assert "Delete Valley Plumbing and all its customers for good?" in plain_text(card_of(html, "Archive or delete"))


def test_about_archived_client_shows_restore(menv, world):
    owner, agency, actor, c = world
    menv.svc.archive_client(actor, agency, c, archived=True)
    html = page(owner, c)
    about = f"/agency/c/{c}/about"
    box = card_of(html, "Archive or delete")
    assert [summary_of(d) for d in details_in(box)] == ["Delete"]
    restore = form_to(html, about, f"/agency/c/{c}/archive")
    assert restore.fields["archived"] == ["0"] and restore.fields["back"] == [about]
    assert [b.words for b in restore.buttons] == ["Restore"]
    assert "Archive Valley Plumbing?" not in html
    assert "This client is archived." in plain_text(find_main(parse(html)))
    staff = staff_client(menv, agency)
    staff_html = page(staff, c)
    assert find_card(staff_html, "Archive or delete") is None
    # final review M3 (spec 8.2): staff cannot restore, so they are told who can
    words = plain_text(find_main(parse(staff_html)))
    assert "Ask an owner to bring it back." in words and "Restore it" not in words
    assert "Restore it to make changes." in plain_text(find_main(parse(html)))


def test_about_for_staff(menv, world):
    _owner, agency, actor, c = world
    menv.svc.create_template_from_client(actor, agency, c, "Plumber setup")
    staff = staff_client(menv, agency)
    html = page(staff, c)
    assert card_headings(html) == ["Details", "Sales steps", "Template"]
    words = plain_text(find_main(parse(html)))
    assert "Give access" not in words and "Save as a template" not in words
    assert "Archive" not in words and "Delete" not in words
    assert "Copy in a template" in words and main_choices(html) <= 5 and text_links(html) == []


def test_undo_is_refused_for_staff_and_for_another_agency(menv, world):
    _owner, agency, actor, c = world
    menv.svc.archive_client(actor, agency, c, archived=True)
    staff = staff_client(menv, agency)
    got = staff.post(f"/agency/c/{c}/archive", data={"csrf": menv.csrf(staff), "archived": "0"})
    assert got.status_code == 404
    menv.svc.create_agency("Other Agency", "boss@other.com")
    boss = menv.signed_in("boss@other.com")
    menv.owner_actor(boss, "boss@other.com")
    got = boss.post(f"/agency/c/{c}/archive", data={"csrf": menv.csrf(boss), "archived": "0"})
    assert got.status_code == 404
    with closing(menv.svc.store.connect()) as conn:
        assert conn.execute("SELECT archived_at FROM client_accounts WHERE id = ?", (c,)).fetchone()[0] != ""
