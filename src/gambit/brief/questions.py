"""The seven setup questions behind the free business brief (2026-11-08 onboarding spec). Pure data and checks, no I/O.

Answers are stable ids plus short free text the owner typed. Nothing here infers revenue, size, location or maturity from
a category; the brief may only repeat what the owner said. Editing an answer clears whatever depended on it (the
follow-up depends on questions 1-3; the brief depends on everything)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

TOTAL = 7
DESCRIPTION_CHARS = 240
GOAL_TEXT_CHARS = 500
OBSTACLE_CHARS = 500
FOLLOW_TEXT_CHARS = 500
FREE_TEXT_TOTAL = 2500
UNSURE = "unsure"


@dataclass(frozen=True)
class Option:
    id: str
    label: str
    hint: str = ""


BUSINESS_TYPES = (
    Option("service", "Services or client work"),
    Option("retail", "Retail or ecommerce"),
    Option("hospitality", "Food or hospitality"),
    Option("digital", "Digital products or software"),
    Option("prelaunch", "I am getting ready to launch"),
    Option("other", "Something else"),
)
GOALS = (
    Option("profit", "Understand my profit"),
    Option("sales", "Understand my sales"),
    Option("priorities", "Choose my next priority"),
    Option("decision", "Make a business decision"),
    Option("unsure", "I am not sure yet"),
)
PRELAUNCH_GOAL_LABELS = {"profit": "Understand my likely costs and pricing", "sales": "Plan how to find my first customers"}
CHIPS = {
    "profit": ("I am busy, but profit feels unclear", "My costs keep changing", "I am unsure what to charge",
               "I do not know where to look"),
    "sales": ("Sales change from week to week", "I do not know what drives sales", "I get interest, but few purchases",
              "I am not sure what to measure"),
    "priorities": ("Everything feels urgent", "I have too many ideas", "I know the problem, but not the next step",
                   "I struggle to follow through"),
    "decision": ("I am comparing a few options", "I do not know what information I need",
                 "I worry about choosing the wrong thing", "I need to make the decision soon"),
    "unsure": ("I want a clearer view of the business", "I feel stuck", "My records are hard to understand",
               "I am starting from scratch"),
    "prelaunch:profit": ("I do not know my costs", "I am unsure what to charge", "I am comparing business models",
                         "I need a starting point"),
    "prelaunch:sales": ("I do not know who to target", "I need my first offer", "I am unsure where to reach customers",
                        "I need a starting point"),
}
# Question 4 when the AI is unavailable, unhelpful or the obstacle was skipped: (question, options).
DEFAULT_FOLLOW_UPS = {
    "profit": ("Which part is hardest to see clearly?",
               ("What is left after costs", "Which products or jobs are worthwhile", "Whether my prices cover the work")),
    "sales": ("Where would you like more clarity?",
              ("Which products or services sell", "Which customers buy again", "Where sales slow down")),
    "priorities": ("What most often stops the next step?",
                   ("Too many competing tasks", "Not enough information", "Limited time to act")),
    "decision": ("What decision are you weighing?",
                 ("Pricing or an offer", "Spending or hiring", "A new product, service, or market", "Something else")),
    "unsure": ("Which starting point feels most useful?",
               ("Understand what my records show", "Organize one business decision", "Decide what to work on first")),
    "prelaunch:profit": ("What do you need to work out first?",
                         ("Costs to deliver one sale", "A starting price", "Expenses before launch")),
    "prelaunch:sales": ("What do you need to test first?",
                        ("Who the first customer is", "What offer they would buy", "Where to reach them")),
}
NOT_SURE = "I am not sure yet"
RECORDS = (
    Option("sales_records", "Sales or order records"),
    Option("costs", "Expenses or cost records"),
    Option("business_report", "A business report or spreadsheet"),
    Option("notes", "Notes and questions"),
    Option("nothing_yet", "I need help getting started"),
)
FREQUENCIES = (
    Option("monthly", "Once a month"),
    Option("weekly", "Once a week"),
    Option("frequent", "Several times a week"),
    Option("unsure", "I am not sure yet"),
)
TIMES = (
    Option("10", "About 10 minutes"),
    Option("20", "About 20 minutes"),
    Option("45", "About 45 minutes"),
    Option("unsure", "Help me choose a small first step"),
)

HEADINGS = {
    1: ("What kind of business are you working on?", "Choose the closest fit."),
    2: ("What would make the biggest difference right now?", "Choose one. We will start there."),
    3: ("What is making that difficult?", "A sentence is enough. You can also pick a starting point."),
    4: ("", "Choose one, or answer in your own words."),
    5: ("What could you use for your first business review?", "Select all that apply."),
    6: ("How often would you like to check in on the business?", "Choose one."),
    7: ("How much time can you give your first step?", "Choose one."),
}
# Which answers each step owns, and which later answers a change to it makes stale.
STEP_FIELDS = {
    1: ("business_type", "business_description"), 2: ("primary_goal", "goal_text"), 3: ("obstacle",),
    4: ("follow_up_answer", "follow_up_text"), 5: ("available_records",), 6: ("review_frequency",), 7: ("time_available",),
}
ANSWER_IDS = ("business_type", "business_description", "primary_goal", "goal_text", "obstacle", "follow_up_answer",
              "available_records", "review_frequency", "time_available")


def _clip(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def label_of(options: tuple[Option, ...], value: str | None) -> str:
    return next((o.label for o in options if o.id == value), "")


def goal_options(answers: dict[str, Any]) -> list[Option]:
    if answers.get("business_type") == "prelaunch":
        return [Option(o.id, PRELAUNCH_GOAL_LABELS.get(o.id, o.label)) for o in GOALS]
    return list(GOALS)


def branch(answers: dict[str, Any]) -> str:
    """Which chips and default follow-up apply: the goal, or a prelaunch variant of profit/sales."""
    goal = answers.get("primary_goal") or UNSURE
    if answers.get("business_type") == "prelaunch" and goal in ("profit", "sales"):
        return f"prelaunch:{goal}"
    return goal


def chips(answers: dict[str, Any]) -> tuple[str, ...]:
    return CHIPS.get(branch(answers), CHIPS["unsure"])


def default_follow_up(answers: dict[str, Any]) -> dict[str, Any]:
    question, labels = DEFAULT_FOLLOW_UPS.get(branch(answers), DEFAULT_FOLLOW_UPS["unsure"])
    return {"source": "default", "acknowledgement": "", "question": question,
            "options": [{"id": f"option_{n}", "label": text} for n, text in enumerate(labels, start=1)]}


def follow_up_options(follow_up: dict[str, Any]) -> list[dict[str, str]]:
    """The follow-up's options, always ending with an uncertain choice (the app adds it, never the model)."""
    options = list(follow_up.get("options") or [])
    if not any(o["label"].strip().lower().rstrip(".") in ("i am not sure yet", "i'm not sure", "something else") for o in options):
        options.append({"id": "not_sure", "label": NOT_SURE})
    return options


