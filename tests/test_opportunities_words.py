"""Words that mean something else, institute names that are not a subject, and fields we could not see (science audit 1, H5, H6, M10,
L1). The lines are real, 2026-12-23."""

import pytest

from gambit.opportunities import tagging
from gambit.opportunities.taxonomy import BY_KEY, TYPES


def keys(text, title="Scientist", strength="required"):
    return {t.value for t in tagging.read_posting(title, [(text, strength)]).tags}


@pytest.mark.parametrize("line,yes,no", [
    ("Knowledge of ICH/GCP guidelines and clinical trial conduct", "good_clinical_practice", "cloud"),
    ("Experience with GCP or AWS", "cloud", "good_clinical_practice"), ("Deploy models on Google Cloud (GCP)", "cloud", "good_clinical_practice"),
    ("Practical analytical chemistry knowledge, especially chromatography (HPLC, SFC, LC-MS)", "chromatography", "protein_purification"),
    ("Protein purification by affinity chromatography", "protein_purification", ""), ("Purify antibodies using size exclusion chromatography", "protein_purification", ""),
    ("Experience with spatial proteomics and imaging", "proteomics", "mass_spec"), ("LC-MS proteomics", "mass_spec", ""),
    ("Increase the probability of success of our programs", "", "probability"), ("Coursework in probability and statistics", "probability", ""), ("Bayesian methods", "probability", ""),
    ("Experience with single cell cloning.", "", "single_cell"), ("Single cell RNA sequencing", "single_cell", ""), ("Analyze single-cell data", "single_cell", ""),
    ("Investigate brain function using in vivo recording in humans", "", "in_vivo"), ("Run in vivo pharmacology studies in mice", "in_vivo", ""),
    ("As described in 15 C.F.R. part 28", "", "r"), ("Budget for R/R&D activities", "", "r"), ("Experience with R, Python or SAS", "r", ""), ("Experience with R, Python or SAS", "sas", ""),
    ("Structure elucidation by NMR and HPLC", "nmr", ""), ("H&E and immunohistochemistry staining", "histology", ""), ("Work under cGMP", "gmp", ""), ("X-ray diffraction of thin films", "xrd", ""),
])
def test_a_word_counts_only_in_its_own_sense(line, yes, no):
    found = keys(line)
    assert (not yes or yes in found) and (not no or no not in found)


@pytest.mark.parametrize("line", ["LC-MS/MS operation and method development, including UHPLC, UV detection, high-resolution MS, and fragmentation methods.",
                                  "Identify proteins by MS and interpret proteomics data", "Native MS experience required"])
def test_ms_beside_an_instrument_is_not_a_masters_degree(line):
    assert tagging.read_posting("Scientist, Mass Spectrometry", [(line, "required")]).degree[0] == ""


@pytest.mark.parametrize("line", ["MS in analytical chemistry with mass spectrometry experience", "BS/MS in chemistry; HPLC experience", "PhD or MS degree with experience in proteomics"])
def test_ms_as_a_degree_still_counts_there(line):
    assert tagging.read_posting("Scientist", [(line, "required")]).degree[0] in ("masters", "bachelors")


@pytest.mark.parametrize("title,yes", [("Immune Drivers of Autoimmune Disease", "immunology"), ("Asthma and Allergic Diseases Cooperative Research Centers", "immunology"), ("Transplantation Tolerance", "immunology"),
                                       ("Qubit Science", "physics"), ("Quantum Virtual Laboratory", "physics"), ("Ocean Technology and Interdisciplinary Coordination", "earth_science"), ("Antarctic Research", "earth_science"),
                                       ("Vaccine Development for Tuberculosis", "microbiology")])
def test_fields_we_could_not_see(title, yes):
    assert yes in keys("Research.", title)


@pytest.mark.parametrize("line,no", [
    ("Participating: National Institute of Environmental Health Sciences (NIEHS)", "toxicology"), ("The Helping to End Addiction Long-term Initiative funds joint pain work", "behavioral_science"),
    ("The National Institute of Allergy and Infectious Diseases invites applications", "microbiology"), ("The National Institute of Allergy and Infectious Diseases invites applications", "immunology"),
    ("supported by the National Cancer Institute (NCI) and the National Heart, Lung, and Blood Institute", "cancer"), ("The National Institute on Drug Abuse and the National Institute of Mental Health", "behavioral_science"),
])
def test_an_institutes_name_is_not_a_subject(line, no):
    assert no not in tagging.term_hits([(line, "")], blank=tagging.INSTITUTES)
    assert no in tagging.term_hits([(line, "")]) or no == "toxicology"


def test_the_quote_is_still_the_whole_line():
    line = "The National Cancer Institute funds research on leukemia."
    assert tagging.term_hits([(line, "")], blank=tagging.INSTITUTES)["cancer"][1] == line


def test_graduate_education_is_a_degree_not_a_subject():
    assert "stem_education" not in keys("12 years of experience (or equivalent combination of graduate education and experience)", "Staff Software Engineer")


def test_names_say_what_is_in_them():
    assert TYPES["research_position"] == "Job"
    assert [BY_KEY[k].label for k in ("systems_biology", "structural_biology", "molecular_biology", "microbiology", "physiology")] == [
        "Systems and synthetic biology", "Structural biology and protein engineering", "Molecular and cell biology", "Microbiology and infectious disease", "Physiology, aging and chronic disease"]
