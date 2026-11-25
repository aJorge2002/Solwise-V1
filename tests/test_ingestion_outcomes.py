"""Intervention measure (2026-10-19): every representative file reaches the outcome pinned in ingestion_outcome_cases.CASES through
the real upload route (auto-save on, no AI key: the Python check only)."""
import pytest
from ingestion_outcome_cases import CASES, run
from test_financial_upload_web import FinEnv


@pytest.mark.parametrize("group, name, filename, make, expected", CASES, ids=[c[1] for c in CASES])
def test_each_file_reaches_its_expected_outcome(tmp_path, group, name, filename, make, expected):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})
    client = env.signed_in("owner@test.co")
    outcome, where = run(env, client, filename, make())
    assert outcome == expected, (name, where)


def test_the_mixed_pdf_is_a_partial_reading_that_names_what_it_left_out(tmp_path):
    from test_financial_upload_web import text
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})
    client = env.signed_in("owner@test.co")
    case = next(c for c in CASES if c[1].startswith("Text P&L + scanned"))
    _outcome, where = run(env, client, case[2], case[3]())
    assert "Page 2: it is a scanned image" in text(client.get(where))
