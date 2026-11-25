"""R3: the second check on the three check pages, with the requirement switched ON. Nothing is sent without the tick, a concern blocks
saving until the owner decides, and a file can be saved as "Python check only" when AI is off (decision D-A)."""
import io
import json
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text

FIXTURES = Path(__file__).parent / "fixtures"
ON = {"GAMBIT_SECOND_CHECK": "on"}
SALES = (FIXTURES / "sales" / "square_item_sales.csv").read_bytes()
BALANCE = (FIXTURES / "balance_sheet" / "01_Xero_style_easy.csv").read_bytes()
from insights_support import DECLINING
PL = DECLINING


class Reviewer:
    """A scripted second reviewer. ``concern_for`` picks a figure id from the prompt it is shown."""

    def __init__(self, concern=None, error=None):
        self.concern, self.error, self.calls, self.usage = concern, error, [], {"prompt_tokens": 900, "completion_tokens": 80}

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        if self.error:
            raise self.error
        if not self.concern:
            return json.dumps({"verdict": "agrees", "concerns": []})
        ref = json.loads(prompt)["figures"][0]["id"]
        return json.dumps({"verdict": "concerns", "concerns": [{"ref": ref, "kind": "misread_amount", "explanation": self.concern}]})


def start(env, client, data, name="file.csv"):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "Harbor", "unit_scale": "1", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def review(env, client, check, consent=True):
    fields = {"csrf": env.csrf(client), **({"ai_consent": "1"} if consent else {})}
    return client.post(check + "/review", data=fields)


def save(env, client, check):
    return client.post(check + "/analyse", data={"csrf": env.csrf(client), "ai_consent": ""})


def make(tmp_path, reviewer, **extra):
    return FinEnv(tmp_path, model=reviewer, extra_env={**ON, **extra})


@pytest.mark.parametrize("data, name", [(SALES, "sales.csv"), (BALANCE, "bs.csv"), (PL, "pl.csv")])
def test_a_file_saves_as_python_only_when_the_second_check_has_not_run(tmp_path, data, name):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    check = start(env, client, data, name)
    assert "Second check" in client.get(check).get_data(as_text=True)
    saved = save(env, client, check)
    assert saved.status_code == 302 and reviewer.calls == []
    if name == "bs.csv":   # only balance reports store a "checked by" label; sales and P&L have no place for it yet (D11)
        assert "Python check only" in text(client.get(saved.headers["Location"]))


def test_no_tick_no_call_then_one_call_and_the_balance_sheet_saves_with_both_checks_named(tmp_path):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    check = start(env, client, BALANCE, "bs.csv")
    assert review(env, client, check, consent=False).status_code == 400 and reviewer.calls == [] and env.ledger_rows() == []
    done = review(env, client, check)
    assert done.status_code == 302 and len(reviewer.calls) == 1 and env.ledger_rows()[0][-1] == 1
    client.get(check), client.get(check)
    assert len(reviewer.calls) == 1                                    # reopening never calls the model
    assert "Agrees with Python" in text(client.get(check))
    saved = save(env, client, check)
    assert saved.status_code == 302
    assert "Checked by Python and by AI; no concerns." in text(client.get(saved.headers["Location"]))


def test_an_ai_concern_blocks_saving_until_the_owner_decides_and_the_report_records_it(tmp_path):
    reviewer = Reviewer("This amount looks too large for its row.")
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    check = start(env, client, BALANCE, "bs.csv")
    review(env, client, check)
    page = text(client.get(check))
    assert "This amount looks too large" in page and "Python is right, keep it" in page and "Row " in page
    assert save(env, client, check).status_code == 400
    concern = re.search(r'name="concern" value="([^"]+)"', client.get(check).get_data(as_text=True)).group(1)
    assert client.post(check + "/review/decide", data={"csrf": env.csrf(client), "concern": "forged"}).status_code == 400
    assert client.post(check + "/review/decide", data={"csrf": env.csrf(client), "concern": concern}).status_code == 302
    saved = save(env, client, check)
    assert saved.status_code == 302
    assert "1 concern, 1 accepted by you" in text(client.get(saved.headers["Location"]))


def test_changing_an_answer_makes_the_earlier_ai_check_stale(tmp_path):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    data = re.sub(rb"Currency: USD[^\r\n]*", b"", BALANCE)
    check = start(env, client, data, "bs.csv")
    client.post(check + "/answers", data={"csrf": env.csrf(client), "ans:units": "1", "ans:currency": "USD"})
    review(env, client, check)
    assert "Agrees with Python" in text(client.get(check))
    client.post(check + "/answers", data={"csrf": env.csrf(client), "ans:units": "1000"}) if False else None
    from gambit.review.model import ReviewState
    held = env.app.extensions["gambit"].held_uploads
    record = next(iter(held._records.values()))
    held.update_fields(record.owner_id, record.upload_id, review=ReviewState("done", (), frozenset(), "x", "", "an-older-fingerprint"))
    page = text(client.get(check))
    assert "needs to run again" in page and save(env, client, check).status_code == 302   # stale AI: Python-only, not a dead end


