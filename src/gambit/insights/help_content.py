"""The help guide behind the Help page and Sol, the helper character: fixed friendly text (no AI), searched in code.

Every entry is a question and a short plain answer. The word guide reuses the glossary text, so a word is explained the same way
on the report, the dashboard and here. ``find`` scores entries by the words in the question; when nothing matches well it
returns nothing, so Sol says "not sure" instead of guessing."""

from __future__ import annotations

import re
from typing import Any

from gambit.insights.glossary import GLOSSARY

GROUPS: tuple[dict[str, Any], ...] = (
    {"title": "Money coming in", "blurb": "What you earn, and what gets taken off it.",
     "words": ("Total revenue (gross)", "Revenue adjustments", "Net revenue", "Net revenue change", "Net revenue change (%)",
               "Net sales", "Discounts", "Other income")},
    {"title": "Money going out", "blurb": "Where it goes.",
     "words": ("Cost of goods sold", "Operating expenses", "Other expenses", "Total expenses (before tax)", "Tax expense",
               "Marketing spend", "Expense category total", "Expense category contribution", "Expense category change")},
    {"title": "What you keep", "blurb": "The profit ladder, from the top to the bottom line.",
     "words": ("Gross profit", "Gross margin", "Operating profit", "Operating margin", "Net profit", "Net margin")},
    {"title": "Customers and prices", "blurb": "Who comes back, and what things sell for.",
     "words": ("Repeat customers", "Average price")},
    {"title": "How Solwise checks your numbers", "blurb": "The careful bits.",
     "words": ("Period comparability", "Reconciliation check")},
)
GROUPS = tuple({**g, "words": tuple({"term": t, "text": GLOSSARY[t], "id": "word-" + re.sub(r"[^a-z0-9]+", "-", t.lower().replace("(%)", " pct")).strip("-")} for t in g["words"])} for g in GROUPS)

FAQ: tuple[dict[str, str], ...] = (
    {"id": "faq-start", "group": "Getting started", "q": "What is Solwise?",
     "a": "Solwise reads your business files, like a profit and loss or a sales export, and shows what they say with the working shown. It never guesses: if your file does not say something, Solwise says so.",
     "kw": "solwise what does do about"},
    {"id": "faq-upload", "group": "Getting started", "q": "How do I upload a file?",
     "a": "Go to Home, pick your file in the Upload a file box and press Upload and check. You can pick up to 5 files at once. Solwise shows you how it read each one before it saves anything.",
     "kw": "upload add file start begin"},
    {"id": "faq-formats", "group": "Getting started", "q": "What files can I upload?",
     "a": "CSV, TSV and Excel (.xlsx) files, plus text PDFs for a profit and loss or balance sheet. Solwise reads six kinds of document: profit and loss, sales export, balance sheet, cash flow, sales pipeline, and sales targets. The What can I upload page has the details.",
     "kw": "csv excel xlsx pdf formats types kinds documents accepted"},
    {"id": "faq-refused", "group": "Getting started", "q": "My file was refused. What now?",
     "a": "Do not worry, nothing was saved. The page tells you what your file looks like and what to export instead. Usually exporting again as CSV UTF-8 or Excel fixes it. You can also press Ask for help on the check page.",
     "kw": "refused rejected error cannot read problem failed wrong"},
    {"id": "faq-questions", "group": "Your files", "q": "Why does Solwise ask me questions about my file?",
     "a": "Because it would rather ask than guess. If your file does not say whether amounts are in thousands, or what a line is, Solwise asks you once and then remembers your answer for that file.",
     "kw": "questions asks clarify answers why units"},
    {"id": "faq-units", "group": "Your files", "q": "What do thousands and millions mean when Solwise asks about units?",
     "a": "It means how the amounts are written. If your file says 95 and means 95,000, choose thousands. If it says 95,000 and means 95,000, choose exact amounts. If you are not sure, look at one number you know, like your rent.",
     "kw": "units thousands millions exact scale amounts"},
    {"id": "faq-expire", "group": "Your files", "q": "Why did my file disappear after 15 minutes?",
     "a": "That is on purpose. Solwise only holds your file for 15 minutes while you check it, then deletes it. Only your saved results stay. If it expires, just upload it again.",
     "kw": "expire expired disappear gone deleted 15 minutes held time out lost"},
    {"id": "faq-sales-vs-pl", "group": "Your files", "q": "Is a sales file the same as a profit and loss?",
     "a": "No. A profit and loss shows totals for a period: what you earned and what you spent. A sales export lists each sale, with dates and customers. You can upload both: the profit and loss tells Solwise about money, and the sales file tells it about customers.",
     "kw": "sales profit loss difference same pl"},
    {"id": "faq-two-checks", "group": "Checks and AI", "q": "What are the two checks?",
     "a": "First Python reads your file and re-adds the numbers a second way. Then, when Solwise saves the file for you, an AI looks at what Python read next to some of the matching rows (you can also run it from the check page). It is a second look, not an audit. The AI can only raise a concern. It can never change a figure.",
     "kw": "two checks python ai second check layers"},
    {"id": "faq-concern", "group": "Checks and AI", "q": "What if a check finds a concern?",
     "a": "You decide. If you agree Python read it right, choose Python is right, keep it. If something looks wrong, fix the column or your answer and run the check again. Nothing is saved until you choose.",
     "kw": "concern flagged problem disagree check blocked cannot save"},
    {"id": "faq-ai-sees", "group": "Checks and AI", "q": "What does the AI see?",
     "a": "Only a small summary: the figures Python read and the matching rows, with emails, phone numbers, addresses and card numbers hidden. Customer names are replaced by a label like [name]. It never gets your whole file. It runs when Solwise saves a file for you, within your AI allowance. When you ask about a report, the AI gets your question as you typed it and the calculated figures it needs, including your expense category names.",
     "kw": "ai see sees sent groq privacy data file masked"},
    {"id": "faq-credits", "group": "Checks and AI", "q": "What is an AI credit?",
     "a": "Each AI question or check uses one credit from a small allowance, so costs stay small. The button says what it will use before you press it. Python checks are free.",
     "kw": "credit credits allowance cost price limit"},
    {"id": "faq-private", "group": "Privacy", "q": "Is my data safe and private?",
     "a": "Your files are only held for 15 minutes and then deleted. Your saved results belong to your account, and nobody else can open them. You can delete a report any time. The Privacy page lists exactly what is kept.",
     "kw": "safe private privacy secure data kept stored delete"},
    {"id": "faq-delete", "group": "Privacy", "q": "How do I delete a report?",
     "a": "Open the report from My files and reports and press Delete this report at the bottom. It is gone for good.",
     "kw": "delete remove report erase"},
    {"id": "faq-areas", "group": "Your reports", "q": "What are the six areas?",
     "a": "Six questions your files can help answer: Customer retention, Revenue, Marketing, Operational efficiency, Demand forecasting and Pricing. On your Dashboard each one has its own tab that says what it found, or which file would unlock it.",
     "kw": "six areas retention revenue marketing efficiency demand pricing"},
    {"id": "faq-ready", "group": "Your reports", "q": "What do Ready, Partly and Needs a file mean?",
     "a": "Ready means your files cover that area. Partly means there is something to see, but another file would add more. Needs a file means Solwise has nothing to say yet, and the card tells you which file to upload.",
     "kw": "ready partly needs file status card area meaning"},
)

