"""The icons and Jinja component macros of _ui.html (spec 6.2, 6.3), rendered without Flask."""

from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from ui_helpers import fold, forms, main_choices, parse, plain_text, text_links

TEMPLATES = Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates"
HOME_ICONS = ["i-chat", "i-calendar", "i-clients", "i-money", "i-phone", "i-sun", "i-spark", "i-check", "i-tasks", "i-ok"]


def ui():
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=True)
    return env.get_template("_ui.html").module


def nodes(html: str, tag: str | None = None, cls: str | None = None):
    return [
        n for n in parse(html).descendants()
        if (tag is None or n.tag == tag) and (cls is None or cls in n.classes)
    ]


def symbols() -> dict[str, str]:
    found = {}
    for name in ("_icons.html", "_icons_app.html"):
        source = (TEMPLATES / name).read_text(encoding="utf-8")
        for match in re.finditer(r"<symbol\b([^>]*)>", source):
            ident = re.search(r'id="([^"]+)"', match.group(1)).group(1)
            found[ident] = match.group(1)
    return found


def test_home_icons_exist_in_the_inline_sets():
    have = symbols()
    for name in HOME_ICONS:
        assert name in have, name
    for name in ("i-money", "i-phone"):
        assert 'viewBox="0 0 24 24"' in have[name] and "style" not in have[name]


def test_tile_is_one_link_named_with_its_count():
    html = ui().tile("/agency/c/1/inbox", "i-chat", "Answer", "3 waiting")
    links = nodes(html, "a", "ui-tile")
    assert len(links) == 1 and links[0].attrs["href"] == "/agency/c/1/inbox"
    assert links[0].attrs["aria-label"] == "Answer, 3 waiting"
    svg = nodes(html, "svg")[0]
    assert svg.attrs["aria-hidden"] == "true"
    assert "ui-pill--quiet" not in html
    assert "3 waiting" in plain_text(links[0])
    quiet = ui().tile("/x", "i-chat", "Answer", "All answered", quiet=True)
    assert "ui-pill--quiet" in quiet
    money = nodes(ui().tile("/m", "i-money", "Money", "$498 owed"), "a", "ui-tile")[0]
    assert money.attrs["aria-label"] == "Money, $498 owed" and "$498 owed" in plain_text(money)


def test_row_has_one_big_button():
    link = ui().row("Ann Lee", "Wants a quote", "AL", {"word": "Answer", "href": "/c/1", "icon": "i-chat"})
    assert len(nodes(link, None, "ui-button")) == 1
    assert "<details" not in link
    form = ui().row("Ann Lee", "Wants a quote", "i-chat",
                    {"word": "Send", "icon": "i-chat", "form": "/send", "fields": {"csrf": "tok", "id": "7"}})
    assert len(nodes(form, None, "ui-button")) == 1
    posted = forms(form)[0]
    assert posted.action == "/send" and posted.method == "post"
    assert posted.fields == {"csrf": ["tok"], "id": ["7"]}
    form_node = nodes(form, "form")[0]
    assert "ui-row-action" in form_node.classes, "the form is the grid item, so it carries the layout class"
    assert nodes(form, "li")[0].children and form_node.parent.tag == "li"
    assert "Ann Lee" in plain_text(parse(form)) and "Wants a quote" in plain_text(parse(form))


def test_button_shows_its_word_beside_the_icon():
    link = nodes(ui().button("Answer", "i-chat", href="/a"), "a", "ui-button")[0]
    assert link.attrs["href"] == "/a" and "ui-button--primary" in link.classes
    assert plain_text(link) == "Answer" and any(n.tag == "svg" for n in link.descendants())
    posted = ui().button("Delete", "i-check", form={"action": "/d", "fields": {"csrf": "t"}}, kind="danger")
    form = forms(posted)[0]
    assert form.action == "/d" and form.buttons[0].words == "Delete" and form.fields == {"csrf": ["t"]}
    assert "ui-button--danger" in posted
    assert "ui-button--soft" in ui().button("Open", "i-check", href="/o", kind="soft")


