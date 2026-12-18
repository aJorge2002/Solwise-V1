"""Ten published proposal requests, as replay fixtures (read 2026-12-15 from each buyer's own page or PDF).

Excerpts are short, exact quotes from the linked source. The budget, deadline and email columns follow the owner's request
table; remote, project, direct-proposal and solo-operator evidence comes from the source text. Where a source could not be
read (Kepler's link returned 403), the evidence URL names the copy that was read. Replay these with REPLAY_DATE only: none
of them is checked live, so none is ever "currently open".
"""

from __future__ import annotations

from datetime import date, time

from gambit.outreach.proposal_fixtures import KEPLER, KEPLER_COPY_URL, KEPLER_URL, SOS, SOS_URL  # noqa: F401
from gambit.outreach.proposal_requests import Deadline, Evidence, ProposalRequest

REPLAY_DATE = date(2026, 12, 15)   # the same date as gambit.outreach.proposal_fixtures.REPLAY_DATE

ADF_URL = ("https://africandisabilityforum.org/wp-content/uploads/2026/12/"
           "Consultancy-ToR-Resource-Mobilizatio-strategy_AA081226OA.pdf")
FEMNET_56_URL = ("https://www.femnet.org/careers/consultant-to-develop-a-paper-think-piece-on-feminist-foreign-policy-and-"
                 "climate-finance-from-a-pan-african-feminist-perspective/")
FEMNET_57_URL = "https://www.femnet.org/careers/consultancy-to-support-the-development-of-the-femnet-2026-annual-report/"
HELPAGE_URL = ("https://www.helpage.org/vacancy/consultancy-developing-a-guide-for-informed-decisions-and-guided-setting-"
               "up-of-social-enterprise-for-csos/")
Y2Y_URL = "https://www.montana.cpa/classifieds/011692:y2-y-annual-financial-audit-rfp-2026"
AFRICANENDA_URL = "https://africanenda.org/wp-content/uploads/SIIPS-IN-AFRICA-2027-RFP-WORKSTREAM-3-Econometric-Analysis.pdf"
RISE_URL = "https://www.risepartnership.com/wp-content/uploads/2026/12/RISE-Partnership-RFP-Organizational-Strategies-Consultant.pdf"
CSA_URL = "https://cdn.sanity.io/files/71jmx9y3/production/76f1fe288a7051b91d8a1c828e78564ba5e11556.pdf"


def _ev(state: str, excerpt: str, url: str, note: str = "") -> Evidence:
    return Evidence(state, excerpt, url, note)


