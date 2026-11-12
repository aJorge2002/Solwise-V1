"""The setup questions behind the free business brief. Pure data and checks, no I/O.

2026-11-10 (owner, after a real owner's test): four short screens instead of seven, options written as situations an
owner feels with a one-line example under each, and a "Not sure" choice wherever the owner picks what to work on.
Check-in frequency and time-for-a-first-step are no longer asked (neither changed the brief; the first step defaults to
10 minutes and Pricing simply shows no suggested plan). Old answer ids stay valid: ``GOAL_BRANCH`` maps every goal id,
old and new, to the brief template it uses, so saved drafts and briefs keep working.

2026-11-10 (owner, later): five screens. Question 2 takes the owner's website address (optional); the app reads it the
way Research does (``brief/website.py``) and the brief may quote it. Two reward screens sit between questions (a
fictional example brief after question 1, what was read after question 2); they hold no answers.

Answers are stable ids plus short free text the owner typed. Nothing here infers revenue, size, location or maturity from
a category; the brief may only repeat what the owner said. Editing an answer clears whatever depended on it (step 4's
options depend on steps 1 and 3; the brief depends on everything)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gambit.brief import website as w

TOTAL = 5
WEBSITE_CHARS = 200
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
    Option("service", "Cleaning, repairs or other services", "e.g. cleaning, landscaping, plumbing, a salon"),
    Option("retail", "A shop or online store", "e.g. a corner store, boutique or Etsy shop"),
    Option("hospitality", "Food or drink", "e.g. a caf\u00e9, food truck or catering"),
    Option("digital", "Digital products or software", "e.g. apps, courses or templates"),
    Option("prelaunch", "I'm getting ready to launch", "e.g. you haven't made your first sale yet"),
    Option("other", "Something else", "Tell us in a few words below"),
)
GOALS = (
    Option("money_left", "I'm busy, but there's never enough money left",
           "e.g. booked all month, but the bank account doesn't show it"),
    Option("worth_it", "I don't know which jobs or products are worth it",
           "e.g. not sure if big jobs pay better than small ones"),
    Option("sales_change", "Sales went up or down and I don't know why",
           "e.g. last month was slow and you're not sure what changed"),
    Option("priorities", "I have too much to do and don't know what to tackle first", "e.g. ten ideas, no time"),
    Option("decision", "I have a decision to make", "e.g. raise prices, hire someone, buy a van"),
    Option("unsure", "Not sure \u2014 help me figure it out", "We'll ask one simple question next"),
)
PRELAUNCH_GOALS = (
    Option("profit", "Work out my costs and what to charge", "e.g. what one job or sale really costs you"),
    Option("sales", "Find my first customers", "e.g. who they are and where to reach them"),
    Option("priorities", "I have too much to do and don't know what to tackle first", "e.g. ten ideas, no time"),
    Option("decision", "I have a decision to make", "e.g. which service to offer first"),
    Option("unsure", "Not sure \u2014 help me figure it out", "We'll ask one simple question next"),
)
# Every goal id ever stored (the 2026-11-08 ids profit/sales included) -> the brief template it uses.
GOAL_BRANCH = {"money_left": "profit", "worth_it": "profit", "profit": "profit", "sales_change": "sales", "sales": "sales",
               "priorities": "priorities", "decision": "decision", "unsure": "unsure"}
# The goal in a few plain words, for the brief, Pricing and the first paid session.
GOAL_PHRASES = {"money_left": "Keep more of what you earn", "worth_it": "See which work is worth it",
                "sales_change": "Understand why sales changed", "profit": "Understand my profit", "sales": "Understand my sales",
                "priorities": "Choose what to tackle first", "decision": "Make a business decision"}
PRELAUNCH_PHRASES = {"profit": "Work out my costs and what to charge", "sales": "Find my first customers"}

# Step 3: one simple question for each goal: (question, ((id, label, hint), ...)). "Not sure" is added by the app.
FOLLOW_UPS: dict[str, tuple[str, tuple[tuple[str, str, str], ...]]] = {
    "money_left": ("Where do you think the money goes?", (
        ("costs_up", "Costs keep creeping up", "e.g. supplies, fuel or rent went up"),
        ("prices_low", "My prices might be too low", "e.g. you haven't raised prices in a while"),
        ("late_pay", "Customers pay late", "e.g. invoices sit unpaid for weeks"))),
    "worth_it": ("What are you trying to compare?", (
        ("job_size", "Big jobs and small jobs", "e.g. a full remodel versus a quick fix"),
        ("products", "Different products or services", "e.g. which ones actually make money"),
        ("customers", "Different customers", "e.g. regulars versus one-off clients"))),
    "sales_change": ("What happened?", (
        ("dropped", "Sales dropped", "e.g. fewer bookings or orders than usual"),
        ("up_no_money", "Sales went up, but it didn't feel like it", "e.g. busier, but no extra money"),
        ("swings", "Sales go up and down a lot", "e.g. some weeks great, some empty"))),
    "priorities": ("What gets in the way most?", (
        ("too_many", "Too many things at once", "e.g. jobs, paperwork and marketing all at once"),
        ("what_matters", "Not sure what matters most", "e.g. every task feels urgent"),
        ("follow_through", "No time to follow through", "e.g. plans slip by the end of the week"))),
    "decision": ("What is the decision about?", (
        ("prices", "Prices", "e.g. raising rates or changing packages"),
        ("spending", "Spending or hiring", "e.g. a new van, tool or helper"),
        ("new_thing", "Something new", "e.g. a new service, product or location"))),
    "unsure": ("Which sounds most like you?", (
        ("tight", "Money is tight", "e.g. bills feel hard to cover"),
        ("slow", "Work is slow", "e.g. fewer customers than you'd like"),
        ("overwhelmed", "I'm overwhelmed", "e.g. too much to keep track of"))),
    "prelaunch:profit": ("What do you need to work out first?", (
        ("one_sale", "What one job or sale costs me", "e.g. materials and time for one job"),
        ("price", "What to charge", "e.g. by the hour or by the job"),
        ("startup", "What I need to spend before I open", "e.g. tools, licences, a website"))),
    "prelaunch:sales": ("What do you need to figure out first?", (
        ("who", "Who my first customer is", "e.g. homeowners, offices, other businesses"),
        ("offer", "What they would buy", "e.g. one service or product to start with"),
        ("where", "Where to find them", "e.g. word of mouth, local groups, online"))),
}
FOLLOW_UPS["profit"], FOLLOW_UPS["sales"] = FOLLOW_UPS["money_left"], FOLLOW_UPS["sales_change"]
# "Not sure" at step 2, then a situation at step 3: the brief starts from the matching template.
UNSURE_LEADS_TO = {"tight": "profit", "slow": "sales", "overwhelmed": "priorities"}
NOT_SURE = "Not sure"
NOT_SURE_HINT = "That's fine. We'll start with the basics"
RECORDS = (
    Option("sales_records", "Sales or invoices", "e.g. a Square or Stripe export"),
    Option("costs", "Receipts or expense lists", "e.g. a bank statement or a pile of receipts"),
    Option("business_report", "A report from my bookkeeper or software", "e.g. a profit and loss from QuickBooks"),
    Option("notes", "Just notes in my head", "e.g. you know roughly what comes in"),
    Option("nothing_yet", "Nothing yet", "That's fine. Your first step will help you start"),
)
# No longer asked (2026-11-10); kept so answers saved before then still read back.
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
    1: ("What kind of business do you run?", "Pick the closest fit."),
    2: ("Got a website? Drop it in.", "We'll read it, and your brief can quote it. No website is fine too."),
    3: ("What's bugging you most right now?", "Pick the closest. There's no wrong answer."),
    4: ("", "Pick one. Add a few words if you like."),
    5: ("What do you have on hand?", "Pick any. No files needed today."),
}
# 2026-11-12 (owner: "sleek, friendly", after a consumer onboarding example): one emoji per answer, shown in a tinted
# circle beside the option. Decoration only (hidden from screen readers); an id without one gets the generic mark.
ICONS = {
    # question 1
    "service": "\U0001f9f9", "retail": "\U0001f6cd️", "hospitality": "☕", "digital": "\U0001f4bb",
    "prelaunch": "\U0001f680", "other": "✨",
    # question 3
    "money_left": "\U0001f4b8", "worth_it": "⚖️", "sales_change": "\U0001f4c9", "priorities": "\U0001f5c2️",
    "decision": "\U0001f914", "unsure": "\U0001f9ed", "profit": "\U0001f9ee", "sales": "\U0001f44b",
    # question 4
    "costs_up": "\U0001f4c8", "prices_low": "\U0001f3f7️", "late_pay": "⏳", "job_size": "\U0001f4cf",
    "products": "\U0001f4e6", "customers": "\U0001f465", "dropped": "\U0001f4c9", "up_no_money": "\U0001f937",
    "swings": "\U0001f3a2", "too_many": "\U0001f939", "what_matters": "\U0001f3af", "follow_through": "⏰",
    "prices": "\U0001f3f7️", "spending": "\U0001f690", "new_thing": "✨", "tight": "\U0001f4b8", "slow": "\U0001f422",
    "overwhelmed": "\U0001f635", "one_sale": "\U0001f9ee", "price": "\U0001f3f7️", "startup": "\U0001f6e0️",
    "who": "\U0001f64b", "offer": "\U0001f381", "where": "\U0001f4cd", "not_sure": "\U0001f914",
    # question 5
    "sales_records": "\U0001f4c8", "costs": "\U0001f9fe", "business_report": "\U0001f4ca", "notes": "\U0001f4dd",
    "nothing_yet": "\U0001f331",
    # question 2
    "website_none": "\U0001f310",
}
DEFAULT_ICON = "•"

# Which answers each step owns.
STEP_FIELDS = {
    1: ("business_type", "business_description"), 2: ("website",), 3: ("primary_goal", "goal_text"),
    4: ("follow_up_answer", "follow_up_text", "obstacle"), 5: ("available_records",),
}
ANSWER_IDS = ("business_type", "business_description", "website", "primary_goal", "goal_text", "obstacle",
              "follow_up_answer", "available_records", "review_frequency", "time_available")
# The reward screen shown after a question, when it has one (routes in web/brief_routes.py).
REWARDS = {1: "onboarding_peek", 2: "onboarding_site"}


def _clip(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def label_of(options: tuple[Option, ...], value: str | None) -> str:
    return next((o.label for o in options if o.id == value), "")


def goal_options(answers: dict[str, Any]) -> list[Option]:
    return list(PRELAUNCH_GOALS if answers.get("business_type") == "prelaunch" else GOALS)


def _goal_key(answers: dict[str, Any]) -> str:
    """The follow-up key: the goal id, or a prelaunch variant of profit/sales."""
    goal = answers.get("primary_goal") or UNSURE
    if goal not in GOAL_BRANCH:
        goal = UNSURE
    if answers.get("business_type") == "prelaunch" and goal in ("profit", "sales"):
        return f"prelaunch:{goal}"
    return goal


def branch(answers: dict[str, Any]) -> str:
    """Which brief template applies. "Not sure" plus a step-3 situation leads to that situation's template."""
    key = _goal_key(answers)
    if key.startswith("prelaunch:"):
        return key
    goal = GOAL_BRANCH[key]
    if goal == UNSURE and answers.get("follow_up_answer") in UNSURE_LEADS_TO:
        return UNSURE_LEADS_TO[answers["follow_up_answer"]]
    return goal


