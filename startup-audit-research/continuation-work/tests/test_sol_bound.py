"""Global Sol preserves the same metric/period/sign binding as report chat."""
from chat_support import UK, owner_report
from gambit.insights import chat, sol_tools
from gambit.insights.patterns import notable_patterns
from gambit.insights.sol_check import check_text


def test_sol_rejects_wrong_metric_period_and_sign_with_valid_numbers():
    report = owner_report(UK)
    inp = chat.build_chat_input(report, notable_patterns(report), 'Net revenue in August 2026?', [])
    evidence = sol_tools.evidence_for(report)
    sol_tools.figure_pack(inp, evidence)
    revenue = next(m for m in inp.payload['metrics'] if m['l'] == 'Net revenue' and m['p'] == 'August 2026')
    assert check_text('Net revenue was ' + revenue['d'] + ' in August 2026.', evidence) is not None
    assert check_text('Operating profit was ' + revenue['d'] + ' in August 2026.', evidence) is None
    assert check_text('Net revenue was ' + revenue['d'] + ' in January 2026.', evidence) is None
    assert check_text('Net revenue was ' + revenue['d'] + ' in July 2026.', evidence) is None
    assert check_text('Net revenue was ' + revenue['d'].replace('£', '$') + ' in August 2026.', evidence) is None


def test_sol_accepts_a_margin_comparison_from_its_source_figures():
    report = owner_report(UK)
    inp = chat.build_chat_input(report, notable_patterns(report), 'Why did gross margin fall in August 2026?', [])
    evidence = sol_tools.evidence_for(report)
    sol_tools.figure_pack(inp, evidence)
    result = check_text('Gross margin fell from 39.05% to 32.47%.', evidence)
    assert result is not None, [(f.get('label'), f.get('period'), f.get('value')) for f in evidence.operand_figures().values()]


def test_calculate_by_handle_preserves_result_and_sources():
    import json
    report = owner_report(UK)
    inp = chat.build_chat_input(report, notable_patterns(report), 'Salaries and rent in August 2026?', [])
    evidence = sol_tools.evidence_for(report)
    pack = sol_tools.figure_pack(inp, evidence)
    rows = [f for f in pack['figures'] if f['what'].startswith('Expense category total') and '(August 2026)' in f['what']]
    assert len(rows) >= 2
    env = sol_tools.ToolEnv(report, notable_patterns(report), None, evidence)
    out = json.loads(sol_tools.run_tool('calculate', json.dumps({'op': 'sum', 'figures': [r['id'] for r in rows[:2]]}), env))
    assert 'error' not in out and out['id'].startswith('f')
    shown = evidence.figures_for([out['id']])
    assert shown[0]['value'] == out['result'] and shown[0]['formula']


def test_a_follow_up_keeps_the_prior_operands_and_has_a_history_specific_cache_key():
    import json
    from gambit.insights import sol
    from test_sol_ask import context
    ctx = context()
    history = [{'q': 'Salaries and rent in August 2026?', 'a': 'These are the two expenses.'}]
    evidence = sol_tools.evidence_for(ctx.report)
    payload = json.loads(sol.first_message('And together?', ctx, history, evidence))
    assert payload['question'] == 'And together?'
    assert any('Salaries' in f['what'] for f in payload['figures'])
    assert any('Rent' in f['what'] for f in payload['figures'])
    changed = [{'q': 'Marketing and rent in July 2026?', 'a': 'These are two other expenses.'}]
    assert sol.question_key('And together?', ctx, history=history) != sol.question_key('And together?', ctx, history=changed)
    assert sol.question_key('Net revenue in August 2026?', ctx, history=history) == sol.question_key('Net revenue in August 2026?', ctx, history=changed)
