"""Independent keys for reference-based follow-up arithmetic; no real provider."""
import json
from dataclasses import replace
from decimal import Decimal

import pytest
from accuracy_cases import CASES
from chat_support import reply
from test_accuracy_benchmark import run_case, OWNER
from test_financial_upload_web import FinEnv
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository
from gambit.insights import chat
from gambit.insights.patterns import notable_patterns


@pytest.fixture
def calculation_context(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in(OWNER)
    result = run_case(env, client, next(c for c in CASES if c.id == 'PL-N1'))
    rid = result['location'].split('/')[-1]
    report = BooksService(SQLiteBooksRepository(tmp_path / 'books.db')).get_report('id-' + OWNER, rid)
    inp = chat.build_chat_input(report, notable_patterns(report), 'Payroll and rent together and payroll share of net revenue in 2025?', [])
    metrics = inp.payload['metrics']
    def find(label=None, subject=None):
        return next(m['r'] for m in metrics if m['p'] == '2025' and
                    (label is None or m['l'] == label) and (subject is None or m.get('s', '').startswith(subject)))
    return report, inp, find


@pytest.mark.parametrize('op,subjects,expected', [('sum', ('Payroll', 'Rent'), '$79,000.00'),
                                               ('share', ('Payroll', None), '25.15%')])
def test_code_calculates_and_writes_the_result_with_operand_sources(calculation_context, op, subjects, expected):
    report, inp, find = calculation_context
    operands = [find(subject=s) if s else find(label='Net revenue') for s in subjects]
    raw = reply()
    raw['calculations'] = [{'op': op, 'operands': operands}]
    out = chat.validate_answer(json.dumps(raw), report, inp)
    assert out is not None and out.status == 'answered'
    assert expected in out.sentences[0]['text']
    assert len(out.figures) == 3 and out.figures[-1]['value'] == expected
    assert out.figures[-1]['formula'] and all(inp.figures[r]['id'] in out.sentences[0]['cites'] for r in operands)


@pytest.mark.parametrize('bad', [
    {'op': 'sum', 'operands': ['unknown', 'missing']},
    {'op': 'sum', 'operands': []},
    {'op': 'forecast', 'operands': []},
])
def test_invalid_calculations_are_visible_refusals(calculation_context, bad):
    report, inp, _ = calculation_context
    raw = reply()
    raw['calculations'] = [bad]
    out = chat.validate_answer(json.dumps(raw), report, inp)
    assert out is not None and out.status == 'not_in_data'
    assert 'calculate' in ' '.join(out.uncertain).lower()


def test_duplicate_operand_and_model_supplied_result_are_rejected(calculation_context):
    report, inp, find = calculation_context
    payroll, rent = find(subject='Payroll'), find(subject='Rent')
    for calc in ({'op': 'sum', 'operands': [payroll, payroll]},
                 {'op': 'share', 'operands': [payroll, payroll]},
                 {'op': 'sum', 'operands': [payroll, rent], 'result': '$1.00'}):
        raw = reply(); raw['calculations'] = [calc]
        out = chat.validate_answer(json.dumps(raw), report, inp)
        assert out is not None and out.status == 'not_in_data'
        assert not out.sentences


def test_refusal_can_show_available_source_figures(calculation_context):
    report, inp, _ = calculation_context
    available = chat.available_figures(inp)
    assert available and all(f['id'] in inp.ids for f in available)
    assert not any(k.startswith('_') for f in available for k in f)


def test_overlapping_sources_cross_period_and_zero_denominator_are_refused(calculation_context):
    from gambit.insights.calculations import calculate
    _, inp, find = calculation_context
    payroll, rent = find(subject='Payroll'), find(subject='Rent')
    figures = {r: dict(f) for r, f in inp.figures.items()}
    for field, value in [('period', '2024'), ('_currency', 'EUR'), ('_amount', '0'), ('_amount', '-1')]:
        changed = {r: dict(f) for r, f in figures.items()}
        changed[rent][field] = value
        assert 'error' in calculate('share', [payroll, rent], changed)
    figures[rent]['_sources'] = figures[payroll]['_sources']
    assert 'error' in calculate('sum', [payroll, rent], figures)


def test_raw_decimals_round_only_the_result():
    from gambit.insights.calculations import calculate
    base = {'label': 'Expense category total', 'period': '2025', '_kind': 'money', '_currency': 'USD', '_sources': ['a'],
            'value': '$0.00', 'subject': 'One', '_amount': '0.005', 'id': 'a'}
    other = {**base, 'subject': 'Two', 'id': 'b', '_sources': ['b']}
    result = calculate('sum', ['a', 'b'], {'a': base, 'b': other})
    assert result['figure']['value'] == '$0.01'
    assert '$0.005' in result['figure']['formula']


def test_calculation_rejects_missing_nonfinite_and_excessive_values():
    from gambit.insights.calculations import calculate
    base = {'label': 'Rent', 'period': '2025', '_kind': 'money', '_currency': 'USD', '_sources': ['a'],
            'value': '$1.00', '_amount': '1', 'id': 'a'}
    for amount in (None, 'NaN', 'Infinity', '1e10000'):
        other = {**base, 'id': 'b', '_amount': amount, '_sources': ['b']}
        assert 'error' in calculate('sum', ['a', 'b'], {'a': base, 'b': other})


def test_report_chat_rejects_a_known_number_in_the_wrong_period_or_currency(calculation_context):
    report, inp, find = calculation_context
    ref = find(label='Net revenue')
    value = inp.figures[ref]['value']
    for text in (f'Net revenue in 2024 was {value}.', f'Net revenue in 2025 was {value.replace("$", "€")}.'):
        out = chat.validate_answer(json.dumps(reply(answer=[(text, 'fact', [ref])])), report, inp)
        assert out is None
