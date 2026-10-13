"""G3 on the check pages: opt-in, one request per click, answered from a fact sheet, private to the owner."""
import io
import json

import pytest
from test_financial_upload_web import FinEnv, text

SALES = b"Order #,Order Date,Customer,SKU,Quantity,Unit Cost\nA1,2024-01-05,Jane Roe,X1,2,4.50\nA2,2024-01-06,Bob Moe,X2,1,3.25\n"
REPLY = json.dumps({"explanation": "No column is matched as the amount of each sale yet.", "next_step": "match_columns"})


class HelpModel:
    def __init__(self, reply=REPLY):
        self.reply, self.calls, self.usage = reply, [], {"prompt_tokens": 500, "completion_tokens": 60}

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        return self.reply


def start(env, client, data=SALES, name="orders.csv"):
    form = {"csrf": env.csrf(client), "unit_scale": "1", "return_to": "dashboard", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def ask(env, client, check, consent=True, question="What now?"):
    fields = {"csrf": env.csrf(client), "question": question}
    if consent:
        fields["ai_consent"] = "1"
    return client.post(check + "/help", data=fields)


def test_one_click_is_one_request_and_the_answer_survives_a_refresh(tmp_path):
    model = HelpModel()
    env = FinEnv(tmp_path, model=model)
    client = env.signed_in("alice@test.co")
    check = start(env, client)
    response = ask(env, client, check)
    assert response.status_code == 302 and response.headers["Location"].endswith("#upload-help")
    page = text(client.get(check))
    assert "AI-generated" in page and "No column is matched as the amount" in page and "Use the table" in page
    client.get(check), client.get(check)                                   # refreshing never calls the model
    assert len(model.calls) == 1 and len(env.ledger_rows()) == 1


def test_the_model_never_sees_a_cell_value_or_the_file(tmp_path):
    model = HelpModel()
    env = FinEnv(tmp_path, model=model)
    client = env.signed_in("alice@test.co")
    ask(env, client, start(env, client))
    sent = model.calls[0]
    assert "Order Date" in sent and "Unit Cost" in sent                      # headings the owner already sees
    for secret in ("Jane Roe", "Bob Moe", "4.50", "3.25", "2024-01-05", "X1"):
        assert secret not in sent


def test_without_the_consent_tick_nothing_is_sent(tmp_path):
    model = HelpModel()
    env = FinEnv(tmp_path, model=model)
    client = env.signed_in("alice@test.co")
    response = ask(env, client, start(env, client), consent=False)
    assert response.status_code == 400 and "Tick the box" in text(response)
    assert model.calls == [] and env.ledger_rows() == []


def test_the_profit_and_loss_page_gets_help_too(tmp_path):
    model = HelpModel(json.dumps({"explanation": "Answer the open question first.", "next_step": "answer_questions"}))
    env = FinEnv(tmp_path, model=model)
    client = env.signed_in("alice@test.co")
    pl = b"Line item,2024,2025\nSales,100,120\nCosts,60,70\n"
    check = start(env, client, pl, "pl.csv")
    assert ask(env, client, check).status_code == 302
    assert "Answer the open question first." in text(client.get(check)) and len(model.calls) == 1


def test_help_is_private_and_needs_sign_in(tmp_path):
    model = HelpModel()
    env = FinEnv(tmp_path, model=model)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    check = start(env, alice)
    assert ask(env, bob, check).status_code == 404 and model.calls == []
    assert env.app.test_client().post(check + "/help", data={"question": "x"}).status_code in (302, 400, 403)
    assert model.calls == []


def test_when_ai_is_switched_off_the_page_says_so_instead_of_a_dead_button(tmp_path):
    env = FinEnv(tmp_path, model=HelpModel(), extra_env={"GROQ_API_KEY": ""})
    client = env.signed_in("alice@test.co")
    page = text(client.get(start(env, client)))
    assert "AI help is switched off" in page and 'name="ai_consent"' not in page.split('id="upload-help"')[1].split("</section>")[0]
