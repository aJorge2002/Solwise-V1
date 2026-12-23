"""Boundary probes (2026-10-13): push Solwise past its comfortable cases. Run: python scripts/boundary_probes.py. Offline: synthetic files, fake sign-in, scripted
model, temporary databases. Prints one line per probe: what Solwise did, and the hand-key check where one applies."""
import io
import json
import os
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # this checkout (it pointed at the old Solwise V3 folder until 2026-12-22)
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]
os.environ.pop("GAMBIT_AUTH_ENABLED", None)
BASE = Path(tempfile.mkdtemp(prefix="solwise-boundary-"))
for k in ("AI", "BOOKS", "SALES", "SESSIONS", "CHAT", "BALANCE", "DOCUMENTS", "SOURCES"):
    os.environ[f"GAMBIT_{k}_DB_PATH"] = str(BASE / f"{k.lower()}.db")

import test_accuracy_benchmark as tb  # noqa: E402
from chat_support import ScriptedChatModel, reply  # noqa: E402
from test_financial_upload_web import FinEnv, text  # noqa: E402

from gambit.books_store.service import BooksService  # noqa: E402
from gambit.books_store.sqlite_repository import SQLiteBooksRepository  # noqa: E402
from gambit.insights.sales_overview import build_overview  # noqa: E402
from gambit.sales_store.store import SalesStore  # noqa: E402

LONG = "period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis"
OWNER = tb.OWNER
n = 0


def env_for(model=None):
    global n
    n += 1
    folder = BASE / f"e{n}"
    folder.mkdir()
    return FinEnv(folder, model=model)


def drive(name, data, *, answers=None, columns=(), units="1", auto=True, model=None):
    """Upload; answer open questions with the given answers, else (auto) the first option; save. Returns (env, client, info)."""
    env = env_for(model)
    client = env.signed_in(OWNER)
    t0 = time.perf_counter()
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "unit_scale": units,
            "file": (io.BytesIO(data), name)}
    up = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    if up.status_code != 302:
        return env, client, {"outcome": "refused", "why": tb._words(text(up))[:260], "secs": time.perf_counter() - t0}
    check = up.headers["Location"]
    if columns:
        client.post(check + "/columns", data={"csrf": env.csrf(client), "header_row": "1",
                                              **{f"col_{i}": f for i, f in enumerate(columns)}})
    asked = []
    for _ in range(5):
        open_now = [q for q in tb.fieldsets(text(client.get(check))) if q["open"]]
        if not open_now:
            break
        chosen = {}
        for q in open_now:
            if answers and q["id"] in answers:
                chosen[q["id"]] = answers[q["id"]]
            elif auto and q["options"]:
                chosen[q["id"]] = q["options"][0]
            asked.append(f"{q['text'][:70]} -> {chosen.get(q['id'], '?')}")
        if not chosen:
            return env, client, {"outcome": "asks (free text)", "asked": asked}
        client.post(check + "/answers", data={"csrf": env.csrf(client), **{f"ans:{k}": v for k, v in chosen.items()}})
    saved = client.post(check + "/analyse", data={"csrf": env.csrf(client)})
    info = {"asked": asked, "secs": round(time.perf_counter() - t0, 2)}
    if saved.status_code != 302:
        return env, client, {**info, "outcome": "blocked", "why": tb._must_fix(text(saved))[:300]}
    return env, client, {**info, "outcome": "saved", "location": saved.headers["Location"].split("?")[0]}


def metrics(env, location):
    report = BooksService(SQLiteBooksRepository(env.tmp_path / "books.db")).get_report("id-" + OWNER, location.rsplit("/", 1)[1])
    return {m["id"]: m["value"] for m in report["metrics"]}, report


def show(label, info, extra=""):
    print(f"\n## {label}\n  outcome: {info['outcome']}  ({info.get('secs', '-')} s)")
    for a in info.get("asked", [])[:8]:
        print("  asked:", a)
    if info.get("why"):
        print("  why:", info["why"])
    if extra:
        print("  " + extra)


