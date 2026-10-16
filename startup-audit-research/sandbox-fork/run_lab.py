"""EXPERIMENTAL financial/evidence lab. Synthetic data; no application changes.

Signed: Codex — GPT-6.
"""
from __future__ import annotations

import ast
import calendar
import hashlib
import json
import random
import re
import sys
import unittest
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN, getcontext
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
D = Decimal
CENT = D('0.01')
EXAMPLES = {}


def load_baseline():
    """Execute selected definitions from the fork, without importing app I/O."""
    pricing = ast.parse((ROOT / 'baseline' / 'pricing.py').read_text(encoding='utf-8-sig'))
    chosen = [node for node in pricing.body
              if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Assign))]
    review = ast.parse((ROOT / 'baseline' / 'ai_review.py').read_text(encoding='utf-8-sig'))
    chosen += [node for node in review.body
               if isinstance(node, ast.FunctionDef) and node.name == 'clean_concerns']
    tree = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)] + chosen,
                      type_ignores=[])
    namespace = dict(Decimal=D, dataclass=dataclass, getcontext=getcontext, re=re,
                     calendar=calendar, defaultdict=defaultdict, date=date,
                     SalesKind=SimpleNamespace(SUMMARY=object()),
                     ROUND_HALF_EVEN=ROUND_HALF_EVEN, CENT=CENT, ZERO=D(0),
                     MAX_ROWS=20, TOP_ITEMS=5, NO_CHANGE_MONTHS=6,
                     MAX_CONCERNS=12, MAX_EXPLANATION_CHARS=240,
                     CONCERN_KINDS=('misread_amount', 'wrong_column', 'wrong_period',
                                    'wrong_sign', 'missing_row', 'duplicate_row', 'other'),
                     _NUMBER=re.compile(r'\d[\d,.]*'),
                     # Display/concern adapters: excluded from numerical comparisons.
                     money_text=lambda value: f'${value.quantize(CENT):,.2f}',
                     Concern=lambda *args: args)
    exec(compile(ast.fix_missing_locations(tree), '<forked-baseline>', 'exec'), namespace)
    return namespace


BASE = load_baseline()


def percent_change(old, new):
    """Missing stays unknown; zero baseline has no finite percentage change."""
    if old is None or new is None or old == 0:
        return None
    return (new - old) / abs(old) * 100


def price_observation(prices):
    """Describe endpoints without inventing a recommended price or demand effect."""
    if len(prices) < 2 or any(p is None or not p.is_finite() or p <= 0 for p in prices):
        return {'state': 'insufficient'}
    moves = [percent_change(a, b) for a, b in zip(prices, prices[1:])]
    return {'state': 'observed', 'first': str(prices[0]), 'last': str(prices[-1]),
            'net_change_percent': str(percent_change(prices[0], prices[-1])),
            'largest_monthly_move_percent': str(max(map(abs, moves))),
            'unchanged': all(p == prices[0] for p in prices)}


def proposed_review_state(raw, facts):
    """Reuse baseline filtering, but never promote discarded concerns to agreement."""
    if not isinstance(raw, dict) or set(raw) != {'verdict', 'concerns'}:
        return 'unusable'
    verdict, concerns = raw['verdict'], raw['concerns']
    if verdict not in ('agrees', 'concerns') or not isinstance(concerns, list):
        return 'unusable'
    if verdict == 'agrees':
        return 'agrees' if not concerns else 'unusable'
    if not concerns or len(concerns) > 12:
        return 'unusable'
    kept = BASE['clean_concerns'](concerns, facts, facts.to_prompt())
    return 'concerns' if len(kept) == len(concerns) else 'unusable'


