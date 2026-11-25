"""Unit tests for tests/ui_helpers.py: the R22 counting rule (one test per clause) and the page and click helpers."""

from __future__ import annotations

import pytest
from flask import Flask, redirect, request, session

from ui_helpers import (
    Button,
    ClickPath,
    card_of,
    copy_text,
    find_card,
    forms,
    frame_links,
    hrefs,
    main_choices,
    plain_text,
    rows_in,
    text_links,
    visible_text,
)


def page(body: str) -> str:
    return f"<html><body><main>{body}</main></body></html>"


def test_r22_1_counts_only_main_and_skips_the_frame():
    html = (
        "<html><body>"
        '<nav><a href="/1">One</a><a href="/2">Two</a><a href="/3">Three</a><a href="/4">Four</a></nav>'
        "<main>"
        '<header class="wk-head ui-frame"><form action="/pick"><select name="c"><option>A</option></select>'
        "<button>Open</button></form></header>"
        '<nav class="ag-tabs ui-frame">' + "".join(f'<a href="/t{i}">Tab {i}</a>' for i in range(21)) + "</nav>"
        '<div role="status">Saved. <a href="/undo">Undo</a> <button>Dismiss</button></div>'
        '<p role="alert">Something went wrong.</p>'
        '<a class="ui-button" href="/go">Go</a>'
        "</main></body></html>"
    )
    assert main_choices(html) == 1
    assert text_links(html) == []
    with pytest.raises(ValueError, match="no <main>"):
        main_choices("<p>no main</p>")
    with pytest.raises(ValueError, match="no <main>"):
        text_links("<p>no main</p>")


def test_r22_2_fields_never_count_and_forms_count_their_buttons():
    fields = (
        '<label for="a">Name</label><input id="a" type="text" name="a">'
        '<input type="hidden" name="h" value="1">'
        '<label><input type="checkbox" name="c"> Yes</label>'
        '<label><input type="radio" name="r" value="1"> One</label>'
        '<select name="s"><option>One</option><option>Two</option></select>'
        '<textarea name="t"></textarea>'
    )
    assert main_choices(page(f'<form method="post">{fields}<button>Save</button></form>')) == 1
    assert (
        main_choices(page(f'<form method="post">{fields}<button>Save</button><input type="submit" value="Go"></form>'))
        == 2
    )
    assert (
        main_choices(
            page(
                f'<form method="post">{fields}<button>Save</button><input type="submit" value="Go">'
                '<input type="image" src="/x.png" alt="Pic"></form>'
            )
        )
        == 3
    )
    assert main_choices(page(f'<form method="post">{fields}</form>')) == 0


def test_r22_3_tiles_lists_and_sets_are_one_action_and_own_their_insides():
    tiles = (
        '<a class="ui-tile" href="/a">Answer <span class="ui-pill">3</span></a>'
        '<a class="ui-tile" href="/b">Calendar <span class="ui-pill">1</span></a>'
    )
    rows = "".join(
        f'<li>Row {i} <button>Open</button> <a href="/row{i}">row link</a></li>' for i in range(6)
    )
    row_details = "<li><details><summary>More</summary><button>One</button><button>Two</button></details></li>"
    lst = f'<ul class="ui-list">{rows}{row_details}</ul>'
    filters = '<div class="ui-filters">' + "".join(f'<a href="/f{i}">F{i}</a>' for i in range(5)) + "</div>"
    times = '<div class="ui-times">' + "".join(f"<button>{i}:00</button>" for i in range(6)) + "</div>"
    pager = '<div class="ui-pager"><a href="/p1">Previous</a><a href="/p3">Next</a></div>'
    html = page(tiles + lst + filters + times + pager)
    assert main_choices(html) == 5
    assert text_links(html) == []


def test_r22_4_closed_details_count_one_and_open_details_are_plain():
    inner = (
        "<summary>More</summary><button>A</button><button>B</button><button>C</button>"
        '<a href="/x">X</a><a href="/y">Y</a>'
    )
    closed = page(f"<details>{inner}</details>")
    assert main_choices(closed) == 1
    assert text_links(closed) == []
    opened = page(f"<details open>{inner}</details>")
    assert main_choices(opened) == 3
    assert text_links(opened) == ["/x", "/y"]