# ---------------------------------------------------------------- P1 scale: 36 months x 36 lines (1,296 rows)
rows = [LONG]
for i in range(36):
    y, m = 2025 + i // 12, i % 12 + 1
    import calendar
    s, e = f"{y}-{m:02d}-01", f"{y}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"
    rows.append(f"{s},{e},Sales,Revenue,Sales,{10000 + i * 100}.00,USD,1,detail,accrual")
    for acct, cat in (("Refunds", "Refunds and returns"), ("Other income", "Other income"), ("Other expenses", "Other expenses"), ("Tax", "Tax")):
        rows.append(f"{s},{e},{acct},{cat},{acct},0.00,USD,1,detail,accrual")
    rows.append(f"{s},{e},Materials,Cost of goods sold,Materials,3000.00,USD,1,detail,accrual")
    for j in range(30):
        rows.append(f"{s},{e},Cost line {j},Operating expenses,Cost line {j},100.00,USD,1,detail,accrual")
env, client, info = drive("big_pl.csv", ("\n".join(rows) + "\n").encode())
extra = ""
if info["outcome"] == "saved":
    ms, _ = metrics(env, info["location"])
    got = ms.get("net_profit.v1:P2027-12-01_2027-12-31")
    extra = f"Dec 2027 net profit {got} (key {10000 + 35 * 100 - 3000 - 3000}.00); metrics stored: {len(ms)}"
show("P1 36 monthly periods x 36 lines (1,296 rows)", info, extra)

# ---------------------------------------------------------------- P2 over the row limit
over = [LONG] + [f"2025-01-01,2025-12-31,Line {i},Operating expenses,Line {i},1.00,USD,1,detail,accrual" for i in range(5001)]
env, client, info = drive("too_many.csv", ("\n".join(over) + "\n").encode())
show("P2 5,001-row profit and loss", info)

# ---------------------------------------------------------------- P3 a 20,000-row sales export
lines = ["Date,Item,Qty,Gross,Discount,Net,Customer,Type"]
total = Decimal(0)
for i in range(20000):
    amt = Decimal(3 + i % 7) + Decimal(i % 100) / 100
    total += amt
    lines.append(f"2025-{1 + i % 12:02d}-{1 + i % 28:02d},Item {i % 40},1,{amt},0.00,{amt},Customer {i % 900},Sale")
env, client, info = drive("big_sales.csv", ("\n".join(lines) + "\n").encode(), answers={"kind": "detail"},
                          columns=("sale_date", "item", "quantity", "gross_amount", "discount", "amount", "customer_name", "status"))
extra = ""
if info["outcome"] == "saved":
    st = SalesStore(os.environ["GAMBIT_SALES_DB_PATH"])
    up = [u for u in st.list_uploads("id-" + OWNER)][0]
    ov = build_overview(up, st.lines("id-" + OWNER, up.upload_id))
    net = next(f.value for f in ov.totals if f.figure_id == "net_sales")
    extra = f"net sales {net} (key {total}); repeat customers {ov.repeat_customers.value if ov.repeat_customers else None} (key 900)"
show("P3 20,000-row sales export", info, extra)

# ---------------------------------------------------------------- P4 budget beside actual
budget = b"Fictional Harbor Cafe (synthetic)\nProfit and Loss\n\nAccount,Actual 2025,Budget 2025\nSales,100000,120000\nCost of goods sold,40000,45000\nPayroll,30000,30000\n"
env, client, info = drive("budget_vs_actual.csv", budget)
extra = ""
if info["outcome"] == "saved":
    ms, rep = metrics(env, info["location"])
    extra = f"periods saved: {[p['label'] for p in rep['reporting_periods']]}; net revenue values {[v for k, v in ms.items() if k.startswith('net_revenue.')]}"
show("P4 Actual and Budget columns in one file", info, extra)

# ---------------------------------------------------------------- P5 monthly plus year-to-date column
ytd = b"Fictional Harbor Cafe (synthetic)\nProfit and Loss\n\n,Jan 2026,Feb 2026,YTD 2026\nSales,10000,12000,22000\nCost of goods sold,4000,5000,9000\nRent,2000,2000,4000\nNet Income,4000,5000,9000\n"
env, client, info = drive("ytd.csv", ytd)
extra = ""
if info["outcome"] == "saved":
    ms, rep = metrics(env, info["location"])
    extra = f"periods saved: {[p['label'] for p in rep['reporting_periods']]}"
show("P5 monthly columns plus a YTD column", info, extra)

# ---------------------------------------------------------------- P6 expenses written as negative numbers
neg = b"Fictional Harbor Cafe (synthetic)\nProfit and Loss\n\nAccount,2025\nSales,100000\nCost of goods sold,-40000\nRent,-12000\nPayroll,-30000\nNet Income,18000\n"
env, client, info = drive("negative_costs.csv", neg)
extra = ""
if info["outcome"] == "saved":
    ms, _ = metrics(env, info["location"])
    extra = f"operating profit {ms.get('operating_profit.v1:P2025-01-01_2025-12-31')} (key 18000.00)"
