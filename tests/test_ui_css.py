"""ui.css (spec 6.1): tokens, contrast, selectors, focus and touch rules, brand hook, size budget."""

from __future__ import annotations

import re
from pathlib import Path

from test_auth import make_app

CSS_PATH = Path(__file__).parents[1] / "src" / "gambit" / "web" / "static" / "ui.css"


def spaced_css(css: str) -> str:
    """ui.css with "name: value; " spacing in every rule body (2026-12-09: the file is compacted to fit its budget,
    so rule checks read it in one spacing whatever the file uses)."""
    def body(m: re.Match[str]) -> str:
        parts = [p.split(":", 1) for p in m.group(1).split(";") if ":" in p]
        return "{ " + " ".join(f"{k.strip()}: {' '.join(v.split())};" for k, v in parts) + " }"
    return re.sub(r"\{([^{}]*)\}", body, css)


def _strip(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def parse_rules(css: str, media: str = "") -> list[tuple[str, str, str]]:
    """(selector list, body, enclosing at-rule) for every style rule, reading @media blocks too."""
    css = _strip(css)
    rules: list[tuple[str, str, str]] = []
    pos = 0
    while pos < len(css):
        brace = css.find("{", pos)
        if brace < 0:
            break
        head = css[pos:brace].strip()
        depth, end = 1, brace + 1
        while depth and end < len(css):
            depth += {"{": 1, "}": -1}.get(css[end], 0)
            end += 1
        body = css[brace + 1:end - 1]
        if head.startswith("@media"):
            rules.extend(parse_rules(body, head))
        elif head.startswith("@"):
            rules.append((head, body, media))
        else:
            rules.append((head, body, media))
        pos = end
    return rules


def declarations(body: str) -> dict[str, str]:
    found = {}
    for part in body.split(";"):
        if ":" in part:
            name, value = part.split(":", 1)
            found[name.strip()] = " ".join(value.split())
    return found


def tokens(selector: str, media: str = "") -> dict[str, str]:
    css = CSS_PATH.read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for sel, body, med in parse_rules(css):
        if " ".join(sel.split()) == selector and med == media:
            out.update(declarations(body))
    return out


DARK_MEDIA = "@media (prefers-color-scheme: dark)"


def light_tokens() -> dict[str, str]:
    return tokens(":root")


def dark_tokens() -> dict[str, str]:
    data = tokens(':root[data-theme="dark"]')
    via_media = tokens(':root:not([data-theme="light"])', DARK_MEDIA)
    assert data and via_media and data == via_media, "the dark values must match under both switches"
    return {**light_tokens(), **data}


def luminance(hex_color: str) -> float:
    assert re.fullmatch(r"#[0-9a-f]{6}", hex_color), hex_color
    channels = []
    for i in (1, 3, 5):
        c = int(hex_color[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def ratio(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


TEXT_PAIRS = [
    ("ink", "card"), ("ink", "bg"), ("ink", "soft"),
    ("muted", "card"), ("muted", "bg"),
    ("brand", "card"), ("brand", "bg"),
    ("brand-ink", "brand"),
    ("good", "card"), ("warn", "card"), ("bad", "card"),
]
EDGE_PAIRS = [("edge", "card"), ("edge", "bg"), ("focus", "card"), ("focus", "bg"), ("bad", "card"), ("bad", "bg")]


def test_ui_css_token_pairs_meet_contrast_light_and_dark():
    for name, palette in (("light", light_tokens()), ("dark", dark_tokens())):
        for fore, back in TEXT_PAIRS:
            got = ratio(palette[f"--ui-{fore}"], palette[f"--ui-{back}"])
            assert got >= 4.5, f"{name}: {fore} on {back} is {got:.2f}:1, needs 4.5:1"
        for fore, back in EDGE_PAIRS:
            got = ratio(palette[f"--ui-{fore}"], palette[f"--ui-{back}"])
            assert got >= 3.0, f"{name}: {fore} on {back} is {got:.2f}:1, needs 3:1"


def test_ui_css_selectors_are_ui_prefixed_or_root():
    css = CSS_PATH.read_text(encoding="utf-8")
    stripped = _strip(css)
    assert "@import" not in stripped and "@layer" not in stripped
    assert not re.search(r"url\(\s*['\"]?(https?:)?//", stripped), "no remote url("
    seen = 0
    for selector_list, _body, _media in parse_rules(css):
        if selector_list.startswith("@"):
            continue
        for selector in selector_list.split(","):
            selector = selector.strip()
            seen += 1
            assert selector.startswith((".ui-", ":root")), f"selector not ui prefixed or :root: {selector}"
            compounds = re.split(r"\s*[>+~]\s*|\s+", selector)
            for compound in compounds[1:]:
                assert not re.match(r"[a-z]", compound) or compound in {"summary", "summary::after", "meter", "svg", "p", "span", "h2", "h3", "strong", "a", "li", "ul", "form", "button"}, compound
    assert seen > 40


def _rule_with(selector: str) -> dict[str, str]:
    merged: dict[str, str] = {}
    for selector_list, body, _media in parse_rules(CSS_PATH.read_text(encoding="utf-8")):
        if selector in [s.strip() for s in selector_list.split(",")]:
            merged.update(declarations(body))
    assert merged, f"no rule for {selector}"
    return merged


def test_ui_css_focus_and_touch_rules():
    assert light_tokens()["--ui-touch"] == "48px"
    for selector in (".ui-button", ".ui-tile", ".ui-row-action", ".ui-card summary", ".ui-more summary",
                     ".ui-tab", ".ui-picker summary", ".ui-shortcut", ".ui-confirm summary"):
        assert _rule_with(selector).get("min-height") == "var(--ui-touch)", selector
    focus = _rule_with(".ui-page :focus-visible")
    assert focus["outline"] == "3px solid var(--ui-focus)"
    assert focus["outline-offset"] == "2px"
    # preflight F7: the frame sits outside .ui-page, so it needs the same 3 px outline
    for scope in (".ui-topbar", ".ui-notice", ".ui-foot"):
        scoped = _rule_with(f"{scope} :focus-visible")
        assert scoped["outline"] == "3px solid var(--ui-focus)" and scoped["outline-offset"] == "2px", scope


def test_ui_css_brand_hook_and_budget():
    assert light_tokens()["--ui-brand"] == "#1d4ed8"
    primary = _rule_with(".ui-button--primary")
    assert "var(--ui-brand)" in primary["background"] and primary["color"] == "var(--ui-brand-ink)"
    assert CSS_PATH.stat().st_size <= 30 * 1024


def test_ui_css_is_served(tmp_path):
    app, _holder = make_app(tmp_path)
    response = app.test_client().get("/static/ui.css")
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/css")


def test_ui_css_button_borders_meet_three_to_one_light_and_dark():
    for name, palette in (("light", light_tokens()), ("dark", dark_tokens())):
        for selector in (".ui-button", ".ui-button--primary", ".ui-button--soft", ".ui-button--danger"):
            rule = _rule_with(selector)
            value = rule.get("border-color") or rule["border"]
            token = re.search(r"var\(--ui-([a-z-]+)\)", value).group(1)
            for back in ("card", "bg"):
                got = ratio(palette[f"--ui-{token}"], palette[f"--ui-{back}"])
                assert got >= 3.0, f"{name}: {selector} border {token} on {back} is {got:.2f}:1"


def _block(media: str) -> dict[str, dict[str, str]]:
    """Rules inside "@media <media>", or outside any @media when media is ""; selector lists split."""
    found: dict[str, dict[str, str]] = {}
    for selector_list, body, med in parse_rules(CSS_PATH.read_text(encoding="utf-8")):
        if med == (f"@media {media}" if media else ""):
            for selector in selector_list.split(","):
                found.setdefault(selector.strip(), {}).update(declarations(body))
    return found


def test_ui_css_bottom_bar_on_phones_and_long_names():
    block = _block("(max-width: 639.98px)")
    tabbar = block[".ui-tabbar"]
    assert tabbar["position"] == "fixed" and tabbar["bottom"] == "0"
    assert tabbar["left"] == "0" and tabbar["right"] == "0"
    assert block[".ui-tab"]["flex-direction"] == "column"
    assert "padding-bottom" in block[".ui-agency"]
    assert _rule_with(".ui-picker summary")["overflow-wrap"] == "anywhere"
    assert _rule_with(".ui-client-main")["overflow-wrap"] == "anywhere"


def test_ui_css_frame_classes_exist():
    css = _strip(CSS_PATH.read_text(encoding="utf-8"))
    for cls in (".ui-topbar", ".ui-picker", ".ui-tabbar", ".ui-tab", ".ui-dot", ".ui-client-row", ".ui-client-main",
                ".ui-shortcut", ".ui-confirm", ".ui-notice", ".ui-alert", ".ui-h1", ".ui-foot"):
        assert cls in css, cls
    assert _rule_with(".ui-dot")["background"] == "var(--ui-bad)"


def test_ui_css_notice_links_have_a_token_colour_and_fields_are_touch_size():
    assert _rule_with(".ui-notice a")["color"] == "var(--ui-brand)"
    assert _rule_with(".ui-alert a")["color"] == "var(--ui-brand)"
    assert _rule_with(".ui-field")["min-height"] == "var(--ui-touch)"
    assert _rule_with(".ui-tab-count")["font-weight"] == "700"


def _specificity(selector: str) -> tuple[int, int, int]:
    ids = len(re.findall(r"#[\w-]+", selector))
    classes = len(re.findall(r"\.[\w-]+|\[[^\]]+\]|:(?!:)[\w-]+", selector))
    tags = len(re.findall(r"(?:^|[\s>+~])([a-z][\w-]*)", selector))
    return ids, classes, tags


def test_link_buttons_keep_their_ink_over_the_product_link_colour():
    """2.14 fix: product.css sets "body.app a" (0,1,2), which beat ".ui-button--primary" (0,1,0) on <a> buttons, so
    "Add a client" was blue words on a blue button. Each kind gets a rule for <a> that wins."""
    product = (CSS_PATH.parent / "product.css").read_text(encoding="utf-8")
    assert "body.app a { color: var(--accent); }" in product   # the rule to beat
    beat = _specificity("body.app a")
    assert beat == (0, 1, 2)
    for kind, ink in (("primary", "var(--ui-brand-ink)"), ("soft", "var(--ui-ink)"), ("danger", "var(--ui-bad)")):
        selector = f".ui-agency .ui-button--{kind}[href]"
        assert _rule_with(selector)["color"] == ink, kind
        assert _specificity(selector) > beat, kind


HEAD_OF_UI_PAGE = ".ui-agency .ui-main:has(> .ui-main-body > .ui-page) > "   # 3f: the frame classes are ui- now


def test_page_heading_sits_in_the_page_column():
    """2.14 fix: the frame's h1, alert and notice sat outside .wk and .ui-page, so the h1 ran to the window's left
    edge. They now sit in .wk (the old pages' column); on migrated pages they take the 960 px .ui-page column, and
    .ui-page fills its grid cell instead of shrinking to its content."""
    assert _specificity(".ui-agency .ui-h1") > _specificity("body.app h1")   # product.css sets the h1 font
    assert tokens(".ui-agency .ui-h1")["font-family"] == tokens(".ui-page")["font-family"]
    page = tokens(".ui-agency .ui-main-body > .ui-page")
    assert page["width"] == "100%" and page["box-sizing"] == "border-box"
    assert tokens(".ui-page")["max-width"] == "960px"
    h1 = tokens(HEAD_OF_UI_PAGE + ".ui-h1")
    assert h1 == {"max-width": "960px", "box-sizing": "border-box", "margin-inline": "auto",
                  "padding-inline": tokens(".ui-page")["padding"]}
    base = _block("")   # rules outside any @media, selector lists split
    for box in (".ui-notice", ".ui-alert"):
        got = base[HEAD_OF_UI_PAGE + box]
        assert got["box-sizing"] == "border-box" and got["margin-inline"] == "auto", box
        assert got["width"] == "calc(100% - 2 * var(--ui-space-4))", box
        assert got["max-width"] == "calc(960px - 2 * var(--ui-space-4))", box
    order = [(sel, med) for sel, _b, med in parse_rules(CSS_PATH.read_text(encoding="utf-8")) if ".ui-h1" in sel and ":has" in sel]
    # the 640 px rule comes later, so it wins; 2026-12-09: the wide Deals board's own heading rule comes last of all
    assert [med for _s, med in order] == ["", "@media (min-width: 640px)", ""]
    assert "ui-page--wide" in order[-1][0] and "ui-page--wide" not in order[0][0] + order[1][0]
    wide = _block("(min-width: 640px)")
    assert wide[HEAD_OF_UI_PAGE + ".ui-h1"]["padding-inline"] == wide[".ui-page"]["padding"]
    assert wide[HEAD_OF_UI_PAGE + ".ui-notice"]["width"] == "calc(100% - 2 * var(--ui-space-5))"
    assert wide[HEAD_OF_UI_PAGE + ".ui-alert"]["max-width"] == "calc(960px - 2 * var(--ui-space-5))"



def test_answer_thread_and_filters_have_rules():
    """Review I3 and the screens: thread rows tell customer from member and keep line breaks; filter links keep
    their ink over product.css's "body.app a"; the channel choice has a rule."""
    assert _rule_with(".ui-msg p")["white-space"] == "pre-wrap"
    assert _rule_with(".ui-msg--out")["background"] != _rule_with(".ui-msg--in")["background"]
    assert "border" in _rule_with(".ui-choice")
    assert _rule_with(".ui-agency .ui-filters a")["color"] == "var(--ui-ink)"
    assert _specificity(".ui-agency .ui-filters a") > _specificity("body.app a")


def test_fields_own_their_look_for_every_input_type():
    """3b: product.css draws text, email and password inputs only, so a .ui-field of type tel had no border or radius.
    The field must look the same whatever its type, and keep it once 3f stops loading product.css."""
    field = _rule_with(".ui-field")
    assert field["border"] == "1px solid var(--ui-edge)"
    assert field["border-radius"] == "var(--ui-radius)"
    assert field["background"] == "var(--ui-card)" and field["color"] == "var(--ui-ink)"


def test_fields_beat_the_product_input_rule():
    """3b: "body.app input[type=text]" (0,2,2) in product.css beat ".ui-field" (0,1,0), so text and email fields were
    38px with a faint border while tel fields were touch size. A scoped rule wins for every type."""
    product = (CSS_PATH.parent / "product.css").read_text(encoding="utf-8")
    assert 'body.app input[type="text"]' in product
    selector = ".ui-agency .ui-field[class]"
    rule = _rule_with(selector)
    assert _specificity(selector) > _specificity('body.app input[type="text"]')
    assert rule["min-height"] == "var(--ui-touch)" and rule["border"] == "1px solid var(--ui-edge)"
    assert rule["border-radius"] == "var(--ui-radius)" and rule["padding"] == "var(--ui-space-2) var(--ui-space-3)"


def test_disclosures_show_they_open():
    """3c screens: ".ui-more summary { display: flex }" hides the browser's marker, so "More ways to find" and "More"
    looked like plain words. A chevron after the words turns when open."""
    closed = _rule_with(".ui-more summary::after")
    assert closed["content"] == '""' and "rotate(45deg)" in closed["transform"]
    assert "rotate(-135deg)" in _rule_with(".ui-more[open] > summary::after")["transform"]
    assert _rule_with(".ui-confirm summary::after")["content"] == '""'


def test_a_confirm_that_sends_is_not_red():
    """3c screens: Email a list's "Send" disclosure used the danger red of .ui-confirm; sending is not a delete."""
    assert _rule_with(".ui-confirm--go summary")["color"] == "var(--ui-brand)"


def test_the_send_confirm_panel_stands_out():
    """3d: the invoice's "Send $249.00 to ann@x.example?" panel has a brand border, like the mocks."""
    assert _rule_with(".ui-card--ask")["border"] == "2px solid var(--ui-brand)"