REQUESTS: tuple[ProposalRequest, ...] = (
    ProposalRequest(
        key="adf", buyer="African Disability Forum",
        deliverable="Fundraising and financial sustainability strategy",
        source_url=ADF_URL, proposal_emails=("jobs@adf-secretariat.org",), contact_evidence_url=ADF_URL,
        deadline=Deadline(date(2026, 12, 16), (time(17, 0),), "EAT", 3, "Dec 16, 2026, 5 p.m. EAT"),
        remote=_ev("confirmed", "The consultancy is expected to be conducted remotely/virtually.", ADF_URL),
        project_based=_ev("confirmed", "takes not more than three weeks", ADF_URL),
        direct_proposals=_ev("confirmed", "submit their technical and financial proposals electronically to ADF at "
                                          "jobs@adf-secretariat.org", ADF_URL),
        solo_eligibility=_ev("conflicting", "open to qualified consulting firms, individual consultant or a group of "
                                            "consultants", ADF_URL,
                             "it is open to an individual consultant, but also says to be a legally registered "
                             "consulting firm or organization"),
        quote_instructions="Itemized budget in USD with the total professional fee, taxes and assumptions",
        subject_line="Consultancy for developing Resource Mobilization Strategy",
        submission_steps=("Separate technical and financial proposals", "Firm profile with legal registration details",
                          "Two relevant assignments and two references"),
        solo_requirements=("Be a legally registered consulting firm or organization",
                           "At least five years of resource mobilization strategy work"),
    ),
    ProposalRequest(
        key="femnet_56", buyer="FEMNET",
        deliverable="Research paper on feminist foreign policy and climate finance, with case studies and a policy brief",
        source_url=FEMNET_56_URL, proposal_emails=("recruitment@femnet.or.ke",), contact_evidence_url=FEMNET_56_URL,
        deadline=Deadline(date(2026, 12, 17)), reference="FNT/EOI/56/2026",
        remote=_ev("not_stated", "", FEMNET_56_URL),
        project_based=_ev("confirmed", "This is a 5-day assignment.", FEMNET_56_URL),
        direct_proposals=_ev("confirmed", "Applications are by e-mails only, sent to: recruitment@femnet.or.ke.",
                             FEMNET_56_URL),
        solo_eligibility=_ev("confirmed", "one consultant (individual or team)", FEMNET_56_URL),
        quote_instructions="Cover letter including your daily cost",
        subject_line=("FNT/EOI/56/2026: Consultant to develop a paper/think piece on Feminist Foreign Policy and Climate "
                      "Finance from a Pan-African Feminist Perspective"),
        submission_steps=("Cover letter with daily cost", "CV and two references",
                          "One PDF sample of a similar paper and policy brief (required)"),
        solo_requirements=("Withholding tax deducted under Kenyan law",),
    ),
    ProposalRequest(
        key="femnet_57", buyer="FEMNET", deliverable="Write and revise the FEMNET 2026 annual report",
        source_url=FEMNET_57_URL, proposal_emails=("recruitment@femnet.or.ke",), contact_evidence_url=FEMNET_57_URL,
        deadline=Deadline(date(2026, 12, 21)), reference="FNT/EOI/57/2026",
        remote=_ev("not_stated", "", FEMNET_57_URL),
        project_based=_ev("confirmed", "The consultancy will run for 25 days", FEMNET_57_URL),
        direct_proposals=_ev("confirmed", "Applications are by e-mails only, sent to: recruitment@femnet.or.ke.",
                             FEMNET_57_URL),
        solo_eligibility=_ev("confirmed", "This call is open to individual consultants", FEMNET_57_URL),
        quote_instructions="Brief technical and financial proposal with timeline and proposed fee",
        subject_line="FNT/EOI/57/2026 – Development of the FEMNET 2026 Annual Report",
        submission_steps=("Cover letter", "CV or organizational profile", "At least two similar reports",
                          "Brief technical and financial proposal"),
        solo_requirements=("Withholding tax deducted under Kenyan law",),
    ),
    SOS,      # 2026-12-17: defined in gambit.outreach.proposal_fixtures for the private preview
    KEPLER,
    ProposalRequest(
        key="helpage", buyer="HelpAge International",
        deliverable="Develop and test a social enterprise decision guide and tools for CSOs",
        source_url=HELPAGE_URL, proposal_emails=("jobs@helpage.org",), contact_evidence_url=HELPAGE_URL,
        deadline=Deadline(date(2027, 1, 4)),
        remote=_ev("not_stated", "", HELPAGE_URL, "the terms of reference PDF was not read"),
        project_based=_ev("confirmed", "develop and test a practical, context-sensitive social enterprise "
                                       "decision-making framework", HELPAGE_URL),
        direct_proposals=_ev("confirmed", "Interested consultants or teams should submit the following to "
                                          "jobs@helpage.org", HELPAGE_URL),
        solo_eligibility=_ev("confirmed", "the expertise of an individual or firm", HELPAGE_URL),
        quote_instructions="All-inclusive financial proposal covering fees, data collection, taxes and other costs",
        submission_steps=("Cover letter and CV", "Technical proposal with methodology, workplan and availability",
                          "Two comparable assignments and references", "All-inclusive financial proposal"),
        solo_requirements=("At least 8 to 10 years in business or social enterprise development",),
    ),
    ProposalRequest(
        key="y2y", buyer="Yellowstone to Yukon Conservation Initiative",
        deliverable="Audit the 2026 financial statements and prepare and file Form 990",
        source_url=Y2Y_URL, proposal_emails=("eddie@y2y.net", "chris@y2y.net"), contact_evidence_url=Y2Y_URL,
        deadline=Deadline(date(2027, 1, 8)),
        remote=_ev("confirmed", "The audit and all field work will be conducted remotely.", Y2Y_URL),
        project_based=_ev("conflicting", "with a similar schedule in subsequent years", Y2Y_URL,
                          "the 2026 audit is defined, but it asks for fees for subsequent years too"),
        direct_proposals=_ev("confirmed", "Email your proposal as a PDF to Eddie Skala", Y2Y_URL),
        solo_eligibility=_ev("not_open", "invites proposals from independent CPA firms", Y2Y_URL,
                             "Only independent CPA firms may propose: a solo operator would need to be a licensed CPA firm."),
        quote_instructions="Quote the 2026 audit and Form 990 fees separately in USD",
        submission_steps=("Engagement partner, day-to-day lead and tax lead", "Dated draft schedule",
                          "Audit and Form 990 fees quoted separately", "Two nonprofit client references"),
        solo_requirements=("Independent CPA firm", "Audit under US GAAS with a signed auditor's report"),
    ),
    ProposalRequest(
        key="africanenda", buyer="AfricaNenda Foundation",
        deliverable="Desk-based econometric study of instant payments and financial inclusion",
        source_url=AFRICANENDA_URL, proposal_emails=("info@africanenda.org",), contact_evidence_url=AFRICANENDA_URL,
        deadline=Deadline(date(2027, 1, 15), (time(23, 59),), "EAT", 3, "Jan 15, 2027, 11:59 p.m. EAT"),
        remote=_ev("not_stated", "", AFRICANENDA_URL),
        project_based=_ev("confirmed", "The project will run from February to April 2027 (70 days)", AFRICANENDA_URL),
        direct_proposals=_ev("confirmed", "Proposals should be submitted electronically by Friday, January 15, 2027",
                             AFRICANENDA_URL),
        solo_eligibility=_ev("not_open", "Proof of company registration or certificate of incorporation.",
                             AFRICANENDA_URL, "It asks for a consulting firm with proof of company registration."),
        quote_instructions="Detailed financial proposal with a full budget breakdown",
        subject_line="SIIPS in Africa 2027 – Workstream 3 – [Firm name]",
        submission_steps=("Technical proposal of at most 15 pages", "Financial proposal",
                          "Proof of company registration", "Bid for one workstream only"),
        solo_requirements=("Consulting firm with company registration", "Bid for one workstream only"),
    ),
    ProposalRequest(
        key="rise", buyer="RISE Partnership",
        deliverable="Five-year strategic plan and implementation roadmap",
        source_url=RISE_URL, proposal_emails=("greg.wilde@risepartnership.com",), contact_evidence_url=RISE_URL,
        deadline=Deadline(date(2027, 1, 18), (time(17, 0),), "Pacific", -8, "Jan 18, 2027, 5 p.m. Pacific"),
        budget_max=150_000, budget_currency="USD",
        remote=_ev("not_stated", "", RISE_URL, "it lists travel as a possible expense"),
        project_based=_ev("confirmed", "conclude no later than October 8, 2027", RISE_URL),
        direct_proposals=_ev("confirmed", "Proposals must be submitted by January 18, 2027, electronically in PDF format",
                             RISE_URL),
        solo_eligibility=_ev("confirmed", "The successful consultant or consulting team", RISE_URL),
        quote_instructions="Budget breakdown with fee structure and payment schedule, within the USD 150,000 cap",
        subject_line="RISE Partnership Strategic Consultant",
        submission_steps=("Cover letter of at most 2 pages", "Qualifications and examples", "Approach and work plan",
                          "Budget", "Three references"),
        solo_requirements=("Commercial general liability insurance of at least USD 1,000,000 per occurrence and a "
                           "USD 3,000,000 umbrella policy", "Licences needed to operate in the State of Oregon"),
    ),
    ProposalRequest(
        key="csa", buyer="Conservation South Africa",
        deliverable="Translate gender action plans, fact sheets and training materials into local languages",
        source_url=CSA_URL, proposal_emails=("procurementza@conservation.org",), contact_evidence_url=CSA_URL,
        deadline=Deadline(date(2026, 12, 22), (time(12, 0), time(0, 0)), "SAST", 2,
                          "Dec 22, 2026, conflicting cutoffs: 12h00 (noon) SAST and 12:00AM"),
        remote=_ev("not_stated", "", CSA_URL, "remote delivery is not confirmed"),
        project_based=_ev("confirmed", "project close-out on 25 January 2027", CSA_URL),
        direct_proposals=_ev("confirmed", "Quotations should be sent by email, in PDF format, to "
                                          "procurementza@conservation.org", CSA_URL),
        solo_eligibility=_ev("not_open", "Registered Entity with company registration documents and a valid tax "
                                         "clearance certificate", CSA_URL,
                             "It requires a registered entity with a South African tax clearance certificate."),
        quote_instructions="Quote in ZAR",
        subject_line="Translation Services for ECOWYL Gender Action Plans, Factsheets and Gender Mainstreaming "
                     "Training Material into Local Languages",
        submission_steps=("Signed quotation on letterhead", "BBBEE certificate or affidavit", "Two reference letters",
                          "Company registration and tax clearance", "Signed representation form"),
        solo_requirements=("Registered entity with a valid tax clearance certificate", "BBBEE certificate or affidavit"),
    ),
)

BY_KEY = {r.key: r for r in REQUESTS}
EXPECTED = {
    "adf": "needs_review", "femnet_56": "needs_review", "femnet_57": "needs_review", "sos": "qualified",
    # 2026-12-17: Kepler's quoted instruction says "or email" without naming the address, so no email is designated.
    "kepler": "needs_review", "helpage": "needs_review", "y2y": "needs_review", "africanenda": "needs_review",
    "rise": "needs_review", "csa": "needs_review",
}
