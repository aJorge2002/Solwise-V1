"""The agency's client phases: five working phases (the offer) and three holding states."""

WORKING = ("free_week", "get_found", "never_lose", "ai_calls_chat", "retainer")
HOLDING = ("prospect", "paused", "ended")
ALL = WORKING + HOLDING
LABELS = {
    "free_week": "Free week",
    "get_found": "Get found and booked",
    "never_lose": "Never lose a lead",
    "ai_calls_chat": "AI on calls and chat",
    "retainer": "Monthly retainer",
    "prospect": "Prospect",
    "paused": "Paused",
    "ended": "Ended",
}
