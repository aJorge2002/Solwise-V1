"""Who an award is for and who sends the application (science audit 1, findings C2, M3, M5). Titles are the real notices' own."""

from __future__ import annotations

import pytest

from gambit.opportunities import awards

NSF, NIH = "National Science Foundation", "National Institutes of Health"


@pytest.mark.parametrize("title,agency,submits,careers,needs", [
    ("Ruth L. Kirschstein National Research Service Award (NRSA) Individual Predoctoral Fellowship (Parent F31)", NIH, "sponsor", ("graduate",), ""),
    ("Ruth L. Kirschstein (NRSA) Individual Fellowship for Students at Institutions with NIH-Funded Training Programs (Parent F30)", NIH, "sponsor", ("graduate",), "dual"),
    ("Ruth L. Kirschstein (NRSA) Individual Postdoctoral Fellowship (Parent F32)", NIH, "sponsor", ("postdoctoral",), "phd"),
    ("Ruth L. Kirschstein (NRSA) Individual Senior Fellowship (Parent F33)", NIH, "sponsor", ("experienced",), "senior"),
    ("Predoctoral to Postdoctoral Transition Award (Parent F99/K00 - Clinical Trial Not Allowed)", NIH, "sponsor", ("graduate",), ""),
    ("Mentored Research Scientist Development Award (Parent K01 - Independent Clinical Trial Not Allowed)", NIH, "sponsor", ("postdoctoral", "faculty"), "phd"),
    ("Mentored Clinical Scientist Research Career Development Award (Parent K08 Independent Clinical Trial Required)", NIH, "sponsor", ("postdoctoral", "faculty"), "clinical"),
    ("Mentored Patient-Oriented Research Career Development Award (Parent K23)", NIH, "sponsor", ("postdoctoral", "faculty"), "clinical"),
    ("Mentored Clinician Research Scientist Career Development Award (KC1)", NIH, "sponsor", ("postdoctoral", "faculty"), "clinical"), ("Mentored Career Transition Award (KT1/R00)", NIH, "sponsor", ("postdoctoral",), "phd"),
    ("Midcareer Investigator Award in Patient-Oriented Research (Parent K24)", NIH, "sponsor", ("experienced",), "clinical"), ("Emerging Global Leader Award (K43)", NIH, "sponsor", ("postdoctoral", "faculty"), "abroad"),
    ("NHLBI Career Transition Award for Intramural Postdoctoral Fellows and Research Trainees (K22)", NIH, "sponsor", ("postdoctoral",), "intramural"), ("NIAID Career Transition Award (K22)", NIH, "sponsor", ("postdoctoral",), "phd"),
    ("Institutional Mentored Career Development Award (Parent K12)", NIH, "university", (), ""), ("Academic Career Excellence (ACE) Award (K32)", NIH, "sponsor", ("postdoctoral",), "phd"),
    ("NASA SPACE TECHNOLOGY GRADUATE RESEARCH OPPORTUNITIES – FALL 2027 (NSTGRO27)", "NASA", "sponsor", ("graduate",), ""), ("NIDCD Research Dissertation Fellowship for Au.D. Audiologists (F32)", NIH, "sponsor", ("graduate",), "profession"),
    ("Medical Scientist Training Program (MSTP) (T32)", NIH, "university", (), ""),
    ("NIH Small Business Innovation Research Grant (Parent SBIR [R43/R44] Clinical Trial Optional)", NIH, "company", (), ""),
    ("Small Business Innovation Research (SBIR) program, Phase I", "Department of Energy", "company", (), ""),
    ("Postdoctoral Research Fellowships in Biology (PRFB)", NSF, "person", ("postdoctoral",), "phd"),
    ("NSF Astronomy and Astrophysics Postdoctoral Fellowships (AAPF)", NSF, "person", ("postdoctoral",), "phd"),
    ("EPSCoR Graduate Fellowship Program (EGFP)", NSF, "university", (), ""), ("Genesis Mission Graduate Fellowship Pilot", "Office of Science", "university", (), ""),
    ("Research Experiences for Undergraduates (REU)", NSF, "university", (), ""),
])
def test_an_award_says_who_it_is_for_and_who_applies(title, agency, submits, careers, needs):
    found = awards.find(title, "", agency)
    assert (found.submits, found.careers, found.needs) == (submits, careers, needs)
    assert found.words and found.short