def test_empty_state_is_one_short_sentence():
    html = ui().empty("i-ok", "Nobody needs an answer right now.", {"word": "Open Answer", "href": "/a", "icon": "i-arrow"})
    sentence = fold(plain_text(nodes(html, "p")[0]))
    assert len(sentence.split()) <= 12 and sentence == "Nobody needs an answer right now."
    assert len(nodes(html, None, "ui-button")) == 1
    assert len(nodes(ui().empty("i-ok", "All done."), None, "ui-button")) == 0


def test_step_draws_its_button_done_or_left():
    done = ui().step(True, "Connect phone", "Number is live", "/s")
    assert "Done" in plain_text(parse(done)) and "Open" in plain_text(parse(done))
    assert "ui-button--soft" in done and "Left" not in plain_text(parse(done))
    left = ui().step(False, "Connect phone", "No number yet", "/s")
    assert "Left" in plain_text(parse(left)) and "Set up" in plain_text(parse(left))
    assert "ui-button--primary" in left
    assert len(nodes(done, None, "ui-button")) == 1 and len(nodes(left, None, "ui-button")) == 1


def test_meter_is_a_native_meter_with_words():
    html = ui().meter(4, 7)
    assert '<meter min="0" max="7" value="4"' in html
    assert "4 of 7 done" in plain_text(parse(html)) and "style" not in html
    # the words beside it carry the meaning, so a screen reader hears "4 of 7 done" once (phase 1 review, Minor 4)
    [meter] = [n for n in parse(html).descendants() if n.tag == "meter"]
    assert meter.attrs.get("aria-hidden") == "true"
    assert [n.tag for n in parse(html).descendants() if n.tag == "p" and "4 of 7 done" in plain_text(n)] == ["p"]


def test_stat_shows_a_number_and_a_word():
    text = plain_text(parse(ui().stat("12", "new leads")))
    assert "12" in text and "new leads" in text


def test_missing_icon_or_target_fails_loudly():
    import pytest
    from jinja2 import UndefinedError

    with pytest.raises(UndefinedError):
        ui().row("A", "b", "AL", {"word": "Answer", "href": "/c"})  # no icon
    with pytest.raises(UndefinedError):
        ui().row("A", "b", "AL", {"word": "Answer", "icon": "i-chat"})  # no href and no form
    with pytest.raises(UndefinedError):
        ui().empty("i-ok", "Nothing here.", {"word": "Go", "href": "/a"})  # no icon
    with pytest.raises(UndefinedError):
        ui().button("Go", "i-chat")  # no href and no form
    with pytest.raises(UndefinedError):
        ui().button("Go", None, href="/a")


# ---------------------------------------------------------------- phase 2 frame components (task 2.4)


def render(source: str, **context) -> str:
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=True)
    imports = "{% from '_ui.html' import confirm, notice, alert, client_row, topbar, row, button %}"
    return env.from_string(imports + source).render(**context).strip()


def render_row(client, counts, shortcuts) -> str:
    return render("{{ client_row(client, counts, shortcuts) }}", client=client, counts=counts, shortcuts=shortcuts)


def summary_words(html: str) -> str:
    [node] = nodes(html, "summary")
    return plain_text(node)


def details_closed(html: str, cls: str) -> bool:
    found = nodes(html, "details", cls)
    return len(found) == 1 and "open" not in found[0].attrs


def labelled_field(html: str, name: str, required: bool = False) -> bool:
    [field] = [n for n in nodes(html, "input") if n.attrs.get("name") == name]
    labels = [n for n in nodes(html, "label") if n.attrs.get("for") == field.attrs.get("id") and plain_text(n)]
    return bool(labels) and (not required or "required" in field.attrs)


def link_words(html: str) -> list[str]:
    return [plain_text(n) for n in nodes(html, "a")]


CONFIRM = ('{{ confirm("Archive", "Archive Valley Plumbing? It leaves your client list. You can bring it back.", '
           '"/agency/c/3/archive", {"csrf": "t", "archived": "1"}, "Yes, archive"@@) }}')


def confirm_html(extra: str = "") -> str:
    return render(CONFIRM.replace("@@", extra))


