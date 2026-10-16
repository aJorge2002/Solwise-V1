from pathlib import Path
root = Path(__file__).resolve().parent
p = root / 'src/gambit/insights/sol_tools.py'
text = p.read_text(encoding='utf-8')
start = text.index('def _parse_value(')
end = text.index('def summarise_search(', start)
text = text[:start] + text[end:]
text = text.replace('import re\n', '').replace('from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, getcontext\n', '')
start = text.index('MAX_VALUES = '); end = text.index('\n\n\ndef _tool', start)
text = text[:start] + 'from gambit.insights.calculations import OPERATIONS\n' + text[end:]
start = text.index('        # Older scripted clients'); end = text.index('        if figures is not None:', start)
text = text[:start] + text[end:]
text = text.replace('        elif env.evidence.operand_figures():\n            result = {\'error\': \'Choose the source figure ids for this calculation, not new values.\'}\n        else:\n            result = calculate(args.get("op"), args.get("values"), env.evidence)',
                    '        else:\n            result = {\'error\': \'Choose the source figure ids for this calculation, not new values.\'}')
p.write_text(text, encoding='utf-8')
p = root / 'tests/test_sol_tools.py'
text = p.read_text(encoding='utf-8')
start = text.index('def test_calculate_does_exact'); end = text.index('def test_search_is_', start)
text = text[:start] + '''def add_amount(evidence, name, amount, *, currency='USD', kind='money'):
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


''' + text[end:]
p.write_text(text, encoding='utf-8')
print('Removed the unbound raw-value calculator; retained operation checks against source ids.')
