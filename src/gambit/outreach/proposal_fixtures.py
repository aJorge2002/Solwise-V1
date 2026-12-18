"""Two replayed proposal requests for the private Leads preview (2026-12-17): SOS (qualifies) and Kepler (needs review).

Moved unchanged from ``tests/proposal_request_fixtures.py`` (read 2026-12-15 from each buyer's own page) so the app can
show them; the test fixtures import them from here. Excerpts are short, exact quotes from the linked source. They are
replayed at ``REPLAY_DATE`` only and never checked live, so neither is ever shown as currently open.
"""

from __future__ import annotations

from datetime import date

from gambit.outreach.proposal_requests import Deadline, Evidence, ProposalRequest

__all__ = ["KEPLER", "PREVIEW", "PREVIEW_OFFERS", "REPLAY_DATE", "SOS"]

REPLAY_DATE = date(2026, 12, 15)

SOS_URL = "https://plusthree.io/jobs/consultancy-external-evaluation-of-the-governance-reform"
KEPLER_URL = "https://himalayas.app/companies/kepler-org/jobs/request-for-proposals-course-design-consultant"
KEPLER_COPY_URL = "https://builtin.com/job/request-proposals-course-design-consultant/12447039"


def _ev(state: str, excerpt: str, url: str, note: str = "") -> Evidence:
    return Evidence(state, excerpt, url, note)


SOS = ProposalRequest(
    key="sos", buyer="SOS Children's Villages International",
    deliverable="Independent evaluation of the federation's governance reform",
    source_url=SOS_URL, proposal_emails=("Rosana.Martinelli@sos-kd.org",), contact_evidence_url=SOS_URL,
    deadline=Deadline(date(2026, 12, 22)),
    remote=_ev("confirmed", "Location & Work Setup: 100% Remote", SOS_URL),
    project_based=_ev("confirmed", "Consultancy Contract (January 2027 – August 2027)", SOS_URL),
    direct_proposals=_ev("confirmed", "Email your complete proposal package directly to Rosana.Martinelli@sos-kd.org.",
                         SOS_URL),
    solo_eligibility=_ev("confirmed", "Eligible Bidders: Independent Individual Evaluators or Evaluation Teams",
                         SOS_URL),
    quote_instructions="Financial offer stating your daily rate and total fees",
    submission_steps=("Short technical proposal: approach, methodology and workplan", "Updated CV with references",
                      "Signed declaration of independence", "Financial offer: daily rate and total fees"),
    solo_requirements=("No advisory or service mandate with the Federation or its governing bodies since "
                       "31 December 2023", "Disclose any actual, potential or perceived conflict of interest"),
)

KEPLER = ProposalRequest(
    key="kepler", buyer="Kepler College",
    deliverable="Design two online undergraduate courses with assessments",
    source_url=KEPLER_URL, proposal_emails=("intelumuganda@kepler.org",), contact_evidence_url=KEPLER_URL,
    deadline=Deadline(date(2026, 12, 30), (), "Kigali time", 2,
                      "Dec 30, 2026, close of business Kigali time"),
    remote=_ev("confirmed", "Remote | Consultancy (fixed deliverables) | Individuals or firms", KEPLER_COPY_URL),
    project_based=_ev("confirmed", "Consultancy (fixed deliverables)", KEPLER_COPY_URL),
    direct_proposals=_ev("confirmed", "Apply through this page (upload your proposal in the cover letter space) or "
                                      "email", KEPLER_COPY_URL),
    solo_eligibility=_ev("confirmed", "Individuals or firms; Africa-based applicants strongly preferred",
                         KEPLER_COPY_URL),
    quote_instructions="Financial proposal in USD, by deliverable and course",
    subject_line="RFP: African Philosophy and Politics & Economics Courses",
    submission_steps=("Cover letter (individual or firm; one course or both)", "Technical proposal of at most 5 pages",
                      "CVs", "One or two samples of online course design", "Financial proposal in USD",
                      "Two or three references"),
    solo_requirements=("Africa-based applicants strongly preferred (10% of the score)",
                       "Master's or PhD in a related field"),
    notes=("The request link returned 403; evidence is from the Built In copy of the same listing.",),
)

PREVIEW: tuple[ProposalRequest, ...] = (SOS, KEPLER)
# What the solo operator offers and the buyer's own words the draft opens with (exact quotes from the request).
PREVIEW_OFFERS = {
    "sos": ("independent governance evaluation",
            "the International Board is commissioning this independent review to evaluate governance effectiveness, "
            "safeguarding oversight, and federation-wide representation"),
    "kepler": ("online course design",
               "Kepler College, a competency-based university rooted in African knowledge, invites proposals to design "
               "two online undergraduate courses"),
}