def default_follow_up(answers: dict[str, Any]) -> dict[str, Any]:
    question, options = FOLLOW_UPS.get(_goal_key(answers), FOLLOW_UPS["unsure"])
    return {"source": "default", "acknowledgement": "", "question": question,
            "options": [{"id": oid, "label": label, "hint": hint} for oid, label, hint in options]}


def follow_up_options(follow_up: dict[str, Any]) -> list[dict[str, str]]:
    """The follow-up's options, always ending with an uncertain choice (the app adds it, never the model)."""
    options = list(follow_up.get("options") or [])
    if not any(o["label"].strip().lower().rstrip(".") in ("not sure", "i am not sure yet", "i'm not sure", "something else")
               for o in options):
        options.append({"id": "not_sure", "label": NOT_SURE, "hint": NOT_SURE_HINT})
    return options


def goal_phrase(answers: dict[str, Any]) -> str:
    """The owner's goal in their terms, for the brief, pricing and the first paid session."""
    goal, text = answers.get("primary_goal"), answers.get("goal_text") or ""
    if (not goal or goal == UNSURE) and text:
        return text if len(text) <= 80 else text[:77].rstrip() + "..."
    if answers.get("business_type") == "prelaunch" and goal in PRELAUNCH_PHRASES:
        return PRELAUNCH_PHRASES[goal]
    if goal in GOAL_PHRASES:
        return GOAL_PHRASES[goal]
    return "Find a clearer starting point"