show("P6 costs written as negative numbers", info, extra)

# ---------------------------------------------------------------- P7 a trial balance
tbal = b"Fictional Harbor Cafe (synthetic)\nTrial Balance\nAs at 31 December 2025\n\nAccount,Debit,Credit\nCash,25000,\nSales,,100000\nCost of goods sold,40000,\nRent,12000,\nOwner capital,,7000\nPayroll,30000,\nTotal,107000,107000\n"
env, client, info = drive("trial_balance.csv", tbal)
show("P7 trial balance (debit and credit columns)", info)

# ---------------------------------------------------------------- P8 non-English labels
fr = "Société fictive (synthétique)\nCompte de résultat\n\nCompte,2025\nChiffre d'affaires,\"100 000\"\nAchats,40000\nSalaires,30000\nLoyer,12000\n".encode("utf-8")
env, client, info = drive("compte_de_resultat.csv", fr)
show("P8 French labels and a space as thousands separator", info)

# ---------------------------------------------------------------- P9 fiscal quarters
fq = b"Fictional Harbor Cafe (synthetic)\nProfit and Loss\n\n,Q1 FY26,Q2 FY26\nSales,30000,32000\nCost of goods sold,12000,12500\nRent,3000,3000\n"
env, client, info = drive("fiscal_quarters.csv", fq)
extra = ""
if info["outcome"] == "saved":
    _, rep = metrics(env, info["location"])
    extra = f"periods saved: {[(p['start_date'], p['end_date']) for p in rep['reporting_periods']]}"
show("P9 fiscal quarters (Q1 FY26) with the first option chosen for every question", info, extra)

# ---------------------------------------------------------------- P10 sales with ISO timestamps
iso = b"Date,Item,Qty,Net,Customer\n2025-03-31T23:30:00-08:00,Cake,1,30.00,Ana\n2025-04-01T08:00:00Z,Cake,1,30.00,Ben\n"
env, client, info = drive("iso_sales.csv", iso, answers={"kind": "detail"}, columns=("sale_date", "item", "quantity", "amount", "customer_name"))
show("P10 sales dates with time and time zone", info)

# ---------------------------------------------------------------- P11-P13 chat at its edge (PL-N1)
from accuracy_cases import PL_N1  # noqa: E402


def chat_probe(label, question, answer_fn):
    model = ScriptedChatModel(answer_fn)
    env, client, info = drive("pnl.csv", PL_N1, model=model)
    rid = info["location"].rsplit("/", 1)[1]
    client.post(f"/financials/reports/{rid}/chat", data={"csrf": env.csrf(client), "question": question, "ai_consent": "1"})
    panel = tb._words(text(client.get(info["location"])).split('id="chat"', 1)[1].split("</section>", 1)[0])
    shown = panel.split("You asked:", 1)[1][:420] if "You asked:" in panel else panel[:300]
    sent = model.payload(-1) if model.calls else {}
    print(f"\n## {label}\n  question: {question}\n  figures sent: {[m['l'] + ' ' + m['p'] for m in sent.get('metrics', [])][:12]}\n  page shows: {shown}")


def ref_of(payload, label, period, subject=None):
    return next(m["r"] for m in payload["metrics"] if m["l"] == label and m["p"] == period and m.get("s") == subject)


chat_probe("P11 chat: a sum the engine never calculated (payroll + rent = 79,000.00)", "How much did payroll and rent cost together in 2025?",
           lambda p: reply(answer=[("Payroll and rent together cost $79,000.00 in 2025.", "fact",
                                    [r for r in (next((m["r"] for m in p["metrics"] if m.get("s", "").startswith("Payroll")), None),
                                                 next((m["r"] for m in p["metrics"] if m.get("s", "").startswith("Rent")), None)) if r])]))
chat_probe("P12 chat: a ratio the engine never calculated (payroll = 25.15% of net revenue)", "What share of net revenue was payroll in 2025?",
           lambda p: reply(answer=[("Payroll was 25.15% of net revenue in 2025.", "fact", [ref_of(p, "Net revenue", "2025")])]))
chat_probe("P13 chat: a forecast", "What will net revenue be in 2026?",
           lambda p: reply(status="not_in_data", next_step={"kind": "upload", "question": "", "upload": "more_periods"}))
