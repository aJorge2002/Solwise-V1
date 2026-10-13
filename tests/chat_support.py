"""Helpers for the report chat tests (D4): the owner fixtures' saved reports and a scripted fake model.

The saved reports are built once per test session through the real routes (``FinEnv``: temp databases, fake sign-in,
fake AI that is never called), with the same answers as ``test_v1_owner_files_end_to_end.PL_FILES``. Nothing here
reaches a network or a real provider."""

from __future__ import annotations

import atexit
import copy
import json
import shutil
import tempfile
from pathlib import Path

from test_financial_upload_web import FinEnv
from test_v1_owner_files_end_to_end import PL_FILES, answer_all, held_upload

from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository

UK = "uk_mgmt_accounts.xlsx"
COFFEE = "coffee_monthly_pl.csv"
_FIXTURE_EMAIL = "fixture-owner@test.co"
_CACHE: dict[str, dict[str, object]] = {}


def upload_owner_file(env: FinEnv, client, name: str) -> str:
    """Carry one owner fixture through upload -> check -> answers -> analyse; return the saved report id."""
    url = held_upload(env, client, name)
    answer_all(env, client, url, PL_FILES[name])
    done = client.post(url + "/analyse", data={"csrf": env.csrf(client)})
    return env.report_id(done)


def owner_report(name: str) -> dict[str, object]:
    """The saved report dict for an owner fixture (a fresh copy each call; built once per session)."""
    if name not in _CACHE:
        folder = Path(tempfile.mkdtemp(prefix="solwise-chat-fixture-"))
        atexit.register(shutil.rmtree, folder, True)
        env = FinEnv(folder)
        client = env.signed_in(_FIXTURE_EMAIL)
        report_id = upload_owner_file(env, client, name)
        service = BooksService(SQLiteBooksRepository(folder / "books.db"))
        _CACHE[name] = service.get_report("id-" + _FIXTURE_EMAIL, report_id)  # type: ignore[assignment]
    return copy.deepcopy(_CACHE[name])


def entry(payload: dict, label: str, period: str, subject: str | None = None) -> dict:
    """The metric entry with this label, period (owner words) and expense group, from a chat payload."""
    for item in payload["metrics"]:
        if item["l"] == label and item["p"] == period and item.get("s") == subject:
            return item
    raise KeyError((label, period, subject))


def ref(payload: dict, label: str, period: str, subject: str | None = None) -> str:
    return entry(payload, label, period, subject)["r"]


def pattern_ref(payload: dict, contains: str) -> str:
    return next(p["r"] for p in payload["patterns"] if contains in p["t"])


class ScriptedChatModel:
    """Stands in for GroqClient in the chat: records every call (system, prompt, schema, max tokens) and answers with
    ``reply(payload)`` (a dict or text), or raises ``error``. Reports token usage like the real client."""

    def __init__(self, reply=None, *, error: Exception | None = None, usage=None):
        self.reply = reply
        self.error = error
        self.usage = None
        self._usage = usage if usage is not None else {"prompt_tokens": 2100, "completion_tokens": 600, "total_tokens": 2700}
        self.calls: list[dict[str, object]] = []

    def generate_json(self, system_instruction, prompt, *, schema=None, schema_name="x", max_completion_tokens=None):
        self.calls.append({"system": system_instruction, "prompt": prompt, "schema": schema, "name": schema_name,
                           "max": max_completion_tokens})
        self.usage = None
        if self.error:
            raise self.error
        self.usage = self._usage
        reply = self.reply(json.loads(prompt)) if callable(self.reply) else self.reply
        return reply if isinstance(reply, str) else json.dumps(reply)

    def payload(self, index: int = -1) -> dict:
        return json.loads(self.calls[index]["prompt"])  # type: ignore[arg-type]


def reply(status: str = "answered", answer=(), uncertain=(), next_step=None) -> dict:
    """A model reply in the chat schema."""
    return {
        "status": status,
        "answer": [{"text": t, "kind": k, "cites": list(c)} for t, k, c in answer],
        "uncertain": [{"text": t, "cites": list(c)} for t, c in uncertain],
        "next_step": next_step or {"kind": "none", "question": "", "upload": "none"},
    }


def uk_margin_reply(payload: dict) -> dict:
    """A well-behaved answer to "Why did gross margin fall in August 2026?" on the UK fixture."""
    fell = pattern_ref(payload, "Gross margin fell from 39.05% to 32.47%")
    july, august = ref(payload, "Gross margin", "July 2026"), ref(payload, "Gross margin", "August 2026")
    stock = ref(payload, "Expense category change", "August 2026", "Stock write-offs (cogs)")
    return reply(answer=[
        ("Gross margin fell from 39.05% in July 2026 to 32.47% in August 2026, 6.58 percentage points.", "fact",
         [fell, july, august]),
        ("Stock write-offs went up by £11,850.00 in August 2026, which may be a one-off.", "reason", [stock]),
    ], uncertain=[("The file does not say what was written off or why.", [])],
        next_step={"kind": "upload", "question": "", "upload": "sales_detail"})