def goal_phrase(answers: dict[str, Any]) -> str:
    """The owner's goal in their terms, for the brief, pricing and the first paid session."""
    goal, text = answers.get("primary_goal"), answers.get("goal_text") or ""
    if (not goal or goal == UNSURE) and text:
        return text if len(text) <= 80 else text[:77].rstrip() + "..."
    if goal and goal != UNSURE:
        return next(o.label for o in goal_options(answers) if o.id == goal)
    return "Find a clearer starting point"


WORK_ON = {"profit": "your profit", "sales": "your sales", "priorities": "your next priority",
           "decision": "your business decision"}
PRELAUNCH_WORK_ON = {"profit": "your costs and pricing", "sales": "finding your first customers"}


def work_on_phrase(answers: dict[str, Any]) -> str:
    """The goal as the object of "Let's work on ...": "your profit", or the owner's own words."""
    goal = answers.get("primary_goal")
    if answers.get("business_type") == "prelaunch" and goal in PRELAUNCH_WORK_ON:
        return PRELAUNCH_WORK_ON[goal]
    if goal in WORK_ON:
        return WORK_ON[goal]
    text = (answers.get("goal_text") or "").rstrip(".")
    return f"\u201c{text[:80]}\u201d" if text else "your business"


@dataclass
class StepResult:
    changes: dict[str, Any] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


def read_step(step: int, form: Any, answers: dict[str, Any]) -> StepResult:
    """Validate one screen's form. Only known ids are kept; free text is trimmed to its limit."""
    out = StepResult()
    get = form.get
    if step == 1:
        value = get("business_type")
        if value not in {o.id for o in BUSINESS_TYPES}:
            out.errors["business_type"] = "Choose the closest fit, or Something else."
            return out
        description = _clip(get("business_description"), DESCRIPTION_CHARS)
        if value == "other" and not description:
            out.errors["business_description"] = "Describe your business in a sentence."
            return out
        out.changes = {"business_type": value, "business_description": description}
    elif step == 2:
        value = get("primary_goal")
        text = _clip(get("goal_text"), GOAL_TEXT_CHARS)
        if value not in {o.id for o in GOALS}:
            if len(text) >= 3:          # a goal in their own words, without a choice
                value = UNSURE
            else:
                out.errors["primary_goal"] = "Choose one, or tell us in your own words."
                return out
        out.changes = {"primary_goal": value, "goal_text": text}
    elif step == 3:
        out.changes = {"obstacle": "" if get("skip") else _clip(get("obstacle"), OBSTACLE_CHARS)}
    elif step == 4:
        options = {o["id"] for o in follow_up_options(answers.get("follow_up") or default_follow_up(answers))}
        value = get("follow_up_answer")
        text = _clip(get("follow_up_text"), FOLLOW_TEXT_CHARS)
        if value not in options and len(text) < 2:
            out.errors["follow_up_answer"] = "Choose one, or answer in your own words."
            return out
        out.changes = {"follow_up_answer": value if value in options else "", "follow_up_text": text}
    elif step == 5:
        picked = [v for v in form.getlist("available_records") if v in {o.id for o in RECORDS}]
        if not picked:
            out.errors["available_records"] = "Select at least one, or I need help getting started."
            return out
        if "nothing_yet" in picked and len(picked) > 1:
            out.errors["available_records"] = "I need help getting started cannot be combined with the others."
            return out
        out.changes = {"available_records": picked}
    elif step == 6:
        value = get("review_frequency")
        if value not in {o.id for o in FREQUENCIES}:
            out.errors["review_frequency"] = "Choose one."
            return out
        out.changes = {"review_frequency": value}
    elif step == 7:
        value = get("time_available")
        if value not in {o.id for o in TIMES}:
            out.errors["time_available"] = "Choose one."
            return out
        out.changes = {"time_available": value}
    if sum(len(str(out.changes.get(k) or answers.get(k) or "")) for k in
           ("business_description", "goal_text", "obstacle", "follow_up_text")) > FREE_TEXT_TOTAL:
        out.errors["form"] = "That is more text than the brief can use. Please shorten one of your answers."
        out.changes = {}
    return out


