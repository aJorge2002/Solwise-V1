"""ui.css (spec 6.1): tokens, contrast, selectors, focus and touch rules, brand hook, size budget."""

from __future__ import annotations

import re
from pathlib import Path

from test_auth import make_app

CSS_PATH = Path(__file__).parents[1] / "src" / "gambit" / "web" / "static" / "ui.css"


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
EDGE_PAIRS = [("edge", "card"), ("edge", "bg"), ("focus", "card"), ("focus", "bg")]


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
                assert not re.match(r"[a-z]", compound) or compound in {"summary", "meter", "svg", "p", "span", "h2", "h3", "strong", "a", "li", "ul", "form", "button"}, compound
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
    for selector in (".ui-button", ".ui-tile", ".ui-row-action", ".ui-card summary", ".ui-more summary"):
        assert _rule_with(selector).get("min-height") == "var(--ui-touch)", selector
    focus = _rule_with(".ui-page :focus-visible")
    assert focus["outline"] == "3px solid var(--ui-focus)"
    assert focus["outline-offset"] == "2px"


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