_STOP = frozenset("a an and are as at be by can do does for from how i if in is it me my of on or so that the this to we what when where which who why will with you your mean means meaning explain tell about".split())


def _tokens(text: str) -> list[str]:
    return [(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP]


def entries() -> list[dict[str, str]]:
    """Every guide entry: the FAQ, then one entry per glossary word, each with ``id``, ``q`` (the question) and ``a`` (the answer)."""
    words = [{"id": w["id"], "group": g["title"], "q": f"What is {w['term'][0].lower() + w['term'][1:]}?", "a": w["text"], "term": w["term"], "kw": ""}
             for g in GROUPS for w in g["words"]]
    return [dict(f) for f in FAQ] + words


def find(question: str, limit: int = 3) -> list[dict[str, str]]:
    """The best guide entries for a question, best first, or [] when nothing fits well. A glossary word named in the question wins."""
    text = re.sub(r"\s+", " ", question or "").strip().lower()
    if not text:
        return []
    wanted = set(_tokens(text))
    exact = re.sub(r"[^a-z0-9%]+", " ", text).strip()
    scored: list[tuple[int, int, dict[str, str]]] = []
    for position, entry in enumerate(entries()):
        score = 0
        if re.sub(r"[^a-z0-9%]+", " ", entry["q"].lower()).strip() == exact:  # the guide's own question always finds itself
            score += 100
        term = entry.get("term")
        if term:
            phrase = re.sub(r"\s*\(%\)", "", term.lower()).strip()
            if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
                score += 20 + len(phrase) // 5
                if "(%)" in term and not re.search(r"%|percent", text):
                    score -= 2
        have = set(_tokens(entry["q"] + " " + entry.get("kw", "")))
        overlap = wanted & have
        score += len(overlap) * (2 if not term else 1)
        if not term and len(overlap) >= 2:
            score += 2
        if score >= 4:
            scored.append((score, -position, entry))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [e for _, _, e in scored[:limit]]
