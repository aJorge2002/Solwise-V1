"""Briefs without AI: a basic brief from templates (when the AI is off, over budget, slow or its answer fails the checks)
and the three fictional example briefs. Templates use only the owner's validated answers and never a number about the
business. Pure functions."""

from __future__ import annotations

from typing import Any

from gambit.brief import questions as q

BASIC_NOTICE = "Here is a starting point based on your selections. AI personalization is temporarily unavailable."

# (headline, hypothesis title, hypothesis, action title, action by records, two questions, gap)
TEMPLATES: dict[str, dict[str, Any]] = {
    "profit": {
        "headline": "Start by seeing where the money goes.",
        "hyp_title": "Some work may leave less than it seems",
        "hyp": "Some products, jobs or costs may take more than their price reflects. That is a possibility to check, not a conclusion about your profit.",
        "action_title": "Line up three recent sales or jobs",
        "action": {
            "records": "Pick three recent sales or jobs from your records. For each, write the price, the direct costs you can find and the time it took. Mark anything missing instead of guessing.",
            "none": "Pick three recent sales or jobs you remember well. Write what you charged and what you know they cost you in money and time. Mark what you do not know.",
        },
        "questions": ("Which products or jobs need a closer cost review?", "What information would let you compare them fairly?"),
        "gap": "Costs and time recorded for each product or job.",
    },
    "sales": {
        "headline": "Find where the sales pattern changes.",
        "hyp_title": "Changes may sit in a few items or periods",
        "hyp": "Changes in sales may be concentrated in certain products, customers or periods. Records can show where; they do not by themselves explain why.",
        "action_title": "Compare two equal periods",
        "action": {
            "records": "Choose two recent periods of the same length. Note the number of orders and the most frequently sold items in each, and mark any promotions or unusual hours.",
            "none": "Write down the last two weeks you remember as strong and slow. Note what you sold most in each and anything unusual that happened.",
        },
        "questions": ("Is the change widespread or concentrated in a few items?", "What other information could explain the difference?"),
        "gap": "Sales recorded by date and item.",
    },
    "priorities": {
        "headline": "Choose one thing to move this week.",
        "hyp_title": "One clear next step may beat a long list",
        "hyp": "When everything feels urgent, picking one outcome for the week can make the rest easier to sequence. This is a way to test, not a rule.",
        "action_title": "Pick one outcome and its first step",
        "action": {
            "records": "List the three things competing for your time. Choose the one that would make the others easier, and write its first step small enough to finish today.",
            "none": "List the three things competing for your time. Choose the one that would make the others easier, and write its first step small enough to finish today.",
        },
        "questions": ("Which priority would make the others easier?", "What would tell you this week went well?"),
        "gap": "A short list of what is competing for your time.",
    },
    "decision": {
        "headline": "Lay the decision out before you make it.",
        "hyp_title": "The missing piece may be one assumption",
        "hyp": "Hard decisions often turn on one or two assumptions you can check. Naming them may matter more than gathering everything.",
        "action_title": "Write the options and what each needs to be true",
        "action": {
            "records": "Write each option on one line. Under each, note what would have to be true for it to work and which record could show whether it is.",
            "none": "Write each option on one line. Under each, note what would have to be true for it to work and one thing you could check.",
        },
        "questions": ("Which assumption matters most to this decision?", "What is the smallest way to test it?"),
        "gap": "The options you are choosing between, side by side.",
    },
    "unsure": {
        "headline": "Start with one clear question.",
        "hyp_title": "A narrower question may unlock the rest",
        "hyp": "Feeling stuck often comes from trying to look at everything at once. One specific question can make the next step obvious.",
        "action_title": "Write the question you most want answered",
        "action": {
            "records": "Write the one question about the business you most want answered. Then note which of your records might help answer it.",
            "none": "Write the one question about the business you most want answered, and what you would do differently if you knew.",
        },
        "questions": ("What question matters most right now?", "What would you do differently with the answer?"),
        "gap": "One specific question to start from.",
    },
    "prelaunch:profit": {
        "headline": "Work out what one sale costs you.",
        "hyp_title": "Your price may rest on a few cost guesses",
        "hyp": "Before launch, a starting price depends on assumptions about cost and time per sale. Writing them down shows which ones to test first.",
        "action_title": "List the costs behind one sale",
        "action": {
            "records": "Take one product or service you plan to sell. List every cost and the time one sale would take, and mark each as known or guessed.",
            "none": "Take one product or service you plan to sell. List every cost and the time one sale would take, and mark each as known or guessed.",
        },
        "questions": ("Which cost assumptions are you least sure of?", "How could you check one before launch?"),
        "gap": "Known costs for one sale.",
    },
    "prelaunch:sales": {
        "headline": "Make your first customer specific.",
        "hyp_title": "A specific first customer may be easier to reach",
        "hyp": "A clear picture of one first customer can make the offer and where to find them easier to test. It is an assumption to check, not a forecast.",
        "action_title": "Describe one first customer",
        "action": {
            "records": "Write one sentence naming a specific first customer and the problem you solve for them. Add one question you could ask such a person about how they handle it today.",
            "none": "Write one sentence naming a specific first customer and the problem you solve for them. Add one question you could ask such a person about how they handle it today.",
        },
        "questions": ("Who exactly is your first customer?", "Where could you reach five of them?"),
        "gap": "Conversations with people like your first customer.",
    },
}


