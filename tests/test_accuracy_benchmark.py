"""Accuracy benchmark (milestone 2026-10-13): every case in ``accuracy_cases`` goes through the real routes (upload -> check ->
owner's answers -> save -> reopen), and each saved figure is compared with its hand-worked key, then looked for on the page the
owner sees. A second test carries one report on through a restart and the report chat.

MOCKED: fake Supabase, a scripted chat model, temporary databases. No provider or network is reached.
Set GAMBIT_ACCURACY_REPORT=<folder> to write results.json and results.md there (``scripts/accuracy_benchmark.py`` does).
Set GAMBIT_ACCURACY_AUTO=1 (``scripts/accuracy_benchmark.py --auto``) to run every case with zero-input auto-save on: a file
that reads with nothing left to ask goes straight to its report, and must give the same keyed figures."""

from __future__ import annotations

import calendar
import html as htmllib
import io
import json
import os
import re
from dataclasses import replace
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

import pytest
from accuracy_cases import CASES, Case
from chat_support import ScriptedChatModel, reply
from test_financial_upload_web import FinEnv, text

from gambit.balance_store import BalanceStore
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository
from gambit.documents_store import DocumentStore
from gambit.insights.sales_overview import build_overview
from gambit.sales_store.store import SalesStore

OWNER = "owner@accuracy.test"
RESULTS: list[dict] = []
AUTO = os.environ.get("GAMBIT_ACCURACY_AUTO") == "1"
EXTRA_ENV = {"GAMBIT_AUTO_SAVE": "on"} if AUTO else None


# ---------------------------------------------------------------- driving the real routes


def fieldsets(page: str) -> list[dict]:
    """Each question on a check page: id, words, whether it is required and still open, and its options."""
    if '/answers">' not in page:
        return []
    form = page.split('/answers">', 1)[1].split("</form>", 1)[0]
    found = []
    for part in form.split("<fieldset")[1:]:
        head = part.split(">", 1)[0]
        legend = re.sub(r"<[^>]+>|\s+", " ", (re.search(r"<legend[^>]*>(.*?)</legend>", part, re.S) or [None, ""])[1]).strip()
        options = re.findall(r'name="ans:([^"]+)" value="([^"]*)"', part)
        found.append({"id": htmllib.unescape(options[0][0]) if options else "", "text": htmllib.unescape(legend),
                      "open": "(required)" in part and "is-answered" not in head and 'id="check-units"' not in head,
                      "options": [htmllib.unescape(v) for _, v in options]})
    return found


def run_case(env: FinEnv, client, case: Case) -> dict:
    """Carry one case as far as Solwise lets it go. Returns what happened, in plain data."""
    data = case.data
    if data.startswith(b"XLSX:"):  # the same rows as a real Excel workbook
        from accuracy_cases import PL_N1
        from xlsx_support import csv_rows_to_xlsx
        data = csv_rows_to_xlsx({"PL_N1": PL_N1}[data[5:].decode()])
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "unit_scale": case.units,
            "file": (io.BytesIO(data), case.name)}
    up = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    if up.status_code != 302:
        return {"outcome": "refused", "status": up.status_code, "why": _words(text(up))[:300]}
    check = up.headers["Location"]
    if "/financials/check/" not in check:   # auto-save: read with nothing left to ask, saved and opened straight away
        return {"outcome": "saved", "answered": [], "location": check.split("?")[0], "direct": True}
    if case.columns:  # the owner matches each column on the sales check page
        client.post(check + "/columns", data={"csrf": env.csrf(client), "header_row": "1",
                                              **{f"col_{i}": f for i, f in enumerate(case.columns)}})
    asked: list[str] = []
    for _ in range(4):
        open_now = [q for q in fieldsets(text(client.get(check))) if q["open"]]
        if not open_now:
            break
        unanswered = [q for q in open_now if q["id"] not in case.answers]
        if unanswered:
            return {"outcome": "asks", "questions": [f"{q['id']}: {q['text']} {q['options']}" for q in unanswered]}
        client.post(check + "/answers", data={"csrf": env.csrf(client), **{f"ans:{q['id']}": case.answers[q["id"]] for q in open_now}})
        asked += [q["id"] for q in open_now]
    saved = client.post(check + "/analyse", data={"csrf": env.csrf(client)})
    if saved.status_code != 302:
        return {"outcome": "blocked", "status": saved.status_code, "answered": asked, "why": _must_fix(text(saved))}
    return {"outcome": "saved", "answered": asked, "location": saved.headers["Location"].split("?")[0]}


