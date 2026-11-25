"""Task 10 follow-ups: an honest count of open doubts, and a refused change leaves no held upload behind."""
import json
from types import SimpleNamespace

from gambit.assumptions import Assumption, to_json
from gambit.web.source_routes import strip_view
from test_zero_input_strip_regressions import OWNER, env, edit, repeated_sales, source, upload  # noqa: F401


def _source(assumptions):
    return SimpleNamespace(assumptions_json=to_json(assumptions), options_json=json.dumps({}), report_kind="sales",
                           report_id="r1", sheet_index=0)


def _doubt(name):
    return Assumption(name, f"Question {name}?", "a", "why", (("a", "A"), ("b", "B")), confirm=True)


def test_the_summary_counts_every_open_doubt():
    assert "1 thing to confirm" in strip_view(_source([_doubt("x")]))["summary"]
    assert "2 things to confirm" in strip_view(_source([_doubt("x"), _doubt("y")]))["summary"]


def test_a_refused_amount_change_leaves_no_held_upload(env):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, repeated_sales())
    report_id = loc.split("?")[0].rsplit("/", 1)[1]
    store = env.app.extensions["gambit"].sources_store()
    saved = source(env, "sales", loc)
    amount = Assumption("amount", "Which column is the amount?", "a", "why", (("zz", "Other column"),))
    store.save(OWNER, "sales", report_id, filename=saved.filename, sheet_index=saved.sheet_index, data=saved.data,
               options_json=saved.options_json, assumptions_json=to_json([amount]))
    before = len(env.app.extensions["gambit"].held_uploads.pending(OWNER))
    assert edit(env, c, "sales", loc, "amount", "zz").status_code == 400
    assert len(env.app.extensions["gambit"].held_uploads.pending(OWNER)) == before


def test_the_summary_uses_the_singular_for_one_assumption():
    summary = strip_view(_source([Assumption("units", "Amounts are in", "1", "why", (("1", "Whole units"),))]))["summary"]
    assert "1 assumption" in summary and "1 assumptions" not in summary
    assert "2 assumptions" in strip_view(_source([_doubt("x"), _doubt("y")]))["summary"]