def test_r22_5_cards_count_their_actions_or_fall_back_to_their_disclosure():
    apply_form = '<form method="post"><button>Apply</button></form>'
    closed_with_form = '<details><summary>Save as a template</summary><form><button>Create</button></form></details>'
    assert main_choices(page(f'<div class="ui-card">{apply_form}{closed_with_form}</div>')) == 1
    assert main_choices(page('<div class="ui-card"><details><summary>Show</summary><p>Hi</p></details></div>')) == 1
    two_and_list = (
        '<div class="ui-card"><button>One</button><button>Two</button>'
        '<ul class="ui-list"><li><button>Row</button></li></ul></div>'
    )
    assert main_choices(page(two_and_list)) == 3
    info = page('<div class="ui-card"><p>Leads 4</p><p>Booked 2</p><a href="/results">See all results</a></div>')
    assert main_choices(info) == 0
    assert text_links(info) == ["/results"]
    nested = page('<div class="ui-card"><button>Outer</button><div class="ui-card"><button>Inner</button></div></div>')
    assert main_choices(nested) == 2
    assert main_choices(page('<div class="ui-card ui-list"><p>A</p><p>B</p></div>')) == 1
    assert main_choices(page('<div class="ui-card"><p>Nothing to press</p></div>')) == 0


def test_r22_6_outside_cards_each_action_and_disclosure_counts_one():
    html = page(
        '<a class="ui-button" href="/add">Add a client</a>'
        '<a class="ui-tile" href="/t">Tile</a>'
        '<ul class="ui-list"><li><button>Row</button></li></ul>'
        "<details><summary>More</summary><button>Export</button></details>"
        '<form method="post"><button>Send now</button><button>Save as draft</button></form>'
    )
    assert main_choices(html) == 6


def test_r22_7_text_links_are_listed_apart():
    base = (
        '<a href="/one">One</a>'
        '<div class="ui-card"><a href="/two">Two</a><button>Act</button></div>'
        '<a class="ui-tile" href="/tile">Tile <a href="/in-tile">inner</a></a>'
        '<ul class="ui-list"><li><a href="/in-list">row</a></li></ul>'
        '<div class="ui-filters"><a href="/in-set">F</a></div>'
        '<div class="ui-pager"><a href="/in-pager">Next</a></div>'
        '<details><summary>More</summary><a href="/in-details">D</a></details>'
        '<div class="ui-frame"><a href="/in-frame">Frame</a></div>'
        '<a class="ui-button" href="/button">Button</a>'
    )
    html = page(base)
    assert text_links(html) == ["/one", "/two"]
    with_more = page(base + '<a href="/three">Three</a><a href="/four">Four</a>')
    assert text_links(with_more) == ["/one", "/two", "/three", "/four"]
    assert main_choices(with_more) == main_choices(html)


def test_r22_worked_examples():
    home = page(
        "".join(f'<a class="ui-tile" href="/t{i}">Tile {i}</a>' for i in range(4))
        + '<div class="ui-card"><h2>Needs you</h2><ul class="ui-list">'
        + "".join(f'<li><a class="ui-button" href="/r{i}">Answer</a></li>' for i in range(5))
        + '</ul><a href="/more">3 more need you</a></div>'
        + '<div class="ui-card"><h2>This month</h2><p>1</p><p>2</p><p>3</p><p>4</p>'
        '<a href="/results">See all results</a></div>'
    )
    assert main_choices(home) == 5
    assert text_links(home) == ["/more", "/results"]

    template_card = (
        '<div class="ui-card"><h2>Template</h2><form method="post"><button>Apply</button></form>'
        '<details><summary>Save as a template</summary><form method="post"><input name="n">'
        "<button>Create</button></form></details></div>"
    )
    sales_card = (
        '<div class="ui-card"><h2>Sales steps</h2><details><summary>Show sales steps</summary>'
        "<p>Steps</p></details></div>"
    )
    about = page(template_card + sales_card)
    assert main_choices(about) == 2
    assert text_links(about) == []

    outside = page(
        '<a class="ui-button" href="/add">Add a client</a>'
        '<form method="post"><button>Send now</button><button>Save as draft</button></form>'
        '<details><summary>More</summary><button>Export</button><a href="/a">A</a><a href="/b">B</a></details>'
    )
    assert main_choices(outside) == 4
    assert text_links(outside) == []


FRAME_PAGE = (
    "<html><body>"
    '<nav><a href="/top">Top bar</a></nav>'
    "<main>"
    '<header class="ui-frame"><a href="/frame">Frame link</a> Frame words</header>'
    '<div role="status">Saved words</div>'
    "<h1>Hello   there</h1>\n<p>Plain\n words <b>bold</b></p>"
    '<a href="/body">Body link</a>'
    "<script>var hidden = 1;</script>"
    "</main>"
    '<footer><a href="/foot">Footer</a></footer>'
    "</body></html>"
)