WORK_ON = {"money_left": "keeping more of what you earn", "worth_it": "which work is worth it",
           "sales_change": "why your sales changed", "profit": "your profit", "sales": "your sales",
           "priorities": "your next priority", "decision": "your business decision"}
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
            out.errors["business_type"] = "Pick the closest fit, or Something else."
            return out
        description = _clip(get("business_description"), DESCRIPTION_CHARS)
        if value == "other" and not description:
            out.errors["business_description"] = "Tell us in a few words what the business does."
            return out
        out.changes = {"business_type": value, "business_description": description}
    elif step == 2:
        url, none = _clip(get("website_url"), WEBSITE_CHARS), bool(get("website_none"))
        if url and none:
            out.errors["website_url"] = "Either the address or No website yet, not both."
            return out
        if not url and not none:
            out.errors["website_url"] = "Type your website address, or tick No website yet."
            return out
        normal = w.normalise(url) if url else None
        if url and normal is None:
            out.errors["website_url"] = "That does not look like a website address. Try something like example.com."
            return out
        current = answers.get("website") or {}
        if normal and current.get("url") == normal and current.get("status") in ("read", "failed"):
            out.changes = {"website": current}          # the same site again: nothing to read
        else:
            out.changes = {"website": w.pending(normal) if normal else w.NONE}
    elif step == 3:
        value = get("primary_goal")
        text = _clip(get("goal_text"), GOAL_TEXT_CHARS)
        if value not in {o.id for o in goal_options(answers)}:
            if len(text) >= 3:          # a goal in their own words, without a choice
                value = UNSURE
            else:
                out.errors["primary_goal"] = "Pick one. Not sure is fine too."
                return out
        out.changes = {"primary_goal": value, "goal_text": text}
    elif step == 4:
        follow = default_follow_up(answers)
        value = get("follow_up_answer")
        if value not in {o["id"] for o in follow_up_options(follow)}:
            out.errors["follow_up_answer"] = "Pick one. Not sure is fine too."
            return out
        out.changes = {"follow_up": follow, "follow_up_answer": value, "follow_up_text": "",
                       "obstacle": _clip(get("obstacle"), OBSTACLE_CHARS)}
    elif step == 5:
        picked = [v for v in form.getlist("available_records") if v in {o.id for o in RECORDS}]
        if not picked:
            out.errors["available_records"] = "Pick at least one, or Nothing yet."
            return out
        if "nothing_yet" in picked and len(picked) > 1:
            out.errors["available_records"] = "Nothing yet cannot be picked with the others."
            return out
        out.changes = {"available_records": picked}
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
    follow_stale = bool(changed & {"business_type", "primary_goal", "goal_text"})
    if follow_stale:            # step 4's options depend on these: ask it again (the owner's own words are kept)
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
    if site_text := w.recap_text(answers.get("website")):
        rows.append((2, "Website", site_text))
    if answers.get("primary_goal"):
        rows.append((3, "Goal", "Your own goal" if answers["primary_goal"] == UNSURE and answers.get("goal_text")
                     else goal_phrase(answers)))
    if answers.get("follow_up_answer") or answers.get("follow_up_text"):
        rows.append((4, "More detail", follow_up_answer_text(answers)))
    if answers.get("obstacle"):
        rows.append((4, "In your words", answers["obstacle"]))
    if answers.get("available_records"):
        rows.append((5, "You have", ", ".join(label_of(RECORDS, r) for r in answers["available_records"])))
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
        "website": w.for_model(answers.get("website")),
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
    present = {k for k in ANSWER_IDS if answers.get(k) and k != "website"}
    if answers.get("follow_up_text"):
        present.add("follow_up_answer")
    if w.was_read(answers.get("website")):
        present.add("website")
    return present
