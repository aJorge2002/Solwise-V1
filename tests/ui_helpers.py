"""Page reading helpers for the UI revamp tests (standard library only).

`main_choices` and `text_links` implement rule R22 (spec section 3) clause by clause from one walk.
`visible_text`, `hrefs`, `forms` and `copy_text` read pages; `ClickPath` walks a click path in a Flask test client.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import pytest

VOID = {"input", "img", "br", "hr", "meta", "link", "source", "wbr"}
OWNERS = {"ui-tile", "ui-list", "ui-filters", "ui-times", "ui-pager"}
BUTTON_INPUTS = {"submit", "image", "button", "reset"}
SUBMIT_INPUTS = {"submit", "image"}
SKIP_TEXT = {"script", "style"}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str | None], parent: "Node | None" = None):
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[Node | str] = []

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def elements(self):
        for child in self.children:
            if isinstance(child, Node):
                yield child

    def descendants(self):
        for child in self.elements():
            yield child
            yield from child.descendants()


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def parse(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def find_main(root: Node) -> Node:
    for node in root.descendants():
        if node.tag == "main":
            return node
    raise ValueError("no <main>")


def is_frame(node: Node) -> bool:
    return "ui-frame" in node.classes or node.attrs.get("role") in ("status", "alert")


def is_owner(node: Node) -> bool:
    return bool(node.classes & OWNERS)


def is_closed_details(node: Node) -> bool:
    return node.tag == "details" and "open" not in node.attrs


def is_link(node: Node) -> bool:
    return node.tag == "a" and node.attrs.get("href") is not None


def is_button(node: Node) -> bool:
    if node.tag == "button":
        return True
    return node.tag == "input" and (node.attrs.get("type") or "text").lower() in BUTTON_INPUTS


def is_action_link(node: Node) -> bool:
    return is_link(node) and bool(node.classes & {"ui-button", "ui-tile"})


def fold(text: str) -> str:
    return " ".join(text.split())


def plain_text(node: Node, skip_frame: bool = False) -> str:
    parts: list[str] = []

    def walk(current: Node) -> None:
        for child in current.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag in SKIP_TEXT or (skip_frame and is_frame(child)):
                continue
            else:
                parts.append(" ")
                walk(child)
                parts.append(" ")

    walk(node)
    return fold("".join(parts))


class _Count:
    """One walk of <main> by R22: the main choices and the text links in page order."""

    def __init__(self) -> None:
        self.links: list[str] = []

    def count(self, main: Node) -> int:
        return self.scan(main, in_card=False)[0]

    def scan(self, node: Node, in_card: bool) -> tuple[int, int]:
        """Return (actions, closed disclosures) found under node; text links are collected on the way."""
        actions = 0
        disclosures = 0
        for child in node.elements():
            if is_frame(child):
                continue
            if "ui-pager" in child.classes:
                continue  # clause 3: a pager is no action and owns what it holds
            if is_owner(child):
                actions += 1  # a tile, list or set is one action, whatever it holds
                continue
            if is_closed_details(child):
                if in_card:
                    disclosures += 1
                else:
                    actions += 1
                continue
            if is_button(child):
                actions += 1
                continue
            if is_link(child):
                if is_action_link(child):
                    actions += 1
                else:
                    self.links.append(child.attrs["href"] or "")
                continue
            if "ui-card" in child.classes:
                if in_card:
                    inner_actions, inner_disclosures = self.scan(child, True)
                    actions += inner_actions
                    disclosures += inner_disclosures
                else:
                    inner_actions, inner_disclosures = self.scan(child, True)
                    actions += inner_actions if inner_actions else (1 if inner_disclosures else 0)
                continue
            inner_actions, inner_disclosures = self.scan(child, in_card)
            actions += inner_actions
            disclosures += inner_disclosures
        return actions, disclosures


def _walk_main(html: str) -> tuple[int, list[str]]:
    walker = _Count()
    total = walker.count(find_main(parse(html)))
    return total, walker.links


def main_choices(html: str) -> int:
    """R22: the number of main choices inside <main>."""
    return _walk_main(html)[0]


def text_links(html: str) -> list[str]:
    """R22 clause 7: the hrefs of the text links inside <main>, in page order."""
    return _walk_main(html)[1]


# ---------------------------------------------------------------- page reading


def visible_text(html: str) -> str:
    """The words of <main> outside the frame, whitespace folded."""
    return plain_text(find_main(parse(html)), skip_frame=True)


def _links(html: str, within: str | None) -> list[tuple[str, str]]:
    """(words, href) of the links, in page order."""
    found: list[tuple[str, str]] = []

    def walk(node: Node, skip_frame: bool) -> None:
        for child in node.elements():
            if skip_frame and is_frame(child):
                continue
            if is_link(child):
                found.append((plain_text(child, skip_frame), child.attrs["href"] or ""))
            walk(child, skip_frame)

    root = parse(html)
    if within == "body":
        walk(find_main(root), True)
    else:
        walk(root, False)
    return found


def hrefs(html: str, within: str | None = None) -> list[str]:
    """Link hrefs. within="body": inside <main> and outside the frame. None: the whole page."""
    return [href for _, href in _links(html, within)]


@dataclass(frozen=True)
class Button:
    words: str
    name: str
    value: str


@dataclass
class Form:
    action: str
    method: str
    fields: dict[str, list[str]] = field(default_factory=dict)  # every value a browser sends, per name
    buttons: list[Button] = field(default_factory=list)
    names: set[str] = field(default_factory=set)  # every named control, sent or not


def _button_of(node: Node) -> Button | None:
    kind = (node.attrs.get("type") or "").lower()
    if node.tag == "button":
        if kind in ("button", "reset"):
            return None
        words = plain_text(node)
        return Button(words, node.attrs.get("name") or "", node.attrs.get("value") or "")
    if node.tag == "input" and kind in SUBMIT_INPUTS:
        if kind == "image":
            words = fold(node.attrs.get("alt") or node.attrs.get("value") or "")
            return Button(words, node.attrs.get("name") or "", node.attrs.get("value") or "")
        value = node.attrs.get("value")
        return Button(fold(value) if value else "Submit", node.attrs.get("name") or "", value or "")
    return None


def _option_sent(option: Node) -> bool:
    parent = option.parent
    return "disabled" not in option.attrs and not (
        parent is not None and parent.tag == "optgroup" and "disabled" in parent.attrs
    )


def _form_of(node: Node, url: str) -> Form:
    form = Form(
        action=urljoin(url, node.attrs.get("action") or ""),
        method=(node.attrs.get("method") or "get").lower(),
    )

    def send(name: str, value: str) -> None:
        form.fields.setdefault(name, []).append(value)

    for item in node.descendants():
        name = item.attrs.get("name")
        if "disabled" in item.attrs:
            continue
        if item.tag in ("input", "button"):
            button = _button_of(item)
            if button is not None:
                form.buttons.append(button)
                if button.name:
                    form.names.add(button.name)
                continue
        if name:
            form.names.add(name)
        if item.tag == "input":
            kind = (item.attrs.get("type") or "text").lower()
            if not name or kind in BUTTON_INPUTS or kind == "file":
                continue
            if kind in ("checkbox", "radio"):
                if "checked" in item.attrs:
                    send(name, item.attrs.get("value") or "on")
            else:
                send(name, item.attrs.get("value") or "")
        elif item.tag == "textarea" and name:
            text = "".join(c for c in item.children if isinstance(c, str))
            send(name, text[1:] if text.startswith(chr(10)) else text)
        elif item.tag == "select" and name:
            options = [o for o in item.descendants() if o.tag == "option" and _option_sent(o)]
            selected = [o for o in options if "selected" in o.attrs]
            if "multiple" in item.attrs:
                chosen = selected
            else:
                chosen = (selected or options)[:1]
            for option in chosen:
                value = option.attrs.get("value")
                send(name, value if value is not None else plain_text(option))
    return form


def form_of(node: Node, url: str = "") -> Form:
    """A parsed <form> node as a Form, its action resolved against url."""
    return _form_of(node, url)


def forms(html: str, url: str = "") -> list[Form]:
    """Every form on the page with what a browser would send by default.

    A form with no action posts to the current URL, given as url. Buttons are the ones that submit
    (a <button> that is not type button or reset, an input of type submit or image).
    """
    return [_form_of(node, url) for node in parse(html).descendants() if node.tag == "form"]


# ---------------------------------------------------------------- copy scan

_JINJA = re.compile(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", re.DOTALL)
_WORD_ATTRS = ("aria-label", "alt", "title", "placeholder")


class _CopyReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip: list[str] = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in _WORD_ATTRS and value:
                self.parts.append(value)
        if tag in ("code", "script", "style") and tag not in VOID:
            self.skip.append(tag)

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def copy_text(source: str) -> str:
    """The words a visitor reads in template source: Jinja, class values, <code> and script text dropped,
    attribute words (aria-label, alt, title, placeholder) kept, entities decoded."""
    reader = _CopyReader()
    reader.feed(_JINJA.sub(" ", source))
    reader.close()
    return fold(unescape(" ".join(reader.parts)))


# ---------------------------------------------------------------- click paths


def _descend(node: Node, skip_frame: bool):
    """The descendants of node in page order; with skip_frame, the frame and what it holds are left out."""
    for child in node.elements():
        if skip_frame and is_frame(child):
            continue
        yield child
        yield from _descend(child, skip_frame)


def _top_level(root: Node, test) -> list[Node]:
    """The outermost nodes that pass test, in page order (a match inside a match is not listed again)."""
    found: list[Node] = []
    for node in root.descendants():
        if test(node) and not any(test(a) for a in _ancestors(node)):
            found.append(node)
    return found


def _ancestors(node: Node):
    current = node.parent
    while current is not None:
        yield current
        current = current.parent


def frame_links(html: str) -> list[tuple[str, str]]:
    """(words, href) of every link inside any ui-frame element, in page order."""
    found: list[tuple[str, str]] = []
    for frame in _top_level(parse(html), lambda n: "ui-frame" in n.classes):
        found += [(plain_text(n), n.attrs["href"] or "") for n in _descend(frame, False) if is_link(n)]
    return found


def find_card(html: str, heading: str) -> Node | None:
    """The ui-card with an h2 whose words equal heading, or None."""
    for node in parse(html).descendants():
        if "ui-card" in node.classes and any(h.tag == "h2" and plain_text(h) == heading for h in node.descendants()):
            return node
    return None


def card_of(html: str, heading: str) -> Node:
    """Like find_card, but a missing card fails the test."""
    node = find_card(html, heading)
    assert node is not None, f"no card headed {heading!r}"
    return node


def rows_in(node: Node) -> list[Node]:
    """The ui-row descendants of node, in order."""
    return [n for n in node.descendants() if "ui-row" in n.classes]


def _fail(message: str):
    pytest.fail(message, pytrace=False)


class ClickPath:
    """Walk a click path in a Flask test client and count the presses (redirects are not presses)."""

    def __init__(self, client) -> None:
        self.client = client
        self.presses = 0
        self.response = None
        self.html = ""
        self.url = ""
        self._open: Node | None = None

    def _land(self, response) -> None:
        self.response = response
        self.html = response.get_data(as_text=True)
        request = response.request
        query = request.query_string.decode() if request.query_string else ""
        self.url = request.path + ("?" + query if query else "")

    def start(self, url: str) -> "ClickPath":
        self._land(self.client.get(url, follow_redirects=True))
        self.presses = 0
        self._open = None
        return self

    def _scoped(self, within: str) -> list[tuple[Node, bool]]:
        """(node, skip_frame) pairs to look inside: the open disclosure if one is set, else the named scope."""
        if self._open is not None:
            return [(self._open, False)]
        root = parse(self.html)
        if within == "body":
            return [(find_main(root), True)]
        if within == "frame":
            return [(node, False) for node in _top_level(root, lambda n: "ui-frame" in n.classes)]
        if within == "notice":
            return [(node, False) for node in _top_level(root, lambda n: n.attrs.get("role") == "status")]
        if within.startswith("#"):   # 3a: one element by its id, such as the draft card or the reply form
            found = [n for n in root.descendants() if n.attrs.get("id") == within[1:]]
            if not found:
                _fail(f"no element with the id {within[1:]!r} on {self.url}")
            return [(found[0], False)]
        raise ValueError(f"unknown scope {within!r}")

    def open(self, words: str, within: str = "frame") -> "ClickPath":
        """Press a disclosure: the <details> whose <summary> words start with words. One press, no request.

        The next link or submit looks only inside it, then the scope clears."""
        self._open = None
        found = []
        for root, skip in self._scoped(within):
            for node in _descend(root, skip):
                if node.tag != "details":
                    continue
                summary = next((c for c in node.elements() if c.tag == "summary"), None)
                if summary is not None and plain_text(summary).startswith(words):
                    found.append(node)
        if not found:
            _fail(f"no disclosure with the words {words!r} on {self.url}")
        self._open = found[0]
        self.presses += 1
        return self

    def link(self, words: str, within: str = "body") -> "ClickPath":
        found = []
        for root, skip in self._scoped(within):
            for node in _descend(root, skip):
                if is_link(node):
                    found.append((plain_text(node, skip), node.attrs["href"] or ""))
        self._open = None
        exact = [href for text, href in found if text == words]
        prefix = [href for text, href in found if text.startswith(words)]
        chosen = exact or prefix
        if not chosen:
            _fail(f"no link with the words {words!r} on {self.url}")
        target = urlsplit(urljoin(self.url, chosen[0]))
        path = target.path + ("?" + target.query if target.query else "")
        self._land(self.client.get(path, follow_redirects=True))
        self.presses += 1
        return self

    def submit(self, words: str, within: str = "body", **typed: str) -> "ClickPath":
        matches = []
        for root, skip in self._scoped(within):
            for node in _descend(root, skip):
                if node.tag == "form":
                    form = _form_of(node, self.url)
                    matches += [(form, b) for b in form.buttons if b.words == words]
        self._open = None
        if not matches:
            _fail(f"no button with the words {words!r} on {self.url}")
        if len(matches) > 1:
            _fail(f"{len(matches)} buttons with the words {words!r} on {self.url}")
        form, button = matches[0]
        unknown = sorted(name for name in typed if name not in form.names)
        if unknown:
            _fail(f"the form with {words!r} on {self.url} has no field named {', '.join(unknown)}")
        data = {name: list(values) for name, values in form.fields.items()}
        try:
            with self.client.session_transaction() as session:
                csrf = session.get("csrf")
        except RuntimeError:  # the app has no secret key, so no session
            csrf = None
        if csrf:
            data["csrf"] = [csrf]
        if button.name:
            data[button.name] = [button.value]
        for name, value in typed.items():
            data[name] = list(value) if isinstance(value, (list, tuple)) else [value]
        if form.method == "post":
            response = self.client.post(form.action, data=data, follow_redirects=True)
        else:
            response = self.client.get(form.action, query_string=data, follow_redirects=True)
        self._land(response)
        self.presses += 1
        return self