def test_hrefs_and_visible_text_skip_the_frame():
    assert visible_text(FRAME_PAGE) == "Hello there Plain words bold Body link"
    assert hrefs(FRAME_PAGE, within="body") == ["/body"]
    assert hrefs(FRAME_PAGE) == ["/top", "/frame", "/body", "/foot"]
    assert hrefs(FRAME_PAGE, within=None) == hrefs(FRAME_PAGE)
    with pytest.raises(ValueError, match="no <main>"):
        visible_text("<p>no main</p>")


def test_forms_send_what_a_browser_sends():
    html = page(
        '<form method="POST" action="/save">'
        '<input type="hidden" name="csrf" value="tok">'
        '<input type="text" name="name" value="Ann">'
        '<input name="plain">'
        '<input type="checkbox" name="on" value="yes" checked>'
        '<input type="checkbox" name="off" value="yes">'
        '<input type="checkbox" name="bare" checked>'
        '<input type="radio" name="pick" value="a"><input type="radio" name="pick" value="b" checked>'
        '<select name="first"><option value="x">X</option><option value="y">Y</option></select>'
        '<select name="chosen"><option value="p">P</option><option value="q" selected>Q</option></select>'
        '<select name="words"><option>Alpha</option><option>Beta</option></select>'
        '<textarea name="note">\nHello there</textarea>'
        '<input type="text" name="nobody" disabled value="no">'
        '<input type="submit" name="go" value="Send now">'
        '<button name="draft" value="1">Save as draft</button>'
        "<button>Plain   button</button>"
        '<input type="image" name="pic" alt="Picture" src="/p.png">'
        "<button type=\"button\">Not a submit</button>"
        "</form>"
        '<form><input name="q"></form>'
    )
    first, second = forms(html)
    assert first.action == "/save"
    assert first.method == "post"
    assert first.fields == {
        "csrf": ["tok"],
        "name": ["Ann"],
        "plain": [""],
        "on": ["yes"],
        "bare": ["on"],
        "pick": ["b"],
        "first": ["x"],
        "chosen": ["q"],
        "words": ["Alpha"],
        "note": ["Hello there"],
    }
    assert first.buttons == [
        Button("Send now", "go", "Send now"),
        Button("Save as draft", "draft", "1"),
        Button("Plain button", "", ""),
        Button("Picture", "pic", ""),
    ]
    assert second.method == "get"
    assert second.fields == {"q": [""]}
    assert second.buttons == []


def test_forms_keep_every_checked_box_of_a_shared_name_and_select_rules():
    html = page(
        '<form method="post">'
        '<input type="checkbox" name="ids" value="1" checked><input type="checkbox" name="ids" value="2">'
        '<input type="checkbox" name="ids" value="3" checked>'
        '<select name="many" multiple><option value="a" selected>A</option><option value="b">B</option>'
        '<option value="c" selected>C</option></select>'
        '<select name="none" multiple><option value="a">A</option></select>'
        '<select name="holder"><option value="" disabled>Pick one</option><option value="x">X</option></select>'
        '<select name="chosen_disabled"><option value="p" selected disabled>P</option><option value="q">Q</option></select>'
        '<select name="all_off"><option value="z" disabled>Z</option></select>'
        '<button>Go</button></form>'
    )
    fields = forms(html)[0].fields
    assert fields["ids"] == ["1", "3"]
    assert fields["many"] == ["a", "c"]
    assert "none" not in fields
    assert fields["holder"] == ["x"]
    assert fields["chosen_disabled"] == ["q"]
    assert "all_off" not in fields


def make_boxes_app() -> Flask:
    app = Flask(__name__)
    seen: dict = {}

    @app.get("/")
    def index():
        return (
            "<html><body><main>"
            '<form method="post" action="/post">'
            '<input type="checkbox" name="ids" value="1" checked><input type="checkbox" name="ids" value="2" checked>'
            '<input type="checkbox" name="extra" value="e">'
            '<select name="many" multiple><option value="a" selected>A</option><option value="b" selected>B</option></select>'
            "<button>Apply</button></form></main></body></html>"
        )

    @app.post("/post")
    def post():
        seen["ids"] = request.form.getlist("ids")
        seen["many"] = request.form.getlist("many")
        seen["extra"] = request.form.getlist("extra")
        return "<html><body><main>ok</main></body></html>"

    app.seen = seen  # type: ignore[attr-defined]
    return app