def _words(html: str) -> str:
    main = html.split("<main", 1)[-1]
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", main, flags=re.S))).strip()


def _must_fix(html: str) -> str:
    words = _words(html)
    for marker in ("Must fix", "Before saving", "cannot be saved", "does not balance", "different currency"):
        if marker in words:
            i = words.index(marker)
            return words[max(0, i - 80):i + 320]
    return words[:300]


# ---------------------------------------------------------------- reading what was saved


def _period(label: str) -> str:
    if ">" in label:  # a change between two periods: "2024>2025"
        before, after = label.split(">")
        return f"{_period(before)}:{_period(after)}"
    if re.fullmatch(r"\d{4}", label):
        return f"P{label}-01-01_{label}-12-31"
    if m := re.fullmatch(r"(\d{4})-Q([1-4])", label):
        y, q = int(m.group(1)), int(m.group(2))
        end = 3 * q
        return f"P{y}-{end - 2:02d}-01_{y}-{end:02d}-{calendar.monthrange(y, end)[1]:02d}"
    y, mo = map(int, label.split("-"))
    return f"P{y}-{mo:02d}-01_{y}-{mo:02d}-{calendar.monthrange(y, mo)[1]:02d}"


def _same(actual: object, key: str) -> bool:
    a, k = Decimal(str(actual)), Decimal(key)
    if k.as_tuple().exponent == -4:  # a ratio: compare at 4 places, half-even
        return a.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN) == k
    return a == k


def _money(value: str) -> str:
    v = Decimal(value)
    return f"{'-' if v < 0 else ''}${abs(v):,.2f}"


def check_pl(env: FinEnv, client, case: Case, location: str) -> list[str]:
    report_id = location.rsplit("/", 1)[1]
    report = BooksService(SQLiteBooksRepository(env.tmp_path / "books.db")).get_report("id-" + OWNER, report_id)
    metrics = {m["id"]: m for m in report["metrics"]}
    page = _words(text(client.get(location)))
    problems = []
    for key, expected in case.key.items():
        name, period, *subject = key
        if name == "__none__":  # no metric of this kind may exist at all
            found = [m for m in metrics if m.startswith(period + ".") and metrics[m].get("value") is not None]
            if found:
                problems.append(f"{found[0]} exists ({metrics[found[0]]['value']}) but must not")
            continue
        wanted = f"{name}.v1:{_period(period)}" + (f":{subject[0]}" if subject else "")
        metric = metrics.get(wanted)
        if expected is None:
            if metric is not None and metric.get("value") is not None:
                problems.append(f"{wanted} exists ({metric['value']}) but must be unknown")
            continue
        if metric is None or metric.get("value") is None:
            problems.append(f"{wanted} missing (key {expected})")
        elif not _same(metric["value"], expected):
            problems.append(f"{wanted} = {metric['value']}, key {expected}")
        elif Decimal(expected).as_tuple().exponent == -2 and name in ("net_revenue", "gross_profit", "net_profit") \
                and _money(expected) not in page:
            problems.append(f"{wanted} correct in storage but {_money(expected)} not on the report page")
    return problems


def check_sales(env: FinEnv, client, case: Case, location: str) -> list[str]:
    store = SalesStore(os.environ["GAMBIT_SALES_DB_PATH"])
    upload = store.list_uploads("id-" + OWNER)[0]
    overview = build_overview(upload, store.lines("id-" + OWNER, upload.upload_id))
    have = {f.figure_id: f.value for f in overview.totals}
    have.update({f"month:{m.label}": m.amount for m in overview.by_month})
    if overview.repeat_customers is not None:
        have["repeat_customers"] = overview.repeat_customers.value
    problems = []
    for key, expected in case.key.items():
        if key not in have:
            problems.append(f"{key} missing (key {expected}); have {sorted(have)}")
        elif not _same(have[key], expected):
            problems.append(f"{key} = {have[key]}, key {expected}")
    return problems