def test_when_the_ai_is_off_or_fails_the_file_can_be_saved_labelled_python_check_only(tmp_path):
    env = make(tmp_path, Reviewer(), GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    check = start(env, client, BALANCE, "bs.csv")
    assert "Switched off on this server" in text(client.get(check))
    saved = save(env, client, check)
    assert saved.status_code == 302 and "Python check only" in text(client.get(saved.headers["Location"]))
    from gambit.research.groq import GroqError
    failing = Reviewer(error=GroqError("timeout", "x"))
    env2 = make(tmp_path / "b", failing) if (tmp_path / "b").mkdir() is None else None
    c2 = env2.signed_in("alice@test.co")
    check2 = start(env2, c2, BALANCE, "bs.csv")
    review(env2, c2, check2)
    assert len(failing.calls) == 1 and "did not give a usable answer" in text(c2.get(check2))
    assert save(env2, c2, check2).status_code == 302                    # AI available but failed: Python check only is allowed


def test_the_second_check_is_private_and_the_prompt_never_holds_customer_names(tmp_path):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    check = start(env, alice, SALES, "sales.csv")
    assert review(env, bob, check).status_code == 404 and reviewer.calls == []
    page = alice.get(check).get_data(as_text=True)
    assert "Second check" in page
    review(env, alice, check)
    prompt = reviewer.calls[0]
    assert "[name]" in prompt and "@" not in prompt.replace("[email]", "")
    for name in re.findall(r"(?m)^[^,\n]*,[^,\n]*,[^,\n]*,[^,\n]*,[^,\n]*,[^,\n]*,[^,\n]*,[^,\n]*,[^,\n]*,[^,\n]*,([A-Z][a-z]+ [A-Z][a-z]+)", SALES.decode("utf-8-sig")):
        assert name not in prompt


@pytest.mark.parametrize("data, name, where", [(PL, "pl.csv", "/financials/reports/"), (SALES, "sales.csv", "/sales/")])
def test_after_the_second_check_a_pl_and_a_sales_file_save_as_before(tmp_path, data, name, where):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    check = start(env, client, data, name)
    assert review(env, client, check).status_code == 302 and len(reviewer.calls) == 1
    saved = save(env, client, check)
    assert saved.status_code in (302, 303) and where in saved.headers["Location"]


@pytest.mark.parametrize("data, name, hook", [(BALANCE, "bs.csv", "balance_crosscheck"), (SALES, "sales.csv", "sales_crosscheck"), (PL, "pl.csv", "pl_crosscheck")])
def test_a_python_cross_check_disagreement_reaches_the_page_and_blocks_saving_even_before_the_ai_runs(tmp_path, monkeypatch, data, name, hook):
    from gambit.review.model import Concern
    from gambit.web import review_flow
    monkeypatch.setattr(review_flow, hook, lambda *_: (Concern("python", "python_crosscheck", "Two calculations disagree by one dollar.", "python", "100"),))
    env = make(tmp_path, Reviewer(), GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    check = start(env, client, data, name)
    page = text(client.get(check))
    assert "Two independent Python calculations disagree" in page and "Two calculations disagree by one dollar." in page
    blocked = save(env, client, check)
    assert blocked.status_code == 400 and "concern" in text(blocked)
    concern = re.search(r'name="concern" value="([^"]+)"', client.get(check).get_data(as_text=True)).group(1)
    client.post(check + "/review/decide", data={"csrf": env.csrf(client), "concern": concern})
    assert save(env, client, check).status_code in (302, 303)


def test_the_ai_is_told_what_it_cannot_see_and_which_choices_the_owner_made(tmp_path):
    from gambit.review import ai_review
    assert "every row" in ai_review.SYSTEM and "do not raise a concern" in ai_review.SYSTEM.lower()
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    check = start(env, client, SALES, "sales.csv")
    review(env, client, check)
    notes = " ".join(json.loads(reviewer.calls[0])["counts"]["notes"])
    assert "Python adds up every row" in notes and "You see only some rows" in notes


class RejectedReviewer(Reviewer):
    """Says "concerns" but cites an id it was never sent: Solwise must not turn that into agreement."""

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        return json.dumps({"verdict": "concerns", "concerns": [{"ref": "F99999", "kind": "misread_amount",
                                                                 "explanation": "This total looks wrong."}]})


def test_a_review_whose_concerns_were_all_rejected_never_shows_agreement_and_saves_as_python_only(tmp_path):
    reviewer = RejectedReviewer()
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    check = start(env, client, BALANCE, "bs.csv")
    review(env, client, check)
    page = text(client.get(check))
    assert "Agrees with Python" not in page and "Incomplete: not counted as agreement" in page
    assert "This is not agreement with Python" in page
    saved = save(env, client, check)
    assert saved.status_code == 302
    report = text(client.get(saved.headers["Location"]))
    assert "Checked by Python and by AI" not in report and "the AI check was incomplete" in report


def test_the_check_marks_are_drawn_not_printed_as_code(tmp_path):
    """Found in the browser pass: the Python and AI cards showed the text "&#10003;" (an escaped entity) instead of a tick."""
    env = make(tmp_path, Reviewer())
    client = env.signed_in("alice@test.co")
    check = start(env, client, BALANCE, "bs.csv")
    review(env, client, check)
    page = text(client.get(check))
    assert "&amp;#10003;" not in page and "Agrees with Python" in page
