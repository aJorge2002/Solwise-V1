"""Zero-input Task 9: upload and privacy copy reflect the active saving mode."""
import pytest

from test_financial_upload_web import FinEnv

PROMISE = "Solwise saves your report when the numbers check out. You can change how it was read, or delete it, from the report."


@pytest.mark.parametrize("path", ["/workspace", "/financials", "/privacy", "/files"])
def test_automatic_upload_pages_do_not_promise_only_results_are_saved(tmp_path, path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    client = env.signed_in("alice@test.co")
    response = client.get(path)
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for stale in ('name="unit_scale"', "Nothing is saved until", "never saves a file until",
                  "Only the results are saved", "Only your results are saved", "never written to disk"):
        assert stale not in body
    if path != "/financials":
        assert PROMISE in body


def test_privacy_discloses_saved_cells_and_automatic_column_suggestions(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    body = env.app.test_client().get("/privacy").get_data(as_text=True)
    assert "When a report is saved automatically, Solwise keeps its cells with contact details removed" in body
    assert "automatic column suggestion" in body
    assert "No text cell is sent" in body
    assert "Solwise uses Groq, an AI provider, only when you press a button" not in body


def test_manual_upload_mode_keeps_the_existing_promise(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "off"})
    client = env.signed_in("alice@test.co")
    home = client.get("/workspace").get_data(as_text=True)
    privacy = client.get("/privacy").get_data(as_text=True)
    assert "never saves a file until you have checked how it was read" in home
    assert "Only the results are saved" in home
    assert "never written to disk" in privacy
    assert PROMISE not in home + privacy