def apply(answers: dict[str, Any], step: int, changes: dict[str, Any]) -> tuple[dict[str, Any], bool, bool]:
    """New answers after a step, plus (follow_up_stale, brief_stale). Unaffected answers are kept."""
    merged = dict(answers)
    changed = {k for k, v in changes.items() if merged.get(k) != v}
    merged.update(changes)
    done = set(merged.get("_steps") or [])
    done.add(step)
    merged["_steps"] = sorted(done)
    follow_stale = bool(changed & {"business_type", "primary_goal", "goal_text", "obstacle"})
    if follow_stale:
        for key in ("follow_up", "follow_up_answer", "follow_up_text"):
            merged.pop(key, None)
        merged["_steps"] = [s for s in merged["_steps"] if s != 4]
    return merged, follow_stale, bool(changed) or follow_stale


def next_step(answers: dict[str, Any]) -> int | None:
    done = set(answers.get("_steps") or [])
    return next((n for n in range(1, TOTAL + 1) if n not in done), None)


def recap(answers: dict[str, Any]) -> list[tuple[int, str, str]]:
    """User-confirmed facts for the context rail and the review list: (step, label, value)."""
    rows: list[tuple[int, str, str]] = []
    if answers.get("business_type"):
        value = label_of(BUSINESS_TYPES, answers["business_type"])
        if answers.get("business_description"):
            value = answers["business_description"] if answers["business_type"] == "other" else f"{value}: {answers['business_description']}"
        rows.append((1, "Business", value))
    if answers.get("primary_goal"):
        rows.append((2, "Goal", "Your own goal" if answers["primary_goal"] == UNSURE and answers.get("goal_text")
                     else goal_phrase(answers)))
    if 3 in (answers.get("_steps") or []):
        rows.append((3, "What makes it hard", answers.get("obstacle") or "Skipped"))
    if answers.get("follow_up_answer") or answers.get("follow_up_text"):
        rows.append((4, "Follow-up", follow_up_answer_text(answers)))
    if answers.get("available_records"):
        rows.append((5, "You have", ", ".join(label_of(RECORDS, r) for r in answers["available_records"])))
    if answers.get("review_frequency"):
        rows.append((6, "Check-ins", label_of(FREQUENCIES, answers["review_frequency"])))
    if answers.get("time_available"):
        rows.append((7, "Time for a first step", label_of(TIMES, answers["time_available"])))
    return rows


def follow_up_answer_text(answers: dict[str, Any]) -> str:
    if answers.get("follow_up_text"):
        return answers["follow_up_text"]
    follow = answers.get("follow_up") or default_follow_up(answers)
    return next((o["label"] for o in follow_up_options(follow) if o["id"] == answers.get("follow_up_answer")), "")


def minutes(answers: dict[str, Any]) -> int:
    """The most minutes the first action may take."""
    return int(answers["time_available"]) if str(answers.get("time_available", "")).isdigit() else 10


def model_input(answers: dict[str, Any], capabilities: list[str]) -> dict[str, Any]:
    """The only evidence the model sees: validated answers, as labels, plus the server's capability list."""
    follow = answers.get("follow_up") or {}
    return {
        "schema_version": 1,
        "business_type": label_of(BUSINESS_TYPES, answers.get("business_type")),
        "business_description": answers.get("business_description") or "",
        "primary_goal": "" if answers.get("primary_goal") == UNSURE else goal_phrase(answers),
        "goal_text": answers.get("goal_text") or "",
        "obstacle": answers.get("obstacle") or "",
        "follow_up_answer": (f"{follow['question']} {follow_up_answer_text(answers)}".strip()
                             if follow.get("question") else follow_up_answer_text(answers)),
        "available_records": [label_of(RECORDS, r) for r in answers.get("available_records") or []],
        "review_frequency": label_of(FREQUENCIES, answers.get("review_frequency")),
        "time_available": f"{minutes(answers)} minutes",
        "verified_capabilities": capabilities,
    }


def provided_ids(answers: dict[str, Any]) -> set[str]:
    """Answer ids that hold something the owner actually said (a brief may only cite these)."""
    present = {k for k in ANSWER_IDS if answers.get(k)}
    if answers.get("follow_up_text"):
        present.add("follow_up_answer")
    return present
