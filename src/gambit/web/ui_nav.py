"""Which items a member sees (spec section 7). Pure: decides from the member's actions and the features, no Flask."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from gambit.crm.today import Features


@dataclass(frozen=True)
class Tile:
    key: str
    word: str
    icon: str
    endpoint: str


# key, word, icon, endpoint, the action needed (None: any member), the feature needed (None: always)
_TILES = (
    ("answer", "Answer", "i-chat", "agency_inbox", "message.read", "messaging"),
    ("calendar", "Calendar", "i-calendar", "agency_appointments", None, "capture"),
    ("customers", "Customers", "i-clients", "agency_contacts", None, None),
    ("money", "Money", "i-money", "agency_billing", "billing.manage", "money"),
)


def features_from(config: Mapping[str, Any], *, ai_replies: bool, ai_agents: bool) -> Features:
    return Features(messaging=config.get("MESSAGING_RUNTIME") is not None, capture=config.get("CAPTURE") is not None,
                    money=config.get("MONEY") is not None, ai_replies=bool(ai_replies), ai_agents=bool(ai_agents))


def tiles_shown(can: Collection[str], features: Features) -> list[Tile]:
    return [Tile(key, word, icon, endpoint) for key, word, icon, endpoint, action, feature in _TILES
            if (action is None or action in can) and (feature is None or getattr(features, feature))]