def _dig(data: object, path: str) -> object:
    for part in path.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data


def check_balance(env: FinEnv, client, case: Case, location: str) -> list[str]:
    store = BalanceStore(os.environ["GAMBIT_BALANCE_DB_PATH"])
    report = store.get("id-" + OWNER, location.rsplit("/", 1)[1])["report"]
    date = report["dates"][0]
    problems = []
    for key, expected in case.key.items():
        if key == "balance_check":
            if date.get("balance_check") != expected:
                problems.append(f"balance_check = {date.get('balance_check')}, key {expected}")
        elif key.startswith("metric:"):
            name = key.split(":", 1)[1]
            metric = (date.get("metrics") or {}).get(name)
            if metric is None or metric.get("status") != "ok":
                problems.append(f"{name} missing or not ok; metrics are {sorted(date.get('metrics') or {})}")
            elif not _same(metric.get("value"), expected):
                problems.append(f"{name} = {metric.get('value')}, key {expected}")
        elif key == "page_lacks":
            page = _words(text(client.get(location)))
            problems += [f"the report says {w!r} about a date that does not balance" for w in expected if w in page]
        elif key == "issue_mentions":
            blob = json.dumps(report)
            if expected not in blob.replace(",", ""):
                problems.append(f"the wrong printed total {expected} is not reported anywhere")
    return problems


def check_document(env: FinEnv, client, case: Case, location: str) -> list[str]:
    store = DocumentStore(os.environ["GAMBIT_DOCUMENTS_DB_PATH"])
    analysis = store.get("id-" + OWNER, location.rsplit("/", 1)[1])["report"]["analysis"]
    problems = []
    for key, expected in case.key.items():
        if case.kind == "cashflow" and key == "flags":
            if analysis.get("flags"):
                problems.append(f"flags raised on a clean file: {[f['code'] for f in analysis['flags']]}")
        elif key.startswith("flag:"):
            code = key.split(":", 1)[1]
            if not any(f.get("code") == code and f.get("period") == expected for f in analysis.get("flags", [])):
                problems.append(f"no {code} flag for {expected}; flags {[(f.get('code'), f.get('period')) for f in analysis.get('flags', [])]}")
        elif key.startswith("rep:"):
            rep, field = key[4:].split(".", 1)
            row = next((r for r in analysis.get("reps", []) if r.get("rep") == rep), None)
            if row is None:
                problems.append(f"rep {rep} missing")
            elif field.startswith("flag"):
                if expected not in [f["code"] for f in row.get("flags", [])]:
                    problems.append(f"{rep}: no {expected} flag; flags {[f['code'] for f in row.get('flags', [])]}")
            elif row.get(field) is None or not _same(row[field], expected):
                problems.append(f"{rep}.{field} = {row.get(field)}, key {expected}")
        else:
            value = _dig(analysis, key)
            if value is None or not _same(value, expected):
                problems.append(f"{key} = {value}, key {expected}")
    return problems


CHECKS = {"pl": check_pl, "sales": check_sales, "balance": check_balance, "cashflow": check_document,
          "pipeline": check_document, "targets": check_document}


# ---------------------------------------------------------------- the benchmark