def test_click_path_posts_every_checked_box_and_typed_replaces_the_list():
    app = make_boxes_app()
    path = ClickPath(app.test_client())
    path.start("/")
    path.submit("Apply")
    assert app.seen["ids"] == ["1", "2"]  # type: ignore[attr-defined]
    assert app.seen["many"] == ["a", "b"]  # type: ignore[attr-defined]
    path.start("/")
    path.submit("Apply", ids="2", extra=["e"])
    assert app.seen["ids"] == ["2"]  # type: ignore[attr-defined]
    assert app.seen["extra"] == ["e"]  # type: ignore[attr-defined]


def test_click_path_submit_fails_on_a_typed_name_the_form_does_not_have():
    path = ClickPath(make_boxes_app().test_client())
    path.start("/")
    with pytest.raises(pytest.fail.Exception, match="idz"):
        path.submit("Apply", idz="1")


def test_forms_without_an_action_post_to_the_current_url():
    html = page('<form method="post"><input name="a" value="1"><button>Go</button></form>')
    assert forms(html, url="/here?x=1")[0].action == "/here?x=1"
    assert forms(html)[0].action == ""
    with_action = page('<form method="post" action="/there"><button>Go</button></form>')
    assert forms(with_action, url="/here")[0].action == "/there"


def test_copy_text_reads_attribute_words_and_decodes_entities():
    source = (
        '<p class="secret-class">Plain &mdash; words</p>'
        '<button aria-label="Close it" class="ui-button--x">X</button>'
        '<img alt="A picture" src="/x.png">'
        "<p>Use {{ some_value }} and <code>do-not-read</code> this {% if a %}there{% endif %}{# note #}</p>"
        "<script>var dash = 'a-b';</script>"
        "<style>.a-b { color: red }</style>"
    )
    text = copy_text(source)
    assert "—" in text
    assert "Plain" in text and "words" in text
    assert "Close it" in text
    assert "A picture" in text
    assert "some_value" not in text
    assert "do-not-read" not in text
    assert "secret-class" not in text
    assert "ui-button--x" not in text
    assert "a-b" not in text
    assert "note" not in text
    assert "there" in text


def make_click_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = "test"

    @app.get("/")
    def index():
        session["csrf"] = "tok123"
        return '<html><body><main><a href="/a">Next page</a></main></body></html>'

    @app.get("/a")
    def a():
        return (
            "<html><body><main>"
            '<a href="/a/other">Answer 3 waiting</a><a href="/a/row">Answer</a>'
            '<form method="post" action="/b"><input type="hidden" name="csrf" value="stale">'
            '<input name="note" value="default"><input type="hidden" name="keep" value="k">'
            '<button name="go" value="1">Save it</button></form>'
            '<form method="post"><input name="other" value="o"><button>Reply</button></form>'
            "</main></body></html>"
        )

    @app.post("/a")
    def a_post():
        return (
            "<html><body><main>replied "
            + request.form.get("other", "")
            + request.form.get("csrf", "")
            + "</main></body></html>"
        )

    @app.post("/b")
    def b():
        assert request.form["csrf"] == "tok123"
        assert request.form["go"] == "1"
        assert request.form["keep"] == "k"
        session["note"] = request.form["note"]
        return redirect("/c")

    @app.get("/c")
    def c():
        return f"<html><body><main><p>done {session.get('note')}</p></main></body></html>"

    return app


def test_click_path_counts_presses_not_redirects():
    path = ClickPath(make_click_app().test_client())
    path.start("/")
    assert path.presses == 0
    path.link("Next page")
    assert path.presses == 1
    path.submit("Save it", note="typed")
    assert path.presses == 2
    assert "done typed" in path.html
    assert path.response.status_code == 200
    assert path.url == "/c"


def test_click_path_link_prefers_exact_words_then_prefix():
    path = ClickPath(make_click_app().test_client())
    path.start("/a")
    path.link("Answer")
    assert path.response.request.path == "/a/row"
    assert path.presses == 1
    path.start("/a")
    assert path.presses == 0
    path.link("Answer 3")
    assert path.response.request.path == "/a/other"


