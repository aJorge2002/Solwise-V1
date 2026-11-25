"""Synthetic, falsifiable order-grain check; no provider, store or baseline writes.

When installed in the research sandbox, run with Python. Optional --baseline
checks the existing preserved manifest. The app path is explicit provenance for
this OneDrive implementation; this script does not synchronize source trees.
"""
import csv
import hashlib
import io
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

APP = Path('C:/Users/ajorg/OneDrive/Documents/Solwise-V2-main/Solwise-V1-main')
sys.path.insert(0, str(APP / 'src'))
from gambit.sales_import import SalesOptions
from gambit.sales_import.reader import import_sales

HEADINGS = ['Name', 'Financial Status', 'Created at', 'Currency', 'Subtotal', 'Shipping',
            'Taxes', 'Total', 'Lineitem quantity', 'Lineitem name', 'Lineitem price', 'Refunded Amount']
FIRST = ['#synthetic', 'paid', '2026-07-01', 'USD', '90', '5', '9', '104', '1', 'A', '50', '0']
BLANK = ['#synthetic', '', '', '', '', '', '', '', '1', 'B', '50', '']
REPEATED = ['#synthetic', 'paid', '2026-07-01', 'USD', '90', '5', '9', '104', '1', 'B', '50', '0']


def read(second):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerows([HEADINGS, FIRST, second])
    return import_sales(stream.getvalue().encode(), SalesOptions(today=date(2026, 10, 15)))


def fingerprint_baseline():
    folder = Path(__file__).parent / 'baseline'
    manifest = json.loads((folder / 'manifest.json').read_text())
    for item in manifest['files']:
        assert hashlib.sha256((folder / item['name']).read_bytes()).hexdigest() == item['sha256']
    return {item['name']: item['sha256'] for item in manifest['files']}


if __name__ == '__main__':
    baseline = fingerprint_baseline() if '--baseline' in sys.argv else None
    blank, repeated = read(BLANK), read(REPEATED)
    assert blank.status == repeated.status == 'ready'
    assert blank.counts.net_sales == repeated.counts.net_sales == Decimal('95')
    assert blank.counts.orders == repeated.counts.orders == 1
    conflicting = list(REPEATED)
    conflicting[7] = '105'
    failed = read(conflicting)
    assert not failed.lines and failed.status == 'needs_answers'
    assert Decimal(FIRST[7]) + Decimal(REPEATED[7]) == Decimal('208')
    if baseline is not None:
        assert fingerprint_baseline() == baseline
    print(json.dumps({'result': '3 checks passed', 'blank_and_repeated_net_sales': '95',
                      'naive_repeated_gross_collections': '208', 'conflicting_order': 'withheld',
                      'baseline': baseline, 'python': sys.version.split()[0],
                      'source_sha256': hashlib.sha256((APP / 'src/gambit/sales_import/shopify.py').read_bytes()).hexdigest(),
                      'limits': 'Synthetic order snapshots only; no product or refund-period attribution.'}, indent=2))