def realize_claim(claim, sources):
    """Prototype closed claim contract: source/metric/period/currency/value must agree.

    Monetary facts only; ratios/counts need their own types. No free-form
    explanation is admitted by this limited experiment. Sources are trusted input.
    """
    fields = {'ref', 'metric', 'period', 'currency', 'value'}
    if not isinstance(claim, dict) or set(claim) != fields:
        return None
    if not all(isinstance(claim[k], str) for k in fields):
        return None
    source = sources.get(claim['ref'])
    if source is None or any(claim[k] != source[k] for k in ('metric', 'period', 'currency')):
        return None
    try:
        value = D(claim['value'])
        expected = D(source['value']) if source['value'] is not None else None
    except (ValueError, ArithmeticError):
        return None
    if not value.is_finite() or expected is None or not expected.is_finite() or value != expected:
        return None
    return f"{source['metric']} for {source['period']}: {source['currency']} {value:,.2f}."


def quantity_and_mix_combined(rows):
    """Experimental old-price contribution; does not add unlike quantity units."""
    return sum(((q1-q0) * (s0/q0) for q0,s0,q1,s1 in rows), D(0)).quantize(CENT, rounding=ROUND_HALF_EVEN)


class LabChecks(unittest.TestCase):
    def test_01_baseline_price_failure_and_proposed_observation(self):
        prices = [D(100) * D('1.04') ** i for i in range(6)]
        months = [BASE['MonthPrice'](f'2026-{i+1:02d}', p, D(10), p * 10, False)
                  for i, p in enumerate(prices)]
        history = BASE['ItemHistory']('Synthetic item', sum(prices) * 10, tuple(months))
        wrong = BASE['_no_change']([history], {'Synthetic item': [SimpleNamespace(source_row=2)]})[0].text
        corrected = price_observation(prices)
        self.assertIn('has not changed', wrong)
        self.assertFalse(corrected['unchanged'])
        self.assertEqual(D(corrected['net_change_percent']), D('21.6652902400'))
        EXAMPLES['price_drift'] = {'baseline': wrong, 'proposal': corrected}

    def test_02_price_edge_cases(self):
        for prices in ([], [D(1)], [None, D(1)], [D(0), D(1)], [D('NaN'), D(1)]):
            with self.subTest(prices=prices):
                self.assertEqual(price_observation(prices)['state'], 'insufficient')
        self.assertTrue(price_observation([D(4)] * 6)['unchanged'])
        self.assertFalse(price_observation([D(4), D(5), D(4)])['unchanged'])

    def test_03_missing_and_zero_are_distinct(self):
        self.assertIsNone(percent_change(None, D(1)))
        self.assertIsNone(percent_change(D(0), D(1)))
        self.assertEqual(percent_change(D(10), D(0)), D(-100))
        # Negative baseline is a change in signed amount, not a growth-rate label.
        self.assertEqual(percent_change(D(-10), D(-5)), D(50))

    def test_04_review_rejected_concerns_are_unusable(self):
        facts = SimpleNamespace(figures=({'id': 'F1', 'value': '100'},),
                                valid_refs=frozenset({'F1', 'r1'}),
                                to_prompt=lambda: 'F1 profit 100 row r1')
        good = {'ref': 'F1', 'kind': 'wrong_sign', 'explanation': 'Check the sign of 100.'}
        bad = {**good, 'ref': 'F999'}
        self.assertEqual(BASE['clean_concerns']([bad], facts, facts.to_prompt()), ())
        cases = [(None, 'unusable'), ({'verdict': 'agrees', 'concerns': []}, 'agrees'),
                 ({'verdict': 'concerns', 'concerns': [good]}, 'concerns'),
                 ({'verdict': 'concerns', 'concerns': [bad]}, 'unusable'),
                 ({'verdict': 'concerns', 'concerns': [good, bad]}, 'unusable'),
                 ({'verdict': 'concerns', 'concerns': []}, 'unusable'),
                 ({'verdict': 'agrees', 'concerns': [good]}, 'unusable'),
                 ({'verdict': 'concerns', 'concerns': [good] * 13}, 'unusable')]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(proposed_review_state(raw, facts), expected)
        EXAMPLES['rejected_review'] = {'baseline_kept': 0, 'proposal': proposed_review_state(cases[3][0], facts)}

    def test_05_metric_period_currency_and_source_bindings(self):
        sources = {'m1': {'metric': 'net_profit', 'period': '2026-01', 'currency': 'USD', 'value': '100'}}
        claim = {'ref': 'm1', **sources['m1']}
        self.assertEqual(realize_claim(claim, sources), 'net_profit for 2026-01: USD 100.00.')
        self.assertIsNotNone(realize_claim({**claim, 'value': '100.00'}, sources))
        for key, wrong in [('ref', 'm2'), ('metric', 'revenue'), ('period', '2026-02'),
                           ('currency', 'GBP'), ('value', '101'), ('value', 'NaN'), ('value', 'Infinity'),
                           ('value', 'not a number'), ('value', 100)]:
            with self.subTest(key=key, wrong=wrong):
                self.assertIsNone(realize_claim({**claim, key: wrong}, sources))
        self.assertIsNone(realize_claim({**claim, 'because': 'Sales doubled'}, sources))
        self.assertIsNone(realize_claim(claim, {'m1': {**sources['m1'], 'value': None}}))
        EXAMPLES['typed_claim'] = {'correct': realize_claim(claim, sources),
                                  'wrong_metric': realize_claim({**claim, 'metric': 'revenue'}, sources)}

    def test_06_forked_sales_decomposition_against_independent_identity(self):
        rng = random.Random(20261013)
        worst_error = D(0)
        for trial in range(500):
            priced, all_rows = defaultdict(list), defaultdict(list)
            # Common quantity unit throughout: these synthetic items are pieces.
            for i in range(rng.randint(1, 7)):
                for month in (1, 2):
                    amount = D(rng.randint(1, 100000)) / 100
                    row = SimpleNamespace(sale_date=date(2026, month, 10), amount=amount,
                                          quantity=D(rng.randint(1, 200)), source_row=i*2+month)
                    priced[str(i)].append(row)
                    all_rows[str(i)].append(row)
            for name, month in (('dropped', 1), ('new', 2)):
                row = SimpleNamespace(sale_date=date(2026, month, 10), amount=D(rng.randint(1, 10000))/100,
                                      quantity=D(1), source_row=99+month)
                priced[name].append(row)
                all_rows[name].append(row)
            split, note = BASE['_split'](priced, all_rows, {'2026-01', '2026-02'})
            self.assertEqual(note, '')
            first = sum((r.amount for rows in all_rows.values() for r in rows if r.sale_date.month == 1), D(0))
            last = sum((r.amount for rows in all_rows.values() for r in rows if r.sale_date.month == 2), D(0))
            common = set(priced) - {'new', 'dropped'}
            old_prices = {i: priced[i][0].amount / priced[i][0].quantity for i in common}
            direct_price = sum((priced[i][1].amount - priced[i][1].quantity * old_prices[i] for i in common), D(0))
            # Independent Decimal divisions differ below context precision; compare cents.
            self.assertEqual(split.price, direct_price.quantize(CENT, rounding=ROUND_HALF_EVEN))
            residual = split.volume + split.mix + split.price + split.new - split.dropped - (last-first)
            worst_error = max(worst_error, abs(residual))
            self.assertEqual(residual, D(0), f'trial {trial}')
            self.assertEqual((split.first_sales, split.last_sales), (first, last))
        EXAMPLES['sales_decomposition'] = {'random_trials': 500, 'seed': 20261013,
                                         'largest_identity_error': str(worst_error),
                                         'meaning': 'Accounting decomposition, not causation.'}

    def test_07_weighted_margin_is_not_average_margin(self):
        revenue, profit = [D(100), D(900)], [D(50), D(90)]
        correct = sum(profit) / sum(revenue) * 100
        naive = sum((p/r*100 for p,r in zip(profit,revenue))) / 2
        self.assertEqual((correct, naive), (D(14), D(30)))
        EXAMPLES['weighted_margin'] = {'combined_margin_percent': str(correct),
                                      'naive_average_percent': str(naive),
                                      'status': 'General mathematical guardrail, not an observed app defect.'}

    def test_08_quantity_unit_representation_changes_baseline_volume_and_mix(self):
        def decompose(b_quantity):
            rows = {'A': [], 'B': []}
            for month in (1, 2):
                rows['A'].append(SimpleNamespace(sale_date=date(2026, month, 10),
                    quantity=D(10 if month == 1 else 20), amount=D(100 if month == 1 else 200), source_row=month))
                rows['B'].append(SimpleNamespace(sale_date=date(2026, month, 10),
                    quantity=D(b_quantity), amount=D(100), source_row=month+2))
            return BASE['_split'](rows, rows, {'2026-01', '2026-02'})[0]
        pieces, cartons = decompose(100), decompose(10)
        self.assertEqual((pieces.first_sales, pieces.last_sales, pieces.price),
                         (cartons.first_sales, cartons.last_sales, cartons.price))
        self.assertNotEqual(pieces.volume, cartons.volume)
        self.assertEqual(pieces.volume + pieces.mix, cartons.volume + cartons.mix)
        self.assertEqual(quantity_and_mix_combined([(D(10),D(100),D(20),D(200)), (D(100),D(100),D(100),D(100))]), D(100))
        self.assertEqual(quantity_and_mix_combined([(D(10),D(100),D(20),D(200)), (D(10),D(100),D(10),D(100))]), D(100))
        EXAMPLES['quantity_units'] = {
            'same_financial_data': True,
            'B_recorded_in_pieces': {'volume': str(pieces.volume), 'mix': str(pieces.mix)},
            'B_recorded_in_cartons': {'volume': str(cartons.volume), 'mix': str(cartons.mix)},
            'experimental_quantity_and_mix_combined': '100.00',
            'meaning': 'Separate aggregate volume/mix needs a defensible common quantity unit.'}

    def test_09_baseline_full_pricing_builder_confirms_drift_wording(self):
        upload = SimpleNamespace(kind='detail', date_from=date(2026,1,1), date_to=date(2026,6,30))
        rows = [SimpleNamespace(item='Synthetic item', sale_date=date(2026,i+1,10),
                    refund=False, discount=None, quantity=D(10), amount=D(100)*D('1.04')**i*10,
                    source_row=i+2) for i in range(6)]
        view = BASE['build_pricing'](upload, rows)
        self.assertEqual(len(view.changes), 0)
        self.assertEqual(view.items[0].months[-1].price, D('121.67'))
        self.assertTrue(any('has not changed' in idea.text for idea in view.worth_testing))
        EXAMPLES['price_builder'] = {'monthly_change_flags': [m.changed for m in view.items[0].months],
                                    'first_price': str(view.items[0].months[0].price),
                                    'last_price': str(view.items[0].months[-1].price),
                                    'baseline_claim': view.worth_testing[0].text,
                                    'scope': 'Forked full pure builder with synthetic input adapters; no web/store/provider.'}


if __name__ == '__main__':
    manifest = json.loads((ROOT / 'baseline' / 'manifest.json').read_text(encoding='utf-8'))
    for entry in manifest['files']:
        if hashlib.sha256((ROOT / 'baseline' / entry['name']).read_bytes()).hexdigest() != entry['sha256']:
            raise SystemExit('Baseline fingerprint differs; establish a new fork before comparison.')
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(LabChecks))
    if not result.wasSuccessful():
        raise SystemExit(1)
    output = {'author': 'Codex', 'model': 'GPT-6', 'date': '2026-10-13',
              'python': sys.version.split()[0], 'test_methods': result.testsRun,
              'failures': len(result.failures), 'errors': len(result.errors), 'examples': EXAMPLES,
              'scope': 'Synthetic offline experiments; not production integration verification.',
              'signed': 'Codex — GPT-6'}
    (ROOT / 'results.json').write_text(json.dumps(output, indent=2) + '\n', encoding='utf-8')

# Signed: Codex — GPT-6.
