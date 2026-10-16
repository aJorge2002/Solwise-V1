"""Sol's four read-only tools: figures, exact calculation, business search, guide search."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

from chat_support import UK, owner_report

from gambit.insights import sol_tools
from gambit.insights.patterns import notable_patterns
from gambit.insights.sol_check import Evidence


def env_for(search=None, *, report=True):
    data = owner_report(UK) if report else None
    evidence = sol_tools.evidence_for(data)
    return sol_tools.ToolEnv(data, notable_patterns(data) if data else [], None, evidence, search=search), evidence


def run(env, name, **args):
    return json.loads(sol_tools.run_tool(name, json.dumps(args), env))


def test_get_figures_returns_what_the_engine_calculated_with_handles():
    env, evidence = env_for()
    out = run(env, "get_figures", need="Why did gross margin fall in August 2026?")
    rows = {r["what"]: r for r in out["figures"]}
    august = rows["Gross margin (August 2026)"]
    assert august["value"] == "32.47%" and august["id"].startswith("f")
    assert evidence.figures_for([august["id"]])[0]["value"] == "32.47%"
    assert 0 < len(out["figures"]) <= sol_tools.MAX_ROWS


def test_get_figures_without_a_report_says_which_file_would_answer():
    env, _ = env_for(report=False)
    assert "profit and loss" in run(env, "get_figures", need="revenue")["error"]


def test_get_figures_needs_a_need():
    env, _ = env_for()
    assert "error" in run(env, "get_figures", need="  ")


def add_amount(evidence, name, amount, *, currency='USD', kind='money'):
    value = '$' + amount if kind == 'money' else amount + '%'
    return evidence.add_figure(name, {'id': name, 'label': name, 'subject': '', 'period': '2025', 'value': value,
                                     'formula': '', '_amount': amount, '_kind': kind, '_currency': currency, '_sources': [name]})


def test_calculate_does_exact_arithmetic_on_bound_source_figures():
    env, evidence = env_for()
    first = add_amount(evidence, 'First', '55640.00')
    second = add_amount(evidence, 'Second', '53125.00')
    for op, expected in [('change', '-$2,515.00'), ('percent_change', '-4.52%'), ('sum', '$108,765.00'),
                         ('average', '$54,382.50'), ('ratio', '1.05')]:
        result = run(env, 'calculate', op=op, figures=[first, second])
        assert result['result'] == expected and result['operands'] == [first, second] and result['how']
    result = run(env, 'calculate', op='sum', figures=[first, second])
    assert run(env, 'calculate', op='share', figures=[second, result['id']])['result'] == '48.84%'
    assert evidence.has_number('money', Decimal('2515'))


def test_calculate_refuses_unbound_values_duplicate_sources_and_bad_inputs():
    env, evidence = env_for()
    first = add_amount(evidence, 'First', '55640.00')
    second = add_amount(evidence, 'Second', '53125.00')
    for args in ({'op': 'change', 'values': ['$1.00', '$2.00']}, {'op': 'nonsense', 'figures': [first, second]},
                 {'op': 'sum', 'figures': [first, first]}, {'op': 'sum', 'figures': [first, 'unknown']},
                 {'op': 'sum', 'figures': [first]}, {'op': 'sum', 'figures': [first, []]}):
        assert 'error' in run(env, 'calculate', **args)
    zero = add_amount(evidence, 'Zero', '0.00')
    assert 'denominator' in run(env, 'calculate', op='ratio', figures=[first, zero])['error']
    euro = add_amount(evidence, 'Euro', '10.00', currency='EUR')
    assert 'currency' in run(env, 'calculate', op='sum', figures=[first, euro])['error']


def test_percentages_are_not_averaged_without_weighting():
    env, evidence = env_for()
    first = add_amount(evidence, 'Margin one', '39.05', kind='ratio')
    second = add_amount(evidence, 'Margin two', '32.47', kind='ratio')
    assert 'error' in run(env, 'calculate', op='average', figures=[first, second])


def test_search_is_summarised_limited_to_one_and_names_are_cleaned():
    calls = []

    def search(kind, place):
        calls.append((kind, place))
        row = SimpleNamespace(name="Acme\x00 Plumbing", location="Austin, TX")
        return {"run": SimpleNamespace(returned=7, area_label="Austin", category_label="Plumber", rows=[row] * 6)}

    env, _ = env_for(search)
    out = run(env, "search_businesses", type="plumber", place="Austin")
    assert out["found"] == 7 and len(out["examples"]) == sol_tools.MAX_EXAMPLES and out["examples"][0]["name"] == "Acme Plumbing"
    assert "not checked" in out["note"] and env.searched is True
    assert "one business search" in run(env, "search_businesses", type="plumber", place="Austin")["error"]
    assert calls == [("plumber", "Austin")]


def test_search_errors_and_ambiguity_are_passed_on_plainly():
    env, _ = env_for(lambda k, p: {"error": {"code": "ambiguous", "message": "Which Austin?"}, "candidates": ["Austin, TX", "Austin, MN"]})
    out = run(env, "search_businesses", type="plumber", place="Austin")
    assert out["error"] == "Which Austin?" and out["which_place"] == ["Austin, TX", "Austin, MN"]


def test_search_that_raises_is_a_plain_error_and_not_available_without_a_callable():
    def boom(kind, place):
        raise RuntimeError("secret provider text")

    env, _ = env_for(boom)
    out = run(env, "search_businesses", type="plumber", place="Austin")
    assert out == {"error": "The search did not work this time."}
    none_env, _ = env_for(None)
    assert "not available" in run(none_env, "search_businesses", type="plumber", place="Austin")["error"]


def test_find_help_and_unknown_tools_and_bad_arguments():
    env, _ = env_for()
    assert run(env, "find_help", query="How do I upload a file?")["guide"][0]["q"] == "How do I upload a file?"
    assert "error" in run(env, "find_help", query="zzqqxx")
    assert run(env, "nonsense") == {"error": "Unknown tool."}
    assert "not valid JSON" in json.loads(sol_tools.run_tool("calculate", "{not json", env))["error"]


def test_tool_results_become_evidence():
    env, evidence = env_for(lambda k, p: {"run": SimpleNamespace(returned=7, area_label="Austin", category_label="Plumber", rows=[])})
    run(env, "search_businesses", type="plumber", place="Austin")
    assert evidence.has_number("plain", Decimal("7"))