def test_confirm_is_a_disclosure_with_one_post_form():
    html = confirm_html()
    assert details_closed(html, "ui-confirm") and summary_words(html) == "Archive"
    assert "Archive Valley Plumbing? It leaves your client list." in plain_text(parse(html))
    [f] = forms(html)
    assert f.method == "post" and f.action == "/agency/c/3/archive" and f.fields == {"csrf": ["t"], "archived": ["1"]}
    assert [b.words for b in f.buttons] == ["Yes, archive"] and "ui-button--danger" in html
    assert not [n for n in nodes(html, "input") if n.attrs.get("type") == "text"]
    typed = confirm_html(', typed=("Type its name to confirm", "confirm_name")')
    assert labelled_field(typed, "confirm_name", required=True) and 'autocomplete="off"' in typed
    assert len(forms(typed)) == 1 and "confirm_name" in forms(typed)[0].names
    assert "ui-field" in [n for n in nodes(typed, "input") if n.attrs.get("name") == "confirm_name"][0].classes
    assert "ui-button--primary" in confirm_html(', kind="primary"')


def test_confirm_note_is_a_second_paragraph_after_the_question():
    # preflight F6: About delete puts its second sentence inside the confirm
    html = confirm_html(', note="Its phone numbers are released too."')
    paragraphs = [fold(plain_text(p)) for p in nodes(html, "p")]
    assert paragraphs[1] == "Its phone numbers are released too." and "bring it back" in paragraphs[0]
    assert len(nodes(confirm_html(), "p")) == 1  # note=None adds nothing
    assert len(nodes(confirm_html(", note=None"), "p")) == 1


def test_notice_renders_words_link_and_one_action_form():
    html = render('{{ notice("Valley Plumbing archived.", {"href": "/agency/clients", "text": "See all clients"}, '
                  '{"href": "/agency/c/3/archive", "fields": {"csrf": "t", "archived": "0"}, "word": "Undo"}) }}')
    [box] = nodes(html, "div", "ui-notice")
    assert box.attrs["role"] == "status" and "Valley Plumbing archived." in plain_text(box)
    [link] = nodes(html, "a")
    assert link.attrs["href"] == "/agency/clients" and plain_text(link) == "See all clients"
    [f] = forms(html)
    assert f.method == "post" and f.action == "/agency/c/3/archive" and f.fields == {"csrf": ["t"], "archived": ["0"]}
    assert [b.words for b in f.buttons] == ["Undo"] and "#i-undo" in html
    plain = render('{{ notice("Saved.") }}')
    assert not nodes(plain, "a") and not forms(plain) and "Saved." in plain_text(parse(plain))


def test_alert_is_role_alert():
    [box] = nodes(render('{{ alert("Could not save.") }}'), "div", "ui-alert")
    assert box.attrs["role"] == "alert" and plain_text(box) == "Could not save."


VALLEY = {"name": "Valley Plumbing", "href": "/agency/c/3", "phase_label": "Free week", "archived": False}
SHORTCUTS = [("Set up", "/agency/c/3/setup"), ("Money", "/agency/c/3/billing")]


def test_client_row_has_one_main_link_and_labeled_shortcuts():
    html = render_row(VALLEY, {"waiting": 3, "setup_left": 2}, SHORTCUTS)
    assert link_words(html) == ["Valley Plumbing Free week 3 waiting 2 set up steps left", "Set up", "Money"]
    [main] = nodes(html, "a", "ui-client-main")
    assert main.attrs["href"] == "/agency/c/3"
    assert [n.attrs["href"] for n in nodes(html, "a", "ui-shortcut")] == ["/agency/c/3/setup", "/agency/c/3/billing"]
    [item] = nodes(html, "li")
    assert {"ui-row", "ui-client-row"} <= item.classes
    page = f'<main><ul class="ui-list">{html}</ul></main>'
    assert main_choices(page) == 1 and text_links(page) == []


def test_client_row_count_words_and_archived():
    def words(client, counts):
        return plain_text(nodes(render_row(client, counts, []), "a", "ui-client-main")[0])
    assert words(VALLEY, {"waiting": 0, "setup_left": 0}) == "Valley Plumbing Free week All answered Set up done"
    assert words(VALLEY, {"waiting": None, "setup_left": None}) == "Valley Plumbing Free week"
    assert words(VALLEY, {"waiting": 1, "setup_left": 1}) == "Valley Plumbing Free week 1 waiting 1 set up step left"
    assert words({**VALLEY, "archived": True}, {"waiting": 2, "setup_left": None}).endswith("2 waiting Archived")
    assert "Archived" not in words(VALLEY, {"waiting": 2, "setup_left": 2})


