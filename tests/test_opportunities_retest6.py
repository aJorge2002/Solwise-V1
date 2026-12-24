"""Independent re-test 6 (2026-12-23): what a person lacks is never turned round, LA is a place, and an unknown subject is told."""

import pytest

from gambit.opportunities import query


@pytest.mark.parametrize("text", ["i don't have a bachelors, lab jobs", "jobs for someone without a bachelors", "haven't got a degree yet", "dropped out of college, lab work", "never finished my bachelor's, technician jobs", "without a bachelor's degree lab jobs"])
def test_no_first_degree_is_never_one_they_have(text):
    got = query.read(text)
    assert got.no_degree and not got.takes and "bachelor" not in got.words


@pytest.mark.parametrize("text, no_phd, takes", [("non phd scientist jobs", True, ""), ("i dont have a phd but have a bachelors in chemistry", True, "bachelors"), ("lab jobs without a masters or phd", False, "bachelors"),
                                                 ("don't have a master's, data science jobs", False, "bachelors"), ("jobs with a master's in biology", False, "masters"), ("i have a bachelors, lab jobs", False, "bachelors")])
def test_the_degree_they_lack_and_the_one_they_have(text, no_phd, takes):
    got = query.read(text)
    assert (got.no_phd, got.takes, got.no_degree) == (no_phd, takes, False)


@pytest.mark.parametrize("text", ["science jobs la", "biotech la", "lab tech la", "jobs around la", "research jobs la area", "LA lab jobs", "jobs in la"])
def test_la_is_los_angeles(text):
    assert query.read(text).place == "Los Angeles area"


@pytest.mark.parametrize("text", ["jobs in la jolla", "jobs in new orleans la", "lab jobs in baton rouge, LA", "label free assays", "roles at hoffmann la roche"])
def test_la_in_another_name_is_not(text):
    assert query.read(text).place != "Los Angeles area"


@pytest.mark.parametrize("text, subject", [("ba in history", "history"), ("i have a bachelors in philosophy", "philosophy"), ("i majored in theology, lab jobs", "theology")])
def test_a_subject_nobody_can_search_by_is_told(text, subject):
    got = query.read(text)
    assert subject not in got.words and any(f"\u201c{subject}\u201d is not a subject" in n for n in got.notes)


def test_a_known_subject_is_used_and_a_pharmacist_is_one():
    assert query.read("i have a bachelors in zoology").about == ("plant_animal_science",)
    assert query.read("i am a pharmacist wanting to work in industry").doctor == "pharmacist"
    assert any("Graduate Research Fellowship" in n for n in query.read("nsf graduate research fellowship").notes)


@pytest.mark.parametrize("text", ["positions that do not require a bachelor's degree", "lab work not needing a degree", "jobs that dont ask for a bachelors", "i quit college, lab jobs"])
def test_a_degree_that_is_not_required(text):   # re-test 7
    got = query.read(text)
    assert got.no_degree and not got.takes


@pytest.mark.parametrize("text, visa", [("no visa sponsorship needed, chemist jobs", False), ("i don't need sponsorship", False), ("i do not need a visa, chemist jobs", False), ("jobs that will sponsor h1b", True), ("jobs with visa sponsorship", True), ("i need visa sponsorship", True)])
def test_not_needing_a_visa_is_not_asking_for_one(text, visa):
    assert query.read(text).visa is visa


def test_small_words_beside_the_new_rules():
    assert query.read("microbiologist, la").place == "Los Angeles area" and query.read("la nina climate grants").place == "" and "LA" in query.read("analyst jobs in broussard, LA").filters["state"]
    assert query.read("nonphd biology jobs").no_phd and query.read("jobs not asking for a phd in chemistry").no_phd and not query.read("jobs that require a phd in chemistry").no_phd
    assert any("theater" in n for n in query.read("i studied theater, want a lab job").notes)
    assert not query.read("i left academia, want industry jobs").no_degree and not query.read("i left school to teach, i have a phd in chemistry").takes