def test_click_path_posts_an_action_less_form_to_the_current_url():
    client = make_click_app().test_client()
    client.get("/")
    path = ClickPath(client)
    path.start("/a")
    path.submit("Reply", other="typed")
    assert "replied typed" in path.html
    assert path.url == "/a"


def test_click_path_fails_with_the_words_it_looked_for():
    path = ClickPath(make_click_app().test_client())
    path.start("/a")
    with pytest.raises(pytest.fail.Exception, match="Nowhere"):
        path.link("Nowhere")
    with pytest.raises(pytest.fail.Exception, match="Missing button"):
        path.submit("Missing button")
    twice = ClickPath(make_twice_app().test_client())
    twice.start("/")
    with pytest.raises(pytest.fail.Exception, match="Go"):
        twice.submit("Go")


def make_twice_app() -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        return (
            "<html><body><main>"
            '<form method="post"><button>Go</button></form>'
            '<form method="post"><button>Go</button></form>'
            "</main></body></html>"
        )

    return app


def make_frame_app() -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        return (
            "<html><body>"
            '<header class="ui-frame"><details><summary>Pick a client</summary>'
            '<a href="/b">B</a><form method="post" action="/switch"><button>Switch</button></form></details>'
            '<a href="/top">Top link</a></header>'
            '<main><a href="/c">B body</a>'
            '<div role="status">Archived. <form method="post" action="/undo"><button>Undo</button></form></div>'
            '<form method="post" action="/save"><button>Save</button></form>'
            '<p role="alert"><a href="/alerted">Alerted</a></p>'
            '<div class="ui-frame"><a href="/nested">Nested link</a></div>'
            "<details><summary>More options</summary>"
            '<a href="/inside">Inside link</a><form method="post" action="/export"><button>Export</button></form>'
            "</details></main>"
            '<footer class="ui-frame"><a href="/foot">Footer link</a></footer>'
            "</body></html>"
        )

    def with_body_link():
        return '<html><body><main><a href="/c">B body</a></main></body></html>'

    app.add_url_rule("/inside", "inside", with_body_link)
    app.add_url_rule("/export", "export", with_body_link, methods=["GET", "POST"])
    for name in ("b", "c", "switch", "undo", "save"):
        app.add_url_rule(
            "/" + name, name, lambda name=name: f"<html><body><main>{name}</main></body></html>", methods=["GET", "POST"]
        )
    return app


def test_click_path_presses_frame_links_and_disclosures():
    client = make_frame_app().test_client()
    walk = ClickPath(client).start("/")
    walk.open("Pick").link("B")
    assert walk.url == "/b" and walk.presses == 2
    assert ClickPath(client).start("/").link("B").url == "/c"  # body only: the prefix match "B body"
    with pytest.raises(pytest.fail.Exception, match="no link with the words 'Top link'"):
        ClickPath(client).start("/").link("Top link")
    assert ClickPath(client).start("/").link("Top link", within="frame").url == "/top"


def test_open_counts_one_press_makes_no_request_and_scopes_one_step():
    client = make_frame_app().test_client()
    walk = ClickPath(client).start("/")
    walk.open("Pick")
    assert walk.presses == 1 and walk.url == "/"  # no request
    walk.link("B")  # inside the open details only
    assert walk.url == "/b" and walk.presses == 2
    # the scope cleared after one step: from "/" again, a body link is found without any open
    walk.start("/")
    walk.open("More options", within="body")
    assert walk.link("Inside link").url == "/inside"
    walk.start("/")
    walk.open("More options", within="body")
    walk.submit("Export")
    assert walk.url == "/export" and walk.presses == 2
    walk.start("/")
    walk.open("More options", within="body")
    with pytest.raises(pytest.fail.Exception, match="no link with the words 'B body'"):
        walk.link("B body")  # outside the details
    walk.start("/")
    with pytest.raises(pytest.fail.Exception, match="no disclosure with the words 'Nope'"):
        walk.open("Nope")


def test_submit_skips_frame_and_notice_forms_unless_asked():
    client = make_frame_app().test_client()
    walk = ClickPath(client).start("/")
    with pytest.raises(pytest.fail.Exception, match="no button with the words 'Undo'"):
        walk.submit("Undo")
    with pytest.raises(pytest.fail.Exception, match="no button with the words 'Switch'"):
        walk.submit("Switch")
    assert walk.submit("Save").url == "/save"
    assert ClickPath(client).start("/").submit("Undo", within="notice").presses == 1
    assert ClickPath(client).start("/").submit("Switch", within="frame").presses == 1
    with pytest.raises(pytest.fail.Exception, match="no button with the words 'Save'"):
        ClickPath(client).start("/").submit("Save", within="notice")