def test_client_row_has_no_empty_phase_span():
    html = render_row({**VALLEY, "phase_label": ""}, {"waiting": None, "setup_left": None}, [])
    assert nodes(html, "span", "ui-client-phase") == []
    assert len(nodes(render_row(VALLEY, {"waiting": None, "setup_left": None}, []), "span", "ui-client-phase")) == 1


PICKER = {"word": "Valley Plumbing", "unread": False,
          "clients": [{"id": 3, "name": "Valley Plumbing", "href": "/agency/c/3", "new": False},
                      {"id": 4, "name": "Hill Dental", "href": "/agency/c/4", "new": False}],
          "all_href": "/agency/clients", "add_href": "/agency/clients/new", "agencies": [],
          "agency_id": 1, "switch_action": "/agency/switch", "csrf": "tok"}
TWO = [{"agency_id": 1, "agency_name": "North"}, {"agency_id": 2, "agency_name": "South"}]


def items(current="home", count=None):
    return [{"key": "home", "word": "Home", "icon": "i-home", "href": "/agency/c/3", "count": None, "current": current == "home"},
            {"key": "setup", "word": "Set up", "icon": "i-tasks", "href": "/agency/c/3/setup", "count": count, "current": current == "setup"},
            {"key": "more", "word": "More", "icon": "i-more", "href": "/agency/c/3/more", "count": None, "current": current == "more"}]


def bar(picker=PICKER, tabs=None, unread=False, unread_ids=()) -> str:
    # preflight F8: the layout passes the two unread values from the messaging context processor
    return render("{{ topbar(picker, items, unread=unread, unread_ids=unread_ids) }}",
                  picker=picker, items=tabs or items(), unread=unread, unread_ids=list(unread_ids))


def test_topbar_items_current_and_set_up_name():
    html = bar()
    [nav] = nodes(html, "nav", "ui-tabbar")
    assert nav.attrs["aria-label"] == "Main"
    tabs = nodes(html, "a", "ui-tab")
    assert [plain_text(t) for t in tabs] == ["Home", "Set up", "More"]
    assert [t.attrs.get("aria-current") for t in tabs] == ["page", None, None]
    assert all(any(n.tag == "svg" for n in t.descendants()) for t in tabs)
    assert [t.attrs["href"] for t in tabs] == ["/agency/c/3", "/agency/c/3/setup", "/agency/c/3/more"]
    counted = nodes(bar(tabs=items(count=3)), "span", "ui-tab-count")
    assert [plain_text(c) for c in counted] == ["3"] and not nodes(bar(tabs=items(count=3)), "span", "ui-pill")
    assert not nodes(bar(), "span", "ui-tab-count")
    later = nodes(bar(tabs=items("setup")), "a", "ui-tab")
    assert [t.attrs.get("aria-current") for t in later] == [None, "page", None]


def test_topbar_set_up_accessible_name():
    def name(count):
        tab = nodes(bar(tabs=items(count=count)), "a", "ui-tab")[1]
        return tab.attrs.get("aria-label") or fold(plain_text(tab))
    assert name(3) == "Set up, 3 left" and name("Done") == "Set up, Done" and name(None) == "Set up"
    assert nodes(bar(tabs=items(count=3)), "a", "ui-tab")[0].attrs.get("aria-label") is None


def test_topbar_unread_dot_and_new_client():
    quiet = bar()
    assert not nodes(quiet, "span", "ui-dot") and "New" not in plain_text(parse(quiet))
    loud = bar(unread=True, unread_ids=[4])
    [dot] = nodes(loud, "span", "ui-dot")
    assert "nav-dot" in dot.classes and dot.attrs["role"] == "img" and dot.attrs["aria-label"] == "New messages"
    [summary] = [n for n in parse(loud).descendants() if n.tag == "summary"]
    assert [n.classes for n in summary.descendants() if "ui-dot" in n.classes]
    names = {plain_text(n) for n in nodes(loud, "a")}
    assert "Hill Dental New" in names and "Valley Plumbing" in names
    # the picker's own fields (unread, client new) work too
    own = bar(picker={**PICKER, "unread": True, "clients": [{**PICKER["clients"][0], "new": True}]})
    assert nodes(own, "span", "ui-dot") and "Valley Plumbing New" in plain_text(parse(own))