def test_an_ordinary_research_grant_is_left_to_its_own_words():
    assert awards.find("Computational Genomics Research (R01 Clinical Trial Optional)", "", NIH) is None
    assert awards.find("Plant Biotic Interactions", "", NSF) is None


def test_only_fellowships_with_a_known_rule_state_citizenship():
    assert "permanent resident" in awards.find("Predoctoral Fellowship (Parent F31)", "", NIH).citizen
    assert awards.find("Pathway to Independence Award (K99/R00)", "", NIH).citizen == ""   # K99 has no such rule, and most other K awards do
    assert "permanent resident" in awards.find("Career Development Award (Parent K08)", "", NIH).citizen
    assert awards.find("Limited Competition: Small Grant Program for NIDDK K01/K08/K23/K25 Recipients (R03)", "", NIH) is None   # for people who hold a K award, not a K award


@pytest.mark.parametrize("text,want", [
    ("Mandatory preliminary proposals are due on or before December 9, 2026, 6 pm Eastern Time, and the target deadline for invited full proposals is March 18, 2027.", ("2026-12-09", True)),
    ("A Notice of Intent is required and is due by November 16, 2026.", ("2026-11-16", True)), ("Letters of intent are due January 5, 2027.", ("2027-01-05", False)),
    ("Applicants may send a letter of intent.", None), ("Full proposals are due March 18, 2027.", None)])
def test_an_earlier_step_with_its_own_date_is_found(text, want):
    from gambit.opportunities import tagging
    got = awards.first_step(f"A program. {text} More words.", tagging.days_in)
    assert (got and (got["day"], got["must"])) == want


@pytest.mark.parametrize("text,said", [
    ("Proposals must be submitted by the individual, not the host institution.", True), ("Applications are submitted directly by individuals.", True), ("Awards are made to individuals.", True),
    ("Individuals may not apply.", False), ("Proposals are submitted by universities.", False),
])
def test_the_text_can_say_a_person_applies(text, said):
    assert bool(awards.by_person(f"Hello. {text} Bye.")) is said


def test_one_winner_notices_are_known():
    kind = lambda title, text="": awards.closed_to(title, text)[0]  # noqa: E731
    assert kind("Single Source: Continued Development of the Kids First Data Resource") == "one" and kind("Open Competition in Single Cell Biology") == ""
    # audit 1's own example: nothing in the title, and the text says it outright (science audit 2, N11)
    said = "The only eligible applicant is the Mississippi State University; no other applications will be considered."
    assert awards.closed_to("National Center for Narrative Intelligence (NCNI)", f"A center. {said}") == ("one", said)
    assert kind("A Program", "Only the University of California Santa Cruz is eligible to apply for this single source NOFO.") == "one" and kind("African Medical Devices Program", "Sole Source") == "one"
    assert kind("Emerging Investigator Award (R35)", "It provides the primary and most likely sole source of NHLBI funding on individual awards.") == ""
    # a class of institutions is not one applicant
    assert kind("Limited Competition: Centers (P30)", "Eligibility is restricted to institutions that are located in an IDeA-eligible state.") == "some" and kind("Limited Competition: Superfund Program (P42)", "Eligible applicants are limited to accredited institutes of higher education.") == "some"
    assert kind("Limited Competition: Programs in Translational Science", "Eligibility for this NOFO is limited to recipients that have successfully competed for an award under the CTSA program.") == "holders"
    assert kind("Cooperative Agreement for affiliated Partner with Rocky Mountain CESU") == "holders" and kind("Limited Competition: Renewal of Existing Clinical Trial Awards (U01)") == "holders"


def test_usual_dates_come_from_the_code():
    assert awards.usual_dates("(Parent F31)").startswith("April 8") and awards.usual_dates("(R01 Clinical Trial Optional)").startswith("February 5")
    assert awards.usual_dates("Center Grant (P30)") == ""
