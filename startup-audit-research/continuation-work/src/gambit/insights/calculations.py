"""Reference-bound follow-up arithmetic. The model selects operands; code owns the result and words."""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from typing import Any

OPERATIONS = ('sum', 'change', 'share', 'ratio', 'average', 'percent_change')
_SYMBOLS = {'USD': '$', 'GBP': '£', 'EUR': '€'}
_CENT = Decimal('0.01')


def public_figure(figure: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in figure.items() if not k.startswith('_')}


def metric_sources(report: Mapping[str, Any], metric_id: str) -> list[str]:
    metrics = {m['id']: m for m in report.get('metrics', [])}
    def leaves(mid: str, visited: frozenset[str]) -> set[str]:
        if mid in visited:
            return set()
        out = set()
        for source in metrics.get(mid, {}).get('evidence_refs', []):
            if source.startswith('line:'):
                out.add(source)
            elif source.startswith('metric:'):
                out.update(leaves(source[7:], visited | {mid}))
        return out
    return sorted(leaves(metric_id, frozenset()))


def calculate(op: object, operands: object, figures: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Only known, distinct monetary operands in one period/currency; round the final result half-even."""
    if not isinstance(op, str) or op not in OPERATIONS:
        return {'error': 'I can calculate a sum, difference, average, ratio or percentage from your figures.'}
    if (not isinstance(operands, list) or not 2 <= len(operands) <= 6 or
            not all(isinstance(r, str) and r in figures for r in operands) or len(set(operands)) != len(operands)):
        return {'error': 'I need distinct source figures from this report to calculate that.'}
    if op not in ('sum', 'average') and len(operands) != 2:
        return {'error': 'That calculation needs exactly two source figures.'}
    rows = [figures[r] for r in operands]
    if any(row.get('_kind') != 'money' or row.get('_amount') is None for row in rows):
        return {'error': 'I can calculate from known monetary figures; a missing amount is not zero.'}
    currency = rows[0].get('_currency')
    period = rows[0].get('period')
    if not currency or not period or any(r.get('_currency') != currency or r.get('period') != period for r in rows):
        return {'error': 'I can calculate only figures with the same currency and reporting period.'}
    if op in ('sum', 'average'):
        seen = set()
        for row in rows:
            sources = set(row.get('_sources') or ())
            if not sources or seen.intersection(sources):
                return {'error': 'I cannot add a subtotal to its own components or count the same source twice.'}
            seen.update(sources)
    try:
        amounts = [Decimal(str(row['_amount'])) for row in rows]
        if any(not v.is_finite() or abs(v.adjusted()) > 20 or len(v.as_tuple().digits) > 40 for v in amounts):
            return {'error': 'Those amounts are outside the supported calculation range.'}
        with localcontext() as context:
            context.prec = 60
            total = sum(amounts, Decimal(0))
            first, last = amounts[0], amounts[-1]
            if op in ('share', 'ratio', 'percent_change') and (last if op != 'percent_change' else first) <= 0:
                return {'error': 'A percentage or ratio needs a positive denominator; zero or a loss is not a growth baseline.'}
            value = (total if op == 'sum' else context.divide(total, Decimal(len(amounts))) if op == 'average'
                     else last - first if op == 'change' else context.divide(last - first, first) * 100 if op == 'percent_change'
                     else context.divide(first, last) * (100 if op == 'share' else 1))
            rounded = value.quantize(_CENT, rounding=ROUND_HALF_EVEN)
    except (ArithmeticError, ValueError):
        return {'error': 'I could not calculate that safely from the source figures.'}
    names = [str(r.get('subject') or r.get('label') or 'Figure') for r in rows]
    names = [' '.join(n.rsplit(' (', 1)[0].split()) for n in names]
    label = (' + '.join(names) if op == 'sum' else 'Average of ' + ' and '.join(names) if op == 'average'
             else names[1] + ' minus ' + names[0] if op == 'change' else names[0] + ' as a share of ' + names[1] if op == 'share'
             else names[0] + ' divided by ' + names[1] if op == 'ratio' else 'Percentage change from ' + names[0] + ' to ' + names[1])
    symbol = _SYMBOLS.get(str(currency), str(currency) + ' ')
    kind = 'money' if op in ('sum', 'average', 'change') else 'percent' if op in ('share', 'percent_change') else 'plain'
    display = ('-' if rounded < 0 else '') + (symbol if kind == 'money' else '') + f'{abs(rounded):,.2f}' + ('%' if kind == 'percent' else '')
    # Chained monetary results can have sub-cent precision. Show the operands actually used, not rounded projections.
    inputs = [(('-' if amount < 0 else '') + symbol + format(abs(amount), 'f')
               if amount.as_tuple().exponent < -2 else str(row['value'])) for row, amount in zip(rows, amounts)]
    formula = (' + '.join(inputs) if op == 'sum' else '(' + ' + '.join(inputs) + f') / {len(inputs)}' if op == 'average'
               else f'{inputs[1]} - {inputs[0]}' if op == 'change' else f'({inputs[1]} - {inputs[0]}) / {inputs[0]} × 100' if op == 'percent_change'
               else f'{inputs[0]} / {inputs[1]}' + (' × 100' if op == 'share' else ''))
    figure = {'id': 'calculation:' + str(op) + ':' + ':'.join(str(r['id']) for r in rows), 'label': label, 'subject': '',
              'period': period, 'value': display, 'how': 'Calculated by Solwise from the source figures shown.',
              'formula': formula, '_amount': str(value), '_kind': kind, '_currency': currency,
              '_sources': sorted(set().union(*(set(r.get('_sources') or ()) for r in rows)))}
    return {'figure': figure, 'text': f'{label} for {period}: {display}.', 'operands': list(operands)}
