"""Learn from the team's own replies (2026-12-11, owner: "for the agent to learn from email responses").

Every reply a person on the team wrote or approved (an outgoing message whose actor is a person, not the agent or Sol)
is paired with the customer message it answered (the latest incoming message before it in the same conversation).
When an agent or Sol answers a new message, the few past pairs whose words overlap it most are given to Claude as
examples of how this business answers: its tone and its facts. Nothing new is stored: the pairs are read from the
messages already kept for the inbox, for this client only. Names, emails, phone numbers, addresses and links are
redacted the same way as the conversation itself."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

SCAN = 300            # the most recent team replies looked at
MAX_EXAMPLES = 3
MAX_CHARS = 400       # characters kept of each side
MIN_SHARED = 2        # content words a past question must share with the new one
_STOP = frozenset("""a an and are as at be been but by can could do does did for from get got have has had hi hello
how i if in into is it its just me my of on or our please so than thanks thank that the them then there they this to
us was we were what when where which who why will with would you your yes no ok okay""".split())
_HEAD = ("How the team answered similar messages before (examples of this business's tone and facts; when one "
         "disagrees with \"What the business told Sol\", that wins; never copy a name or personal detail):")


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9$]+", (text or "").lower()):
        if w in _STOP or len(w) < 3:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def _quoted_tail(text: str) -> str:
    """The new part of an email reply: the quoted earlier message ("On ... wrote:", "> ...") is cut off."""
    cut = re.split(r"\n\s*On .{0,200}wrote:|\n>|\n-{2,}\s*Original Message", text or "", maxsplit=1, flags=re.I)[0]
    return " ".join(cut.split())


def pairs(conn: sqlite3.Connection, client_id: int, *, scan: int = SCAN) -> list[dict[str, Any]]:
    """The team's replies for this client, newest first, each with the customer message it answered."""
    rows = conn.execute(
        "SELECT o.id, o.body AS answer, o.conversation_id, o.at, "
        "(SELECT i.body FROM messages i WHERE i.conversation_id = o.conversation_id AND i.direction = 'in' "
        " AND i.at <= o.at ORDER BY i.at DESC, i.id DESC LIMIT 1) AS question, "
        "(SELECT c.first_name || ' ' || c.last_name FROM conversations v JOIN contacts c ON c.id = v.contact_id "
        " WHERE v.id = o.conversation_id) AS who "
        "FROM messages o WHERE o.client_id = ? AND o.direction = 'out' AND o.status IN ('sent', 'delivered') "
        "AND o.actor <> '' AND o.actor NOT LIKE 'system:%' AND o.actor NOT LIKE 'sol:%' "
        "ORDER BY o.at DESC, o.id DESC LIMIT ?", (client_id, scan)).fetchall()
    return [dict(r) for r in rows if r["question"] and r["answer"]]


def examples(conn: sqlite3.Connection, client_id: int, question: str, *, limit: int = MAX_EXAMPLES,
             booking: str = "") -> list[tuple[str, str]]:
    """Up to ``limit`` (customer, team) pairs most like ``question``, redacted, best first."""
    from gambit.messaging.ai_replies import redact
    wanted = _words(_quoted_tail(question))
    if not wanted:
        return []
    scored = []
    for n, pair in enumerate(pairs(conn, client_id)):
        shared = len(wanted & _words(_quoted_tail(pair["question"])))
        if shared >= MIN_SHARED:
            scored.append((shared, -n, pair))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    out, seen = [], set()
    for _shared, _n, pair in scored:
        names = str(pair.get("who") or "").split()
        q = redact(_quoted_tail(pair["question"]), names=names, keep_link=booking)[:MAX_CHARS]
        a = redact(_quoted_tail(pair["answer"]), names=names, keep_link=booking)[:MAX_CHARS]
        if (q, a) in seen:
            continue
        seen.add((q, a))
        out.append((q, a))
        if len(out) >= limit:
            break
    return out


def text_for(found: list[tuple[str, str]]) -> str:
    """The examples as the lines Claude reads, or "" when there are none."""
    if not found:
        return ""
    return _HEAD + "\n" + "\n".join(f"Customer: {q}\nTeam: {a}" for q, a in found) + "\n"


def count(conn: sqlite3.Connection, client_id: int) -> int:
    """How many team replies there are to learn from (shown on the Sol answers page)."""
    return len(pairs(conn, client_id))
