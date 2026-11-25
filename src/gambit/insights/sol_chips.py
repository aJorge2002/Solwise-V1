"""The suggestion chips Sol shows (spec section 3.5). Pre-written. A "guide" chip is answered instantly and free from the fixed
Help guide; an "ai" chip is sent to Sol like a typed question. Signed-out visitors only ever get guide chips."""

from __future__ import annotations

SIGNED_OUT = ("What is Solwise?", "How do I upload a file?", "What are the two checks?", "Is my data safe and private?")
NO_FILES = (("How do I upload a file?", "guide"), ("What files can I upload?", "guide"),
            ("What will Solwise tell me?", "ai"), ("Is my data safe and private?", "guide"))
DEFAULT = (("What should I fix first?", "ai"), ("What does my data mean?", "ai"), ("What should I upload next?", "ai"),
           ("What is net revenue?", "guide"))
BY_TAB = {
    "overview": (("What should I fix first?", "ai"), ("What does my data mean?", "ai"), ("What do Ready, Partly and Needs a file mean?", "guide"),
                 ("What should I upload next?", "ai")),
    "revenue": (("Why did my revenue change?", "ai"), ("What is net revenue?", "guide"), ("What should I do about it?", "ai")),
    "marketing": (("Is my marketing paying off?", "ai"), ("What is marketing spend?", "guide"), ("What should I upload next?", "ai")),
    "customers": (("Are my customers coming back?", "ai"), ("What are repeat customers?", "guide"), ("Who should I contact first?", "ai")),
    "efficiency": (("Where is my money going?", "ai"), ("What is operating profit?", "guide"), ("What is gross margin?", "guide")),
    "busy": (("When am I busiest?", "ai"), ("What should I plan for next month?", "ai")),
    "pricing": (("Did my price changes work?", "ai"), ("What is average price?", "guide"), ("Should I change my prices?", "ai")),
}
GUIDE_TEXTS = tuple(dict.fromkeys(
    [*SIGNED_OUT, *(t for t, k in NO_FILES if k == "guide"), *(t for t, k in DEFAULT if k == "guide"),
     *(t for chips in BY_TAB.values() for t, k in chips if k == "guide")]))


def chips_for(page: str, *, signed_in: bool, has_report: bool, has_sales: bool, tab: str | None = None) -> list[dict[str, str]]:
    if not signed_in:
        return [{"text": t, "kind": "guide"} for t in SIGNED_OUT]
    if not has_report and not has_sales:
        chosen = NO_FILES
    elif page == "dashboard" and tab in BY_TAB:
        chosen = BY_TAB[tab]
    else:
        chosen = DEFAULT
    return [{"text": t, "kind": k} for t, k in chosen][:4]