def basic_brief(answers: dict[str, Any]) -> dict[str, Any]:
    t = TEMPLATES.get(q.branch(answers), TEMPLATES["unsure"])
    records = answers.get("available_records") or []
    has_records = any(r in records for r in ("sales_records", "costs", "business_report"))
    facts: list[dict[str, Any]] = []
    business = q.label_of(q.BUSINESS_TYPES, answers.get("business_type"))
    if answers.get("business_description"):
        business = answers["business_description"]
    facts.append({"text": f"Business: {business}.", "answer_ids": ["business_type"]})
    facts.append({"text": f"Goal: {q.goal_phrase(answers)}.", "answer_ids": ["primary_goal"]})
    site = answers.get("website") or {}
    if site.get("status") == "read" and site.get("quote"):
        facts.append({"text": f"Your website says: “{site['quote']}”", "answer_ids": ["website"]})
    picked = q.follow_up_answer_text(answers) if answers.get("follow_up_answer") not in (None, "", "not_sure") else ""
    if picked:
        facts.append({"text": f"What you picked: {picked}.", "answer_ids": ["follow_up_answer"]})
    if answers.get("obstacle"):
        facts.append({"text": f"In your words: {answers['obstacle']}", "answer_ids": ["obstacle"]})
    summary = f"You told us about your business ({business}) and that you want to: {q.goal_phrase(answers).lower()}."
    return {
        "source": "basic",
        "headline": t["headline"],
        "business_summary": summary,
        "reported_facts": facts[:3],
        "working_hypothesis": {"title": t["hyp_title"], "explanation": t["hyp"], "answer_ids": ["primary_goal"]},
        "first_action": {"title": t["action_title"], "instruction": t["action"]["records" if has_records else "none"],
                         "minutes": q.minutes(answers), "answer_ids": ["available_records"]},
        "questions_to_investigate": list(t["questions"]),
        "information_gaps": [t["gap"]],
    }


EXAMPLES: dict[str, dict[str, Any]] = {
    "service": {
        "label": "Service business, profit", "source": "example",
        "headline": "Start with the jobs that leave you less.",
        "business_summary": "You run a service business. Work is steady, but you are unsure which jobs leave enough after the work involved.",
        "reported_facts": [{"text": "Services business with steady work.", "answer_ids": ["business_type"]},
                           {"text": "We are busy but I cannot tell which jobs are worth it.", "answer_ids": ["obstacle"]}],
        "working_hypothesis": {"title": "Some jobs may cost more than their price shows",
                               "explanation": "Some jobs may take more time or direct costs than their price reflects. That is a possibility to check, not a conclusion about your profit."},
        "first_action": {"title": "Compare three recent jobs", "minutes": 10,
                         "instruction": "Choose three recent jobs. Write down each price, its known direct costs and the hours spent. Mark missing information rather than guessing. Start with the job whose effort was hardest to predict."},
        "questions_to_investigate": ["Which types of jobs need a closer cost review?", "What information would help you compare them fairly?"],
        "information_gaps": ["Reliable job-level costs and hours."],
    },
    "retail": {
        "label": "Retail shop, sales", "source": "example",
        "headline": "Find where the sales pattern changes.",
        "business_summary": "You run a retail business and want to understand uneven sales. You have sales records, but have not found where the variation starts.",
        "reported_facts": [{"text": "Retail business.", "answer_ids": ["business_type"]},
                           {"text": "Some weeks are strong and others are slow.", "answer_ids": ["obstacle"]}],
        "working_hypothesis": {"title": "The change may sit in certain items or periods",
                               "explanation": "The changes may be concentrated in certain products or periods. Sales records can help you locate the pattern; they do not by themselves explain its cause."},
        "first_action": {"title": "Compare two equal periods", "minutes": 20,
                         "instruction": "Choose two recent periods of equal length. Note total orders and the most frequently sold items in each. Mark any unusual opening hours or promotions."},
        "questions_to_investigate": ["Is the change widespread or concentrated in a few items?", "What other information could explain the difference?"],
        "information_gaps": ["Which items and days the slow weeks came from."],
    },
    "prelaunch": {
        "label": "Getting ready to launch", "source": "example",
        "headline": "Make the next decision small enough to test.",
        "business_summary": "You are preparing to launch and have several competing ideas. You want a clear starting point without building an entire business plan first.",
        "reported_facts": [{"text": "Getting ready to launch.", "answer_ids": ["business_type"]},
                           {"text": "Too many ideas competing for attention.", "answer_ids": ["obstacle"]}],
        "working_hypothesis": {"title": "One testable assumption may beat a long list",
                               "explanation": "A single testable customer assumption may be more useful right now than a long task list. It would help you choose what deserves your next block of time."},
        "first_action": {"title": "Name one customer and one question", "minutes": 10,
                         "instruction": "Write one sentence naming a specific customer and the problem you want to solve. Add one question you could ask that person to learn whether the problem matters. Keep it about their current behavior, not whether they like your idea."},
        "questions_to_investigate": ["What evidence would help you choose your first priority?", "What can you test with the time and resources available?"],
        "information_gaps": ["Conversations with likely first customers."],
    },
}
