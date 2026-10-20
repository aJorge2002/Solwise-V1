"""Where each piece of text sits on a PDF page (2026-10-19). Offline; uses pypdf's own text-state machinery.

pypdf's layout mode re-flows every line into fixed-width text, which shifts a column by several characters from one line to the next.
Columns need true positions, so this reads every text-show operation with its start and end point on the page (pypdf decodes the
characters with the page's own fonts), turns rotated text the right way up, and groups the pieces into lines of phrases with x
coordinates in points. ``oriented`` uses pypdf internals pinned in pyproject (pypdf==6.20.1); if they are missing or fail on a page,
it returns None and the caller falls back to layout-mode text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import median

_NBSP = chr(160)


@dataclass(frozen=True, slots=True)
class Fragment:
    x0: float
    x1: float
    y: float
    size: float
    text: str


@dataclass(frozen=True, slots=True)
class Phrase:
    x0: float
    x1: float
    text: str
    measured: bool = True   # False when its position is estimated from its share of a longer piece of text


def oriented(page) -> tuple[list[Fragment], str] | None:
    """(every upright piece of text with its start/end x and baseline y; "right", or "rotated" with no pieces when most of the page's
    text is rotated: pypdf straightens rotated text and drops its position, so such a page is read without positions). None when
    the page cannot be read this way."""
    try:
        from pypdf.generic import ContentStream
        from pypdf._text_extraction._layout_mode._fixed_width_page import recurse_to_target_op, resolve_font
        from pypdf._text_extraction._layout_mode._text_state_manager import TextStateManager
    except ImportError:
        return None
    try:
        fonts = page._layout_mode_fonts()
        contents = page.get("/Contents")
        if contents is None:
            return [], "right"
        ops = iter(ContentStream(contents.get_object(), page.pdf, "bytes").operations)
        state = TextStateManager()
        found = []
        for operands, op in ops:
            if op in (b"BT", b"q"):
                _bts, tjs = recurse_to_target_op(ops, state, b"ET" if op == b"BT" else b"Q", fonts, False)
                found.extend(tjs)
            elif op == b"Tf":
                state.set_font(resolve_font(fonts, operands[0]), operands[1])
            else:
                state.set_state_param(op, operands)
    except Exception:   # an odd content stream: the caller uses layout text instead
        return None
    pieces: list[Fragment] = []
    rotated = 0
    for tj in found:
        text = tj.text
        if not text or not text.strip() or not getattr(tj.font, "interpretable", True):
            continue
        if tj.rotated:
            rotated += len(text)   # pypdf straightens rotated text and loses where it sat: it is read without positions instead
            continue
        try:
            x0, x1, y = float(tj.tx), float(tj.displaced_tx), float(tj.ty)
            size = float(tj.font_height or tj.font_size or 10.0)
        except Exception:
            return None
        if getattr(tj, "flip_vertical", False):
            y = -y
        pieces.append(Fragment(min(x0, x1), max(x0, x1), y, abs(size) or 10.0, text))
    upright = sum(len(p.text) for p in pieces)
    if rotated > upright:
        return [], "rotated"
    return pieces, "right"


def lines_of(pieces: list[Fragment]) -> list[list[Phrase]]:
    """Fragments -> lines (top to bottom) of phrases (left to right). Pieces closer than about one and a half spaces are one phrase;
    one piece printed with runs of spaces inside it ("Sales      100   200") is several phrases."""
    if not pieces:
        return []
    size = median(p.size for p in pieces) or 10.0
    rows: list[list[Fragment]] = []
    for piece in sorted(pieces, key=lambda p: (-p.y, p.x0)):
        if rows and abs(rows[-1][0].y - piece.y) <= 0.45 * size:
            rows[-1].append(piece)
        else:
            rows.append([piece])
    out = []
    for row in rows:
        row.sort(key=lambda p: p.x0)
        phrases: list[Phrase] = []
        for p in row:
            raw = p.text.replace(_NBSP, " ")
            per = (p.x1 - p.x0) / max(len(raw), 1)
            parts = list(re.finditer(r"\S+(?: \S+)*", raw))
            for m in parts:
                text = m.group(0)
                lead, end = p.x0 + per * m.start(), p.x0 + per * m.end()
                measured = len(parts) == 1   # one phrase per piece: its ends are where the PDF put them
                if phrases and lead - phrases[-1].x1 < 0.45 * size:
                    gap = " " if lead - phrases[-1].x1 > 0.12 * size or raw[:m.start()][-1:].isspace() else ""
                    phrases[-1] = Phrase(phrases[-1].x0, max(phrases[-1].x1, end), phrases[-1].text + gap + text,
                                         phrases[-1].measured and measured)
                else:
                    phrases.append(Phrase(lead, end, text, measured))
        if phrases:
            out.append(phrases)
    return out
