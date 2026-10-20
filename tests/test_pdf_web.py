"""P3: PDF upload end to end. Nothing is sent before the tick; the AI proposes, the code verifies, the existing pipelines check."""
import io
import json
import re

import pytest
from pdf_support import BALANCE_LINES, PNL_LINES, make_pdf
from test_financial_upload_web import FinEnv, text

PLACE = re.compile(r"^p(\d+):l(\d+) (.*)$")


class PdfModel:
    """A careful model working from the numbered prompt only (it sees nothing else)."""

    def __init__(self, columns, kind="profit_and_loss", extra=()):
        self.columns, self.kind, self.extra, self.calls = columns, kind, list(extra), []
        self.usage = {"prompt_tokens": 1500, "completion_tokens": 400}

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        rows = []
        for entry in prompt.splitlines():
            match = PLACE.match(entry)
            if not match or match.group(3).startswith("As at ") or any(c in match.group(3) for c in self.columns):
                continue
            page, line, body = int(match.group(1)), int(match.group(2)), match.group(3)
            tokens, tail = body.split(" "), []
            while tokens and re.fullmatch(r"-?[\d,]+", tokens[-1]) and len(tail) < len(self.columns):
                tail.insert(0, tokens.pop())
            label = " ".join(tokens)
            if len(tail) == len(self.columns):
                rows += [{"label": label, "period_or_date": c, "amount_text": a, "page": page, "line": line} for c, a in zip(self.columns, tail)]
            elif label.isupper() or label.endswith(("Assets", "Liabilities")):
                rows.append({"label": label, "period_or_date": "", "amount_text": "", "page": page, "line": line})
        return json.dumps({"document_kind": self.kind, "rows": rows + self.extra})