def test_within_an_id_scopes_to_that_element():
    """3a: the draft card and the reply form both say "Send to Ann"; within="#draft" picks the card's button."""
    from flask import Flask
    app = Flask(__name__)

    @app.get("/")
    def home():
        return ('<main id="main"><section id="draft"><form method="post" action="/a"><button>Send to Ann</button>'
                '</form></section><section id="reply"><form method="post" action="/b"><button>Send to Ann</button>'
                '</form></section></main>')

    @app.post("/a")
    def a():
        return "<main id='main'>A</main>"

    @app.post("/b")
    def b():
        return "<main id='main'>B</main>"
    client = app.test_client()
    with pytest.raises(pytest.fail.Exception, match="2 buttons with the words 'Send to Ann'"):
        ClickPath(client).start("/").submit("Send to Ann")
    assert ClickPath(client).start("/").submit("Send to Ann", within="#draft").url == "/a"
    assert ClickPath(client).start("/").submit("Send to Ann", within="#reply").url == "/b"
    with pytest.raises(pytest.fail.Exception, match="no element with the id 'nope'"):
        ClickPath(client).start("/").submit("Send to Ann", within="#nope")


def test_frame_links_lists_every_frame_link_in_page_order():
    html = make_frame_app().test_client().get("/").get_data(as_text=True)
    assert frame_links(html) == [
        ("B", "/b"),
        ("Top link", "/top"),
        ("Nested link", "/nested"),
        ("Footer link", "/foot"),
    ]


CARDS = page(
    '<div class="ui-card"><h2>Needs you</h2><ul class="ui-list"><li class="ui-row">Ann waiting</li></ul></div>'
    '<div class="ui-card"><h2>Your clients</h2><ul class="ui-list">'
    '<li class="ui-row">Valley   Plumbing</li><li class="ui-row"><b>Bright</b> Co</li></ul></div>'
)


def test_card_of_scopes_rows():
    assert [plain_text(r) for r in rows_in(card_of(CARDS, "Your clients"))] == ["Valley Plumbing", "Bright Co"]
    assert [plain_text(r) for r in rows_in(card_of(CARDS, "Needs you"))] == ["Ann waiting"]
    with pytest.raises(AssertionError):
        card_of(CARDS, "Nope")
    assert find_card(CARDS, "Nope") is None
    assert find_card(CARDS, "Needs you") is not None


def test_the_scope_clears_after_one_step_even_when_the_step_fails():
    client = make_frame_app().test_client()
    walk = ClickPath(client).start("/")
    walk.open("More options", within="body")
    with pytest.raises(pytest.fail.Exception, match="no link with the words 'B body'"):
        walk.link("B body")  # looks only inside the details
    assert walk.link("B body").url == "/c"  # the failed step cleared the scope: same page, now unscoped
    walk.start("/")
    walk.open("More options", within="body")
    with pytest.raises(pytest.fail.Exception, match="no button with the words 'Save'"):
        walk.submit("Save")
    assert walk.submit("Save").url == "/save"


def test_the_scope_clears_after_a_step_that_succeeds():
    client = make_frame_app().test_client()
    walk = ClickPath(client).start("/")
    walk.open("More options", within="body").link("Inside link")
    assert walk.url == "/inside"
    assert walk.link("B body").url == "/c"  # not stuck inside the old details
    walk.start("/")
    walk.open("More options", within="body").submit("Export")
    assert walk.url == "/export"
    assert walk.link("B body").url == "/c"


def test_start_clears_an_open_scope():
    walk = ClickPath(make_frame_app().test_client()).start("/")
    walk.open("Pick")
    walk.start("/")
    assert walk.link("B body").url == "/c"


def test_body_scope_leaves_out_alerts_and_nested_frames_but_frame_scope_finds_them():
    client = make_frame_app().test_client()
    for words in ("Alerted", "Nested link"):
        with pytest.raises(pytest.fail.Exception, match="no link with the words"):
            ClickPath(client).start("/").link(words)
    assert ClickPath(client).start("/").link("Nested link", within="frame").url == "/nested"


def test_a_second_open_looks_by_its_own_scope_not_inside_the_first():
    walk = ClickPath(make_frame_app().test_client()).start("/")
    walk.open("More options", within="body").open("Pick")
    assert walk.presses == 2
    assert walk.link("B").url == "/b"
