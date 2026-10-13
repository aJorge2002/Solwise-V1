"""The two-question welcome flow behind ``/start``, and the copy for the owner and analyst pages.

Pure data and lookups, no I/O. The visitor's answers travel in the page address only
(``?role=&goal=``): each answer is a plain link, so the flow works without JavaScript, the
browser's Back button works and the server stores nothing. Anything that is not a known answer
is ignored, never echoed back.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Choice:
    key: str
    label: str
    hint: str
    icon: str = ""


@dataclass(frozen=True)
class Result:
    """A finished flow: one recommendation and the one place its button goes."""

    title: str
    text: str
    action: str
    endpoint: str  # Flask endpoint; "workspace" is swapped for sign-in when accounts are on and nobody is signed in


ROLES: tuple[Choice, ...] = (
    Choice("owner", "I run a business", "See what public information says about it.", "i-store"),
    Choice("analyst", "I'm an analyst", "Research businesses with sources you can cite.", "i-analyst"),
    Choice("explorer", "I'm exploring", "Start with a real example: Apple.", "i-compass"),
)

GOALS: dict[str, tuple[Choice, ...]] = {
    "owner": (
        Choice("understand", "Understand my business", "What the public record shows about it."),
        Choice("opportunities", "Find opportunities", "Possible openings, each with its evidence."),
        Choice("example", "Explore a real example", "Five short questions about Apple."),
    ),
    "analyst": (
        Choice("research", "Explore business research", "Find businesses and read sourced findings."),
        Choice("platform", "Understand the platform", "How every finding is checked and labelled."),
        Choice("example", "See the example analysis", "Apple's last two years, every number sourced."),
    ),
}

ROLE_PAGES = {"owner": "for_owners", "analyst": "for_analysts"}

APPLE = Result(
    "Start with a real example.",
    "Five short questions about Apple's last two fiscal years. Every number links to Apple's annual report.",
    "Explore Apple",
    "apple_demo",
)

RESULTS: dict[tuple[str, str], Result] = {
    ("owner", "understand"): Result(
        "Start with your own business.",
        "Find it in public map data, then see what its website says, with every source shown.",
        "Find my business", "owner_start"),
    ("owner", "opportunities"): Result(
        "Look for openings, with evidence.",
        "Solwise points out possible opportunities from public sources and labels each one as worth checking, never as fact.",
        "Find my business", "owner_start"),
    ("owner", "example"): APPLE,
    ("analyst", "research"): Result(
        "Research a business with sources.",
        "Save local businesses from public map data, then read findings with quotes and links.",
        "Open the workspace", "workspace"),
    ("analyst", "platform"): Result(
        "See how Solwise checks its work.",
        "Every finding carries a label that says how sure it is, and links to where it came from.",
        "How it works for analysts", "for_analysts"),
    ("analyst", "example"): APPLE,
}


def role(key: str | None) -> Choice | None:
    """A role that has a second question (exploring has none: it links straight to Apple)."""
    return next((c for c in ROLES if c.key == key and c.key in GOALS), None)


def goal(role_key: str | None, key: str | None) -> Choice | None:
    return next((c for c in GOALS.get(role_key or "", ()) if c.key == key), None)


def step(role_key: str | None, goal_key: str | None) -> tuple[str, Choice | None, Choice | None]:
    """Which screen an address shows: ("role"|"goal"|"result", chosen role, chosen goal)."""
    chosen_role = role(role_key)
    if chosen_role is None:
        return "role", None, None
    chosen_goal = goal(chosen_role.key, goal_key)
    if chosen_goal is None:
        return "goal", chosen_role, None
    return "result", chosen_role, chosen_goal


def result(role_key: str, goal_key: str) -> Result:
    return RESULTS[(role_key, goal_key)]
