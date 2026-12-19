"""Fictional verified proposal requests for the Phase 3 discovery view tests (2026-12-18).

Every buyer, link and address here is made up (``.example`` domains). Real pilot records stay in scratch storage and are
never added to the repository.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

OPEN = {
    "key": "harbor-strategy-2099",
    "fields": {
        "buyer": "Harbor Test Alliance",
        "source_url": "https://harbor-test.example/rfp/strategic-plan.pdf",
        "scope": "Facilitate a five-year strategic plan with staff and board",
        "budget": "Not to exceed USD 40,000",
        "deadline_date": "2099-01-18", "deadline_time": "17:00", "deadline_tz": "-8",
        "deadline_text": "Proposals Due: January 18, 2099, 5:00 PM PST",
        "email": "rfp@harbor-test.example",
        "instruction": "Proposals must be submitted electronically in PDF format to rfp@harbor-test.example.",
        "quote": "Harbor seeks a consultant to help develop a practical, organization-wide 2100-2104 strategic plan.",
        "paid": "",
    },
    "evidence": {
        "remote": "Remote, work can be performed from anywhere in the United States.",
        "solo": "Harbor seeks a consultant (firm, partnership or individual).",
        "project": "The engagement runs six months, from March to September 2099.",
        "free": "Proposals must be submitted electronically in PDF format to rfp@harbor-test.example.",
        "geography": "Anywhere in the United States.",
    },
    "subject": {
        "text": "Harbor Test Strategic Consultant",
        "instruction": "Please include the following in the email subject line: Harbor Test Strategic Consultant",
        "source": "https://harbor-test.example/rfp/strategic-plan.pdf",
    },
    "contract_terms": [
        {"text": "Contractor warrants that it is in good standing and holds all authorizations and licenses necessary "
                 "to operate in the State of Testland and perform the Services.",
         "source": "https://harbor-test.example/rfp/strategic-plan.pdf"},
        {"text": "Commercial general liability insurance written on an occurrence basis with limits of not less than "
                 "one million dollars ($1,000,000) per occurrence.",
         "source": "https://harbor-test.example/rfp/strategic-plan.pdf"},
        {"text": "An umbrella liability policy providing additional coverage of not less than three million dollars "
                 "($3,000,000).",
         "source": "https://harbor-test.example/rfp/strategic-plan.pdf"},
    ],
    "verified_on": "2098-12-18",
}

CLOSED = {
    "key": "lantern-evaluation-2001",
    "fields": {
        "buyer": "Lantern Test Trust",
        "source_url": "https://lantern-test.example/evaluation",
        "scope": "Evaluate a mentoring programme",
        "budget": "",
        "deadline_date": "2001-02-01", "deadline_time": "12:00", "deadline_tz": "0",
        "deadline_text": "1 February 2001, 12:00 UTC",
        "email": "evaluation@lantern-test.example",
        "instruction": "Email your proposal to evaluation@lantern-test.example.",
        "quote": "", "paid": "",
    },
    "evidence": {"remote": "Fully remote.", "solo": "Individual evaluators are welcome.",
                 "project": "A four-month evaluation.", "free": "No fee.", "geography": "Worldwide."},
    "verified_on": "2001-01-10",
}


# Reviewer context (2026-12-18): fictional records with the reviewer's own notes kept apart from the buyer's words.
CAVEATED = {   # individual eligibility is inferred, not stated; a regional and a language preference
    **copy.deepcopy(OPEN), "key": "beacon-hub-2099",
    "fields": {**OPEN["fields"], "buyer": "Beacon Test Network", "source_url": "https://beacon-test.example/rfp-hub.pdf",
               "email": "tenders@beacon-test.example",
               "instruction": "Please submit your proposal to tenders@beacon-test.example by 11:59PM, 18 January 2099.",
               "quote": "Beacon is seeking the services of a consultant to facilitate its regional learning hub."},
    "evidence": {"remote": "Location: Remote", "solo": "Technical expertise and qualifications of the proposed "
                 "consultant/team.", "project": "Coordinating and hosting eight virtual hub sessions",
                 "free": "Please submit your proposal to tenders@beacon-test.example."},
    "subject": {"text": "Beacon Hub Consultant", "source": "https://beacon-test.example/rfp-hub.pdf",
                "instruction": "Please include the following in your subject line: Beacon Hub Consultant"},
    "review_context": {
        "caveats": [{"applies_to": "solo", "status": "unresolved",
                     "note": "Individual eligibility is inferred from the consultant/team wording and the request for "
                             "a CV and day rate; the posting does not name individuals.",
                     "buyer_words": "Curriculum Vitae OR Profile", "source": "https://beacon-test.example/rfp-hub.pdf"}],
        "locations": [{"kind": "preference", "buyer_words": "Preference for consultants based in the Test Coast region",
                       "source": "https://beacon-test.example/rfp-hub.pdf", "applies_to": "solo"},
                      {"kind": "preference", "buyer_words": "preference for fluency in Testish",
                       "source": "https://beacon-test.example/rfp-hub.pdf", "applies_to": "solo",
                       "note": "A language preference, not a requirement."}],
        "notes": [{"text": "The web page and the PDF give the same deadline; only the PDF names the time zone."}],
    },
}
RESTRICTED = {   # a hard location restriction; individuals are named, so nothing is inferred
    **copy.deepcopy(OPEN), "key": "lighthouse-plan-2099",
    "fields": {**OPEN["fields"], "buyer": "Lighthouse Test Trust", "source_url": "https://lighthouse-test.example/rfp.pdf",
               "email": "rfp@lighthouse-test.example",
               "instruction": "Proposals must be submitted electronically in PDF format to rfp@lighthouse-test.example.",
               "quote": "Lighthouse seeks a consultant to help develop a practical strategic plan."},
    "subject": {"text": "Lighthouse Strategic Consultant", "source": "https://lighthouse-test.example/rfp.pdf",
                "instruction": "Please include the following in the email subject line: Lighthouse Strategic Consultant"},
    "review_context": {
        "locations": [{"kind": "restriction", "buyer_words": "Work can be performed from anywhere in Testland",
                       "source": "https://jobs-board.example/lighthouse-listing",
                       "note": "Stated on the buyer's own listing, not in the RFP."}],
    },
}
QA_REASON = "Bidder Q&A answers are due on the buyer's website; recheck them after they are published."
QA_SOURCE = "https://lighthouse-test.example/contact"


def with_recheck(base: dict, on: str, key: str = "") -> dict:
    """A copy of ``base`` with a bidder Q&A recheck on ``on`` (an ISO date)."""
    out = copy.deepcopy(base)
    out["key"] = key or out["key"]
    out.setdefault("review_context", {})["recheck"] = {"on": on, "reason": QA_REASON, "source": QA_SOURCE}
    return out


def record(base: dict, **fields: str) -> dict:
    """A copy of ``base`` with some form fields changed."""
    out = copy.deepcopy(base)
    out["fields"].update(fields)
    return out


def write(folder: Path, records: list) -> Path:
    """Write ``records`` as the discovery file in ``folder`` (the scratch data folder of a test)."""
    path = Path(folder) / "proposal_discovery.json"
    path.write_text(json.dumps(records), encoding="utf-8")
    return path


def without(base: dict, *names: str) -> dict:
    """A copy of ``base`` without some top-level parts (for example no required subject)."""
    return {k: copy.deepcopy(v) for k, v in base.items() if k not in names}
