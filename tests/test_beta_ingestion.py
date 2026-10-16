"""Synthetic beta acceptance cases; hand-calculated keys, no provider or customer files."""
import csv
import io
from datetime import date
from decimal import Decimal

import pytest

from gambit.books_import import ImportOptions, import_statement
from gambit.sales_import import ImportStatus, SalesOptions
from gambit.sales_import.reader import import_sales


SHOPIFY_HEADERS = ['Name', 'Financial Status', 'Created at', 'Currency', 'Subtotal', 'Shipping',
                   'Taxes', 'Total', 'Discount Amount', 'Refunded Amount', 'Cancelled at',
                   'Lineitem quantity', 'Lineitem name', 'Lineitem price', 'Lineitem sku']


def shopify(*orders):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(SHOPIFY_HEADERS)
    for order in orders:
        writer.writerow([order.get(h, '') for h in SHOPIFY_HEADERS])
    return stream.getvalue().encode()


def order(name='#1', **changes):
    return {'Name': name, 'Financial Status': 'paid', 'Created at': '2026-07-02 12:00:00 -0700',
            'Currency': 'USD', 'Subtotal': '90', 'Shipping': '5', 'Taxes': '9', 'Total': '104',
            'Discount Amount': '10', 'Refunded Amount': '0', 'Lineitem quantity': '1',
            'Lineitem name': 'Synthetic product', 'Lineitem price': '100', **changes}


def sales(data, **options):
    return import_sales(data, SalesOptions(today=date(2026, 10, 15), **options))


def test_shopify_recognized_without_questions_and_total_not_multiplied():
    result = sales(shopify(order(), order(), {'Name': '#1', 'Lineitem name': 'Another item',
                                            'Lineitem quantity': '2', 'Lineitem price': '5'}))
    assert result.layout == 'shopify_orders'
    assert result.status is ImportStatus.READY, (result.questions, result.problems)
    assert not result.questions
    assert result.counts.net_sales == Decimal('95')  # 104 - 9, once; discount already in Total
    assert result.counts.orders == 1
    assert len(result.lines) == 1
    assert result.lines[0].quantity is None  # order money is never attached to an arbitrary product
    assert result.evidence['scope'] == 'orders_including_shipping_excluding_tax'
    assert result.evidence['orders'][0]['source_rows'] == [2, 3, 4]


def test_messy_shopify_refunds_cancellations_and_voids():
    result = sales(shopify(
        order('#1', **{'Taxes': '0', 'Total': '95', 'Financial Status': 'partially_refunded', 'Refunded Amount': '20'}),
        order('#2', **{'Financial Status': 'refunded', 'Refunded Amount': '104'}),
        order('#3', **{'Cancelled at': '2026-07-03'}),
        order('#4', **{'Financial Status': 'voided'}),
        order('#5', **{'Lineitem sku': '', 'Lineitem name': 'SYNTHETIC product'})))
    assert result.status is ImportStatus.READY
    assert result.counts.net_sales == Decimal('170')  # 75 + 0 + 95
    assert result.counts.orders == 3
    assert result.counts.voided == 2
    assert {p.code for p in result.problems} >= {'shopify_excluded', 'shopify_scope'}


@pytest.mark.parametrize('changes', [
    {'Total': '105'}, {'Currency': 'EUR'}, {'Created at': '2026-08-02'},
])
def test_conflicting_order_fields_withheld_not_first_row_wins(changes):
    result = sales(shopify(order(), order(**changes)))
    assert not result.lines
    assert result.status is ImportStatus.NEEDS_ANSWERS
    assert any(p.code == 'shopify_order_conflict' for p in result.problems)


def test_taxed_partial_refund_isolated_without_inventing_tax_allocation():
    result = sales(shopify(order('#safe'), order('#uncertain', **{
        'Financial Status': 'partially_refunded', 'Refunded Amount': '20'})))
    assert result.counts.net_sales == Decimal('95')
    assert [l.order_id for l in result.lines] == ['#safe']
    assert any(p.code == 'shopify_refund_tax_unknown' and p.rows == (3,) for p in result.problems)


def test_no_vendor_guess_from_generic_sales_headings():
    result = sales(b'Date,Product,Amount\n2026-07-01,Widget,10\n')
    assert result.layout == 'generic_headings'
    assert result.counts.net_sales == Decimal('10')


