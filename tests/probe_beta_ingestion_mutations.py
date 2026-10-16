"""In-memory fault injection; each child must fail its acceptance test. No source writes."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests')]
os.environ['GAMBIT_AUTH_ENABLED'] = '0'

if len(sys.argv) == 1:
    for name in ('recognition', 'double_count', 'quarter_check', 'contra_revenue', 'margin_check'):
        result = subprocess.run([sys.executable, __file__, name], cwd=ROOT, capture_output=True, text=True)
        if result.returncode != 1 or ' failed' not in result.stdout:
            print(result.stdout, result.stderr)
            raise SystemExit(f'Mutation not caught: {name}')
        print(f'{name}: caught by acceptance regression')
    raise SystemExit(0)

from dataclasses import replace
from gambit.books.contracts import Category
from gambit.books_import import wide_layouts, finish
from gambit.books_import.labels import LabelInfo
from gambit.sales_import import reader, shopify
name = sys.argv[1]
selected = ''
if name == 'recognition':
    reader._recognise = lambda grid: None
    selected = 'test_shopify_recognized_without_questions_and_total_not_multiplied'
elif name == 'double_count':
    original = shopify.read_orders
    def broken(*args, **kw):
        result = original(*args, **kw)
        return replace(result, counts=replace(result.counts, net_sales=result.counts.net_sales * 2))
    shopify.read_orders = broken
    selected = 'test_shopify_recognized_without_questions_and_total_not_multiplied'
elif name == 'quarter_check':
    wide_layouts.self_check = lambda *args: None
    selected = 'test_quarter_discrepancy_reported_at_original_cell'
elif name == 'contra_revenue':
    original = wide_layouts.classify_label
    wide_layouts.classify_label = lambda label: (LabelInfo('category', Category.REVENUE)
                                                if label == 'Discounts & promotions' else original(label))
    selected = 'test_q3_statement_classifies_contra_revenue_results_and_kpis'
elif name == 'margin_check':
    finish._Finisher.ratios = lambda self: None
    selected = 'test_margins_are_checked_against_amounts_and_not_summed_across_months'
else:
    raise SystemExit('Unknown mutation')

import pytest
raise SystemExit(pytest.main(['tests/test_beta_ingestion.py', '-q', '-k', selected, '--tb=short']))