@pytest.fixture(scope="module", autouse=True)
def write_results():
    yield
    folder = os.environ.get("GAMBIT_ACCURACY_REPORT")
    if not folder or not RESULTS:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "results.json").write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")
    lines = ["| Case | Kind | Purpose | Expected | Actual | Result | Detail |", "|---|---|---|---|---|---|---|"]
    for r in RESULTS:
        detail = "; ".join(r["problems"]) or r.get("note", "")
        lines.append(f"| {r['id']} | {r['kind']} | {r['purpose']} | {r['expect']} | {r['outcome']} | {'PASS' if r['pass'] else 'FAIL'} | {detail.replace('|', '/')} |")
    (Path(folder) / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_accuracy_case(tmp_path, case):
    if AUTO and case.id == "S-A1":
        # Explicit default: month first. Hand key is 6 + 7 + 32 = 45 across March, May and August.
        case = replace(case, expect="saved", key={"net_sales": "45.00", "month:2025-03": "6.00",
                                                 "month:2025-05": "7.00", "month:2025-08": "32.00"})
    env = FinEnv(tmp_path, extra_env=EXTRA_ENV)
    client = env.signed_in(OWNER)
    got = run_case(env, client, case)
    problems: list[str] = []
    if got["outcome"] != case.expect:
        problems.append(f"expected {case.expect}, got {got['outcome']}: {got.get('why') or got.get('questions') or got.get('location')}")
    elif case.expect == "asks" and not any(w in " ".join(got["questions"]).casefold() for w in case.must_ask):
        problems.append(f"asked {got['questions']}, not about {case.must_ask}")
    elif case.expect == "saved":
        problems = CHECKS[case.kind](env, client, case, got["location"])
    if AUTO and case.id == "S-A1" and got["outcome"] == "saved":
        from gambit.assumptions import from_json
        from gambit.sources_store import SourceStore
        source = SourceStore(os.environ["GAMBIT_SOURCES_DB_PATH"]).get("id-" + OWNER, "sales", got["location"].rsplit("/", 1)[1])
        if source is None or not any(a.id == "date_order" and a.value == "MDY" and a.confirm
                                     for a in from_json(source.assumptions_json)):
            problems.append("ambiguous dates must record the month-first default with a confirmation card")
        if "1 thing to confirm" not in text(client.get(got["location"])):
            problems.append("the saved report has no confirmation card")
    RESULTS.append({"id": case.id, "kind": case.kind, "purpose": case.purpose, "expect": case.expect, "outcome": got["outcome"],
                    "pass": not problems, "problems": problems, "note": case.note,
                    "figures_checked": len(case.key) if got["outcome"] == "saved" else 0,
                    **({"direct": bool(got.get("direct"))} if AUTO else {})})
    assert not problems, problems


def test_one_report_survives_a_restart_and_the_chat_keeps_figures_bound_to_their_meaning(tmp_path):
    """End to end on PL-N1: save, restart the server, reopen, ask. The scripted model writes one true sentence and one that
    puts the true net profit beside the wrong metric: the page shows the first and says one sentence was removed."""
    case = next(c for c in CASES if c.id == "PL-N1")

    def answer(payload):
        def find(label, period):
            return next(m["r"] for m in payload["metrics"] if m["l"] == label and m["p"] == period)
        nr, np_ = find("Net revenue", "2025"), find("Net profit", "2025")
        return reply(answer=[("Net revenue was $242,500.00 in 2025.", "fact", [nr]),
                             ("Gross profit was $46,849.51 in 2025.", "fact", [np_])])

    model = ScriptedChatModel(answer)
    env = FinEnv(tmp_path, model=model, extra_env=EXTRA_ENV)
    client = env.signed_in(OWNER)
    got = run_case(env, client, case)
    assert got["outcome"] == "saved"
    env.restart()
    client = env.signed_in(OWNER)
    assert check_pl(env, client, case, got["location"]) == []          # reopened after a restart: same figures, same page
    report_id = got["location"].rsplit("/", 1)[1]
    client.post(f"/financials/reports/{report_id}/chat",
                data={"csrf": env.csrf(client), "question": "What was net profit in 2025?", "ai_consent": "1"})
    assert len(model.calls) == 1
    panel = _words(text(client.get(got["location"])).split('id="chat"', 1)[1].split("</section>", 1)[0])
    assert "Net revenue was $242,500.00 in 2025." in panel
    assert "Gross profit was $46,849.51" not in panel and "1 sentence removed" in panel


# ---------------------------------------------------------------- PDF: the AI proposes, the code verifies (label <-> amount)

PDF_LINES = ["Fictional Harbor Cafe (synthetic)", "Profit and Loss", "Account 2024 2025", "Sales 100,000 90,000",
             "Refunds 0 0", "Cost of goods sold 40,000 45,000", "Payroll 20,000 30,000", "Interest received 0 0",
             "Interest paid 0 0", "Tax 0 0"]
# Hand key, 2025: net revenue 90,000 - 0; gross profit 90,000 - 45,000 = 45,000; operating profit 45,000 - 30,000 = 15,000.
PDF_KEY = {("gross_profit", "2025"): "45000.00", ("operating_expenses", "2025"): "30000.00",
           ("operating_profit", "2025"): "15000.00"}
# A figure the code could not confirm is dropped, so what rests on it is unknown (and the banner says so), never wrong.
PDF_KEY_DROPPED = {("gross_profit", "2025"): "45000.00", ("operating_expenses", "2025"): None, ("operating_profit", "2025"): None}


class PdfReader:
    """Reads the numbered prompt like a careful model, then makes one planted mistake: ``line`` cites Payroll's 2025 amount
    on the line above (45,000 from Cost of goods sold), ``period`` puts Payroll's 2024 amount under 2025."""

    PLACE = re.compile(r"^p(\d+):l(\d+) (.*)$")

    def __init__(self, mistake=None):
        self.mistake, self.calls, self.usage = mistake, [], {"prompt_tokens": 1500, "completion_tokens": 400}

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        rows = []
        for entry in prompt.splitlines():
            match = self.PLACE.match(entry)
            if not match:
                continue
            page, line, body = int(match.group(1)), int(match.group(2)), match.group(3)
            tokens = body.split(" ")
            if len(tokens) < 3 or not all(re.fullmatch(r"[\d,]+", t) for t in tokens[-2:]) or tokens[0] == "Account":
                continue
            label, a24, a25 = " ".join(tokens[:-2]), tokens[-2], tokens[-1]
            if label == "Payroll" and self.mistake == "line":
                a25 = "45,000"
            if label == "Payroll" and self.mistake == "period":
                a24, a25 = a25, a24
            rows += [{"label": label, "period_or_date": "2024", "amount_text": a24, "page": page, "line": line},
                     {"label": label, "period_or_date": "2025", "amount_text": a25, "page": page, "line": line}]
        return json.dumps({"document_kind": "profit_and_loss", "rows": rows})


@pytest.mark.parametrize("mistake", [None, "line", "period"])
def test_pdf_case(tmp_path, mistake):
    from pdf_support import make_pdf
    model = PdfReader(mistake)
    env = FinEnv(tmp_path, model=model, extra_env=EXTRA_ENV)
    client = env.signed_in(OWNER)
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(make_pdf([PDF_LINES])), "pnl.pdf")}
    check = client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    client.post(check + "/pdf-read", data={"csrf": env.csrf(client), "ai_consent": "1"})
    page = text(client.get(check))
    answers = {q["id"]: ("1" if q["id"] == "units" else "yes" if q["id"].startswith("periods") else q["options"][0])
               for q in fieldsets(page) if q["open"]}
    client.post(check + "/answers", data={"csrf": env.csrf(client), "unit_scale": "1", **{f"ans:{k}": v for k, v in answers.items()}})
    saved = client.post(check + "/analyse", data={"csrf": env.csrf(client)})
    case = Case(f"PDF-{mistake or 'clean'}", "pl", "planted" if mistake else "normal", "pnl.pdf", b"", "saved",
                PDF_KEY_DROPPED if mistake else PDF_KEY)
    if mistake and "could not be confirmed" not in page:
        problems_before = ["the check page does not say a proposed figure could not be confirmed"]
    else:
        problems_before = []
    if saved.status_code != 302:
        problems = [f"not saved: {_must_fix(text(saved))[:200]}"]
        outcome = "blocked"
    else:
        problems, outcome = problems_before + check_pl(env, client, case, saved.headers["Location"].split("?")[0]), "saved"
    RESULTS.append({"id": case.id, "kind": "pdf", "purpose": case.purpose, "expect": "saved (key) or asks", "outcome": outcome,
                    "pass": not problems, "problems": problems, "note": {"line": "AI cites an amount from another line",
                    "period": "AI swaps the two years on one line"}.get(mistake, "clean read"), "figures_checked": len(PDF_KEY)})
    assert not problems, problems