PL = b'''Profit & Loss (USD actual dollars),,,,
Account,July 2026,August 2026,September 2026,Q3 TOTAL
Income,,,,
Gross sales,1000,2000,3000,6000
Discounts & promotions,-100,-200,-300,-600
Net revenue,900,1800,2700,5400
Cost of goods sold,400,800,1200,2400
Gross profit,500,1000,1500,3000
Gross margin,0.555556,0.555556,0.555556,0.555556
Operating expenses,200,400,600,1200
Operating income,300,600,900,1800
Operating margin,0.333333,0.333333,0.333333,0.333333
Operational indicators,,,,
Orders exported,10,20,30,60
Net income,300,600,900,1800
'''


def test_q3_statement_classifies_contra_revenue_results_and_kpis():
    result = import_statement(PL, ImportOptions(currency='USD', unit_scale=1))
    assert result.ready, (result.issues, result.blocking_clarifications)
    assert len(result.periods) == 3
    assert [(p.start, p.end) for p in result.periods] == [
        (date(2026, 7, 1), date(2026, 7, 31)), (date(2026, 8, 1), date(2026, 8, 31)),
        (date(2026, 9, 1), date(2026, 9, 30))]
    records = result.to_dict()['records']
    discounts = [r for r in records if r['account'] == 'Discounts & promotions']
    assert len(discounts) == 3
    assert all(r['category'] == 'revenue_adjustment' for r in discounts)
    assert {r['source']['ref'] for r in discounts} == {'B5', 'C5', 'D5'}
    assert not any(r['account'] in ('Gross margin', 'Operating margin', 'Orders exported') for r in records)
    assert any(c.role == 'total' and c.header == 'Q3 TOTAL' for c in result.columns)
    from gambit.books.report import analyze_csv
    analysis = analyze_csv(result.canonical_csv)
    for month, end, multiplier in ((7, 31, 1), (8, 31, 2), (9, 30, 3)):
        period = f'P2026-{month:02d}-01_2026-{month:02d}-{end}'
        for formula, expected in (('net_revenue', 900), ('gross_profit', 500),
                                  ('operating_profit', 300), ('net_profit', 300)):
            metric = next(m for m in analysis.metrics if m.formula_id == formula + '.v1'
                          and m.period_id == period and m.comparison_period_id is None and m.subject is None)
            assert metric.value.minor == expected * multiplier * 100


def test_quarter_discrepancy_reported_at_original_cell():
    result = import_statement(PL.replace(b'3000,6000', b'3000,6001'), ImportOptions(currency='USD', unit_scale=1))
    assert not result.ready
    assert any(i.code == 'CONFLICTING_TOTAL' and i.column == 5 and i.row == 4 for i in result.issues)


def test_ambiguous_quarter_without_components_requires_clarification():
    result = import_statement(b'Account,Q3 TOTAL\nRevenue,100\nCOGS,40\n', ImportOptions(currency='USD', unit_scale=1))
    assert not result.ready
    assert any(q.kind == 'period' for q in result.blocking_clarifications)


def test_negative_cost_convention_requires_and_uses_reconciliation_evidence():
    negative = PL.replace(b'400,800,1200,2400', b'-400,-800,-1200,-2400').replace(
        b'200,400,600,1200', b'-200,-400,-600,-1200')
    result = import_statement(negative, ImportOptions(currency='USD', unit_scale=1))
    assert result.ready, result.blocking_clarifications
    costs = [r for r in result.records if r.category in ('cogs', 'opex')]
    assert costs and all(Decimal(r.amount) > 0 and r.source.text.startswith('-') for r in costs)
    assert all(any('reconcil' in note.lower() for note in r.notes) for r in costs)
    contradicted = import_statement(negative.replace(b'Net income,300', b'Net income,301'),
                                    ImportOptions(currency='USD', unit_scale=1))
    assert any(q.kind == 'sign_convention' for q in contradicted.blocking_clarifications)


def test_explicit_actual_dollars_are_used_without_a_units_question():
    result = import_statement(PL, ImportOptions(currency='USD'))
    assert result.ready, (result.issues, result.blocking_clarifications)
    assert result.unit_scale.value == 1 and result.unit_scale.source == 'file'


