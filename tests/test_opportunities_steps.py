"""2026-12-23: "Toward my goals" shows sound next steps apart from the rest. A short list is right; a full one of weak ones is not."""

import pytest

from gambit.opportunities import match, profile
from test_opportunities_person import award, me, posting


def step(o, who, **kw):
    return match.is_step(o, who, match.compare(o, who), **kw)


CHEMIST = me("B.S. in Chemistry, Test University, 2024\n- PCR and cell culture\n- Python").edited(goals=("neuroscience",))


def test_a_job_about_the_goal_that_uses_what_the_person_has_is_a_step():
    good = posting("Neuroscience Research Associate", "Bachelor's degree in chemistry or biology", "Neuroscience experiments with PCR and cell culture")
    assert step(good, CHEMIST)
    assert not step(good, CHEMIST.edited(goals=()))


@pytest.mark.parametrize("title, lines", [
    ("Neuroscience Research Associate", ("PhD in neuroscience required", "PCR and cell culture")),                      # a degree they do not have
    ("Director, Neuroscience", ("Bachelor's degree in chemistry", "PCR and cell culture")),                             # nobody starts by leading it
    ("Research Associate, Neuroscience (m/w/d)", ("Bachelor's degree in chemistry", "PCR and cell culture")),           # a posting in German
    ("Mechanical Engineer", ("Bachelor's degree in mechanical engineering", "CAD and Python")),                         # about something else
    ("Neuroscience Research Associate", ("Bachelor's degree in chemistry", "6+ years of experience in neuroscience", "PCR"))])   # years nobody new has
def test_what_does_not_hold_is_not_a_step(title, lines):
    assert not step(posting(title, *lines), CHEMIST)


def test_a_place_abroad_is_a_step_only_when_asked_for():
    o = {**posting("Neuroscience Research Associate", "Bachelor's degree in chemistry", "Neuroscience experiments with PCR and cell culture"), "states": ["intl"]}
    assert not step(o, CHEMIST) and step(o, CHEMIST, abroad=True) and step({**o, "states": ["MA", "intl"]}, CHEMIST)


def test_a_physician_needs_the_specialty():
    who = me("Doctor of Medicine, Test School of Medicine, 2013\nNeurologist\n- Clinical trials, ICH-GCP certified").edited(goals=("clinical_research",))
    assert step(posting("Medical Director, Neuroscience Clinical Development", "MD required", "Lead clinical trials in neuroscience"), who)
    assert not step(posting("Medical Director, Eye Care Clinical Development", "MD required", "Lead clinical trials in eye care"), who)


def test_an_award_for_the_persons_level_is_a_step_and_one_for_another_is_not():
    who = me("Ph.D. candidate in Neuroscience, Example University, expected 2028\nB.A. in Psychology, Example College, 2022").edited(goals=("neuroscience",))
    anything = lambda o: {**o, "facts": {**o["facts"], "any_field": True}}  # noqa: E731
    assert step(anything(award("F31", "", ["graduate"])), who)
    assert not step(anything(award("K08", "clinical", ["faculty"])), who) and not step(anything(award("T32", "", ["graduate"], submits="university")), who)