def start(env, client, pdf, name="statement.pdf"):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "Harbor", "file": (io.BytesIO(pdf), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def read(env, client, check, consent=True):
    fields = {"csrf": env.csrf(client)}
    if consent:
        fields["ai_consent"] = "1"
    return client.post(check + "/pdf-read", data=fields)


@pytest.fixture
def pnl_env(tmp_path):
    model = PdfModel(["FY2023", "FY2024"])
    return FinEnv(tmp_path, model=model), model


def test_a_pdf_shows_exactly_what_would_be_sent_and_nothing_is_sent_yet(pnl_env):
    env, model = pnl_env
    client = env.signed_in("alice@test.co")
    lines = PNL_LINES + ["Contact jane@example.com or 555-123-4567"]
    response = start(env, client, make_pdf([lines]))
    assert response.status_code == 302
    check = response.headers["Location"]
    page = text(client.get(check))
    assert "Check what will be sent" in page and "p1:l4 Sales 100,000 90,000" in page
    assert "[email]" in page and "[phone]" in page and "jane@example.com" not in page
    client.get(check), client.get(check)
    assert model.calls == [] and env.ledger_rows() == []


def test_without_the_tick_nothing_is_sent(pnl_env):
    env, model = pnl_env
    client = env.signed_in("alice@test.co")
    check = start(env, client, make_pdf([PNL_LINES])).headers["Location"]
    refused = read(env, client, check, consent=False)
    assert refused.status_code == 400 and "Tick the box" in text(refused) and model.calls == [] and env.ledger_rows() == []


def test_the_read_costs_two_credits_shows_the_banner_and_hands_over_to_the_pl_check(pnl_env):
    env, model = pnl_env
    client = env.signed_in("alice@test.co")
    check = start(env, client, make_pdf([PNL_LINES + ["Contact jane@example.com"]])).headers["Location"]
    done = read(env, client, check)
    assert done.status_code == 302 and done.headers["Location"] == check
    assert len(model.calls) == 1 and "jane@example.com" not in model.calls[0] and "[email]" in model.calls[0]
    assert len(env.ledger_rows()) == 1 and env.ledger_rows()[0][-1] == 2          # two credits
    page = text(client.get(check))
    assert "Check your data" in page and "Read from a PDF by AI" in page and "page 1, line 4" in page
    client.get(check)
    assert len(model.calls) == 1                               # reopening never calls the model again


def test_a_balance_sheet_pdf_reaches_a_saved_report_with_the_owners_figures(tmp_path):
    # 2026-10-19: this balance sheet balances and its printed totals match its lines, so it is read offline from the PDF's text and
    # nothing is sent to the AI (before, the owner had to tick the box and spend two credits). The figures saved are the same.
    model = PdfModel(["30 Sep 2026"], kind="balance_sheet")
    env = FinEnv(tmp_path, model=model)
    client = env.signed_in("alice@test.co")
    check = start(env, client, make_pdf([BALANCE_LINES])).headers["Location"]
    page = client.get(check).get_data(as_text=True)
    assert "Check your balance sheet" in page and "Read from your PDF" in page and "with no AI" in page
    assert model.calls == [] and env.ledger_rows() == []
    answers = {"csrf": env.csrf(client)}
    for qid in set(re.findall(r'name="ans:([^"]+)"', page)):
        answers[f"ans:{qid}"] = {"units": "1", "currency": "USD"}[qid]
    if len(answers) > 1:
        assert client.post(check + "/answers", data=answers).status_code == 302
    saved = client.post(check + "/analyse", data={"csrf": env.csrf(client)})
    assert saved.status_code == 302 and "/financials/balance/" in saved.headers["Location"]
    report = text(client.get(saved.headers["Location"]))
    for expected in ("USD 170,000.00", "USD 80,000.00", "USD 90,000.00", "USD 75,000.00", "Balanced"):
        assert expected in report


def test_a_figure_the_ai_invents_is_dropped_and_the_banner_says_so(tmp_path):
    invented = [{"label": "Sales", "period_or_date": "FY2024", "amount_text": "95,000", "page": 1, "line": 4}]
    env = FinEnv(tmp_path, model=PdfModel(["FY2023", "FY2024"], extra=invented))
    client = env.signed_in("alice@test.co")
    check = start(env, client, make_pdf([PNL_LINES])).headers["Location"]
    read(env, client, check)
    page = text(client.get(check))
    assert "1 figure the AI proposed could not be confirmed" in page and "95,000" not in page


def test_when_nothing_can_be_confirmed_nothing_is_used(tmp_path):
    nothing = PdfModel(["FY2023", "FY2024"])
    nothing.generate_json = lambda *a, **k: json.dumps({"document_kind": "profit_and_loss", "rows": [
        {"label": "Sales", "period_or_date": "FY2024", "amount_text": "1", "page": 1, "line": 4}]})
    env = FinEnv(tmp_path, model=nothing)
    client = env.signed_in("alice@test.co")
    check = start(env, client, make_pdf([PNL_LINES])).headers["Location"]
    response = read(env, client, check)
    assert response.status_code == 422 and "nothing was used" in text(response)
    assert "Check what will be sent" in text(client.get(check))        # still a PDF awaiting a read, not half converted


def test_a_scanned_pdf_is_explained(tmp_path):
    env = FinEnv(tmp_path, model=PdfModel(["FY2024"]))
    client = env.signed_in("alice@test.co")
    scanned = start(env, client, make_pdf([["x"]]))
    assert scanned.status_code == 400 and "scan" in text(scanned) and "What you can do" in text(scanned)


def test_an_ai_off_server_says_so_instead_of_a_dead_button(tmp_path):
    env = FinEnv(tmp_path, model=PdfModel(["FY2024"]), extra_env={"GROQ_API_KEY": ""})
    client = env.signed_in("alice@test.co")
    check = start(env, client, make_pdf([PNL_LINES])).headers["Location"]
    assert "AI reading is switched off" in text(client.get(check))


def test_pdf_reading_is_private(pnl_env):
    env, model = pnl_env
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    check = start(env, alice, make_pdf([PNL_LINES])).headers["Location"]
    assert read(env, bob, check).status_code == 404 and bob.get(check).status_code == 404 and model.calls == []
    assert env.app.test_client().post(check + "/pdf-read", data={"ai_consent": "1"}).status_code in (302, 400, 403)
    assert model.calls == []
