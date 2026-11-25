from gambit.insights.calculations import calculate


def test_a_half_cent_tie_rounds_half_even_at_the_final_result():
    first = {'id': 'a', 'label': 'A', 'period': '2025', 'value': '$0.005', '_amount': '0.005',
             '_kind': 'money', '_currency': 'USD', '_sources': ['a']}
    second = {**first, 'id': 'b', 'label': 'B', 'value': '$0.010', '_amount': '0.010', '_sources': ['b']}
    result = calculate('sum', ['a', 'b'], {'a': first, 'b': second})
    assert result['figure']['value'] == '$0.02'
