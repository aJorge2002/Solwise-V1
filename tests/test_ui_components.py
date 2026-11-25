"""The icons and Jinja component macros of _ui.html (spec 6.2, 6.3), rendered without Flask."""

from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from ui_helpers import fold, forms, parse, plain_text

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