def test_topbar_picker_links_add_and_switch():
    html = bar()
    assert details_closed(html, "ui-picker") and summary_words(html) == "Valley Plumbing"
    [picker] = nodes(html, "details", "ui-picker")
    links = {plain_text(n): n.attrs["href"] for n in picker.descendants() if n.tag == "a"}
    assert links == {"Valley Plumbing": "/agency/c/3", "Hill Dental": "/agency/c/4",
                     "All clients": "/agency/clients", "Add a client": "/agency/clients/new"}
    assert "Add a client" not in plain_text(parse(bar(picker={**PICKER, "add_href": None})))
    assert not forms(html)  # one agency gives no switch form
    two = bar(picker={**PICKER, "agencies": TWO})
    [f] = forms(two)
    assert f.method == "post" and f.action == "/agency/switch" and f.fields == {"csrf": ["tok"], "agency_id": ["1"]}
    assert [b.words for b in f.buttons] == ["Switch"]
    [select] = nodes(two, "select")
    assert select.attrs["name"] == "agency_id" and "ui-field" in select.classes
    assert [n for n in nodes(two, "label") if n.attrs.get("for") == select.attrs.get("id") and plain_text(n)]
    assert [plain_text(o) for o in nodes(two, "option")] == ["North", "South"]
    assert forms(bar(picker={**PICKER, "agency_id": 2, "agencies": TWO}))[0].fields["agency_id"] == ["2"]
    assert not forms(bar(picker={**PICKER, "agencies": TWO[:1]}))


def test_row_button_names_its_row():
    # phase 1 review Minor 6: a screen reader hears which row a repeated "Answer" button belongs to
    html = render('{{ row("Ann Lee", "Wants a quote", "AL", {"word": "Answer", "href": "/c/1", "icon": "i-chat"}, row_id="r1") }}')
    [title] = nodes(html, "p", "ui-row-title")
    [link] = nodes(html, "a", "ui-button")
    assert title.attrs["id"] == "r1" and link.attrs["aria-describedby"] == "r1"
    form = render('{{ row("Ann Lee", "x", "AL", {"word": "Send", "icon": "i-chat", "form": "/s", "fields": {}}, row_id="r2") }}')
    [submit] = nodes(form, "button")
    assert submit.attrs["aria-describedby"] == "r2" and nodes(form, "p", "ui-row-title")[0].attrs["id"] == "r2"
    plain = render('{{ row("Ann Lee", "x", "AL", {"word": "Answer", "href": "/c/1", "icon": "i-chat"}) }}')
    assert "aria-describedby" not in plain and "id=" not in plain
    bare = render('{{ button("Go", "i-chat", href="/a", described_by="r9") }}')
    assert nodes(bare, "a")[0].attrs["aria-describedby"] == "r9"


def test_phase2_icons_exist():
    have = symbols()
    for name in ("i-more", "i-find", "i-undo"):
        assert name in have, name
        assert 'viewBox="0 0 24 24"' in have[name] and "style" not in have[name]


def test_every_icon_ui_nav_returns_exists_in_the_sprite():
    # preflight F14b: the Python icon names are checked against the sprite here
    import dataclasses

    from gambit.crm.access import ROLE_ACTIONS
    from gambit.crm.today import Features
    from gambit.web import ui_nav

    have = symbols()
    everything = Features(**{f.name: True for f in dataclasses.fields(Features)})
    used = set()
    for actions in ROLE_ACTIONS.values():
        for feats in (everything, ui_nav.features_from({}, ai_replies=False, ai_agents=False)):
            used |= {t.icon for t in ui_nav.tiles_shown(actions, feats)}
            used |= {i.icon for i in ui_nav.top_bar(actions, feats, {"id": 1})}
            used |= {i.icon for i in ui_nav.top_bar(actions, feats, None)}
    assert {"i-home", "i-tasks", "i-more"} <= used
    assert used <= set(have), sorted(used - set(have))
