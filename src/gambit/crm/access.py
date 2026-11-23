"""Who may do what in the CRM (pure, no I/O): actors, the action catalog, the role matrix and the agent rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

BULK_LIMIT = 25   # an agent touching more contacts than this waits for a member's approval

ACTIONS = frozenset({
    "client.create", "client.update", "client.set_phase", "client.archive", "client.delete", "checklist.update",
    "contact.create", "contact.update", "contact.archive", "contact.delete", "contact.bulk_update", "contact.import",
    "contact.export",
    "tag.create", "tag.update", "tag.delete", "tag.assign",
    "field.create", "field.update", "field.delete", "field.set_value",
    "note.create", "consent.record", "template.create", "template.apply",
    "member.manage", "agent.manage", "approval.decide", "activity.read",
    "message.send", "message.read", "messaging.setup",   # project 2 (2026-11-22)
})

_STAFF = frozenset({
    "client.update", "client.set_phase", "checklist.update", "contact.create", "contact.update", "contact.archive",
    "contact.bulk_update", "contact.import", "tag.create", "tag.update", "tag.delete", "tag.assign", "field.create",
    "field.update", "field.delete", "field.set_value", "note.create", "consent.record", "template.apply", "activity.read",
    "message.send", "message.read",
})

# Admin differs from owner only in the service-level rule that an admin cannot change or remove an owner.
ROLE_ACTIONS: dict[str, frozenset[str]] = {
    "owner": ACTIONS,
    "admin": ACTIONS,
    "staff": _STAFF,
    "client": frozenset(),   # reserved for client logins (project 8)
}

AGENT_NEVER = frozenset({"client.delete", "contact.delete", "contact.export", "member.manage", "agent.manage",
                         "approval.decide", "messaging.setup"})
_ALWAYS_QUEUE = frozenset({"contact.import", "client.archive"})

Decision = Literal["allow", "queue", "deny"]


@dataclass(frozen=True)
class Actor:
    kind: Literal["user", "agent"]
    id: str

    @classmethod
    def user(cls, user_id: str) -> Actor:
        return cls("user", str(user_id))

    @classmethod
    def agent(cls, agent_id: int | str) -> Actor:
        return cls("agent", str(agent_id))

    @property
    def is_agent(self) -> bool:
        return self.kind == "agent"

    def __str__(self) -> str:
        return f"{self.kind}:{self.id}"


def needs_approval(action: str, *, count: int = 1, consent_status: str | None = None, reply: bool = True) -> bool:
    """Whether an agent's call waits for a member (members never wait). ``reply``: for ``message.send``, whether the
    contact wrote or called on that channel in the last 24 hours."""
    if action in _ALWAYS_QUEUE or count > BULK_LIMIT:
        return True
    if action == "message.send":
        return not reply
    # An agent may only record an opt-out on its own; anything else could start or undo contact permission.
    return action == "consent.record" and consent_status != "opted_out"


def decide(allowed: frozenset[str], action: str, *, is_agent: bool, count: int = 1,
           consent_status: str | None = None, reply: bool = True) -> Decision:
    """``allowed`` is a member's role set or an agent's allowed actions."""
    if action not in ACTIONS or action not in allowed:
        return "deny"
    if not is_agent:
        return "allow"
    if action in AGENT_NEVER:
        return "deny"
    return "queue" if needs_approval(action, count=count, consent_status=consent_status, reply=reply) else "allow"