def test_quarter_only_checks_its_months_when_other_months_exist():
    wider = PL.replace(b'Account,July', b'Account,June 2026,July')
    rows = wider.decode().splitlines()
    for i in range(2, len(rows)):
        cells = rows[i].split(',')
        cells.insert(1, cells[1])
        rows[i] = ','.join(cells)
    result = import_statement(('\n'.join(rows) + '\n').encode(), ImportOptions(currency='USD', unit_scale=1))
    assert result.ready, (result.issues, result.blocking_clarifications)
    assert len(result.periods) == 4


def test_excluding_any_order_row_excludes_the_entire_order():
    result = sales(shopify(order(), order(), order('#safe')), skip_rows=frozenset({3}))
    assert [l.order_id for l in result.lines] == ['#safe']
    assert any(p.code == 'owner_excluded' and p.rows == (2, 3) for p in result.problems)


def test_standard_shopify_width_allowed_and_generic_limit_preserved():
    data = shopify(order()).decode().splitlines()
    data[0] += ',' + ','.join(f'Optional column {n}' for n in range(75))
    data[1] += ',' * 75
    assert sales(('\n'.join(data) + '\n').encode()).status is ImportStatus.READY
    assert sales((','.join(f'c{n}' for n in range(61)) + '\n').encode()).status is ImportStatus.REFUSED


def test_margins_are_checked_against_amounts_and_not_summed_across_months():
    valid = import_statement(PL, ImportOptions(currency='USD', unit_scale=1))
    assert not any(i.code == 'RATIO_MISMATCH' for i in valid.issues)
    wrong = import_statement(PL.replace(b'Gross margin,0.555556', b'Gross margin,0.75'),
                             ImportOptions(currency='USD', unit_scale=1))
    assert wrong.ready  # source ratio is excluded; correct primitive amounts remain usable
    assert any(i.code == 'RATIO_MISMATCH' and i.row == 9 and i.column == 2 for i in wrong.issues)


def test_sized_like_reported_export_counts_655_orders_from_1163_rows():
    rows = [order(f'#{n}', **{'Total': '104'}) for n in range(655)]
    rows += [{'Name': f'#{n}', 'Lineitem quantity': '1', 'Lineitem name': 'Extra', 'Lineitem price': '1'}
             for n in range(508)]
    result = sales(shopify(*rows))
    assert result.status is ImportStatus.READY and not result.questions
    assert result.counts.rows_read == 1163
    assert result.counts.orders == 655
    assert result.counts.net_sales == Decimal('62225')  # 655 * (104 - 9)


@pytest.mark.parametrize('field,value', [('Total', '=1+1'), ('Refunded Amount', '=WEBSERVICE("x")'),
                                        ('Total', '104.001'), ('Total', '999999999999999999999')])
def test_formula_or_inexact_money_never_becomes_confirmed_sales(field, value):
    result = sales(shopify(order(**{field: value})))
    assert not result.lines and result.status is ImportStatus.NEEDS_ANSWERS


def test_refund_breakdown_allows_taxed_partial_refund_without_guessing():
    rows = shopify(order(**{'Financial Status': 'partially_refunded', 'Refunded Amount': '22'})).decode().splitlines()
    result = sales((rows[0] + ',Refunded Taxes\n' + rows[1] + ',2\n').encode())
    assert result.status is ImportStatus.READY
    assert result.counts.net_sales == Decimal('75')  # 104 - 9 - (22 - 2)
    assert [l.amount for l in result.lines] == [Decimal('95'), Decimal('-20')]
    assert sum(l.tax for l in result.lines) == Decimal('7')


def test_second_check_understands_order_grain_and_distinct_refund_references():
    from gambit.review.crosscheck import sales_crosscheck
    from gambit.review.facts import sales_facts
    from gambit.sales_import.reader import read_sales_grid
    data = shopify(order(**{'Financial Status': 'refunded', 'Refunded Amount': '104'}),
                   {'Name': '#1', 'Lineitem name': 'Extra'})
    result = sales(data)
    assert not sales_crosscheck(result)
    facts = sales_facts(result, read_sales_grid(data).rows, 'synthetic')
    assert len({f['id'] for f in facts.figures}) == len(facts.figures)
    assert {f['label'] for f in facts.figures} >= {'sale line', 'refund line'}


def test_order_currency_must_agree_with_monetary_symbols():
    result = sales(shopify(order(**{'Taxes': '€9'})))
    assert not result.lines
    assert any(p.code == 'shopify_currency_conflict' for p in result.problems)
