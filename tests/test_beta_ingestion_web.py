"""Real routes with synthetic inputs, fake auth, isolated databases, no AI calls."""
import json
import csv
import io

from test_beta_ingestion import PL, order, shopify
from test_financial_upload_web import text, no_real_network
from test_sales_web import env, alice, upload, check_of, post, overview_id, sales_store, ai_calls


def test_shopify_review_is_concise_and_persists_only_after_approval(env, alice):
    url = check_of(upload(env, alice, shopify(order(), order())))
    page = text(alice.get(url))
    assert 'Shopify orders' in page
    assert 'Order totals counted once' in page
    assert '1 unique order' in page
    assert page.index('Looks right, analyse') < page.index('How each column was read')
    assert '<details class="check-technical"' in page
    issues = text(alice.get(url + '/issues.csv'))
    assert 'not_in_analysis' not in issues  # continuation rows belong to the accepted order
    assert not sales_store(env).list_uploads('id-alice@test.co')
    report_id = overview_id(post(env, alice, url + '/analyse'))
    saved = sales_store(env).get_upload('id-alice@test.co', report_id)
    assert saved is not None
    provenance = json.loads(saved.matching_json)['evidence']
    assert provenance['orders'][0]['source_rows'] == [2, 3]
    assert '104' in {c['raw'] for c in provenance['orders'][0]['cells']}
    assert ai_calls() == 0


def test_file_declared_units_and_q3_statement_need_no_required_answers(env, alice):
    url = check_of(upload(env, alice, PL, name='pnl.csv'))
    page = text(alice.get(url))
    assert 'No questions before analysis' in page
    assert 'Quarterly totals identified' in page
    assert 'Discounts recognized as revenue reductions' in page
    assert 'Calculated margins and operational indicators excluded' in page
    response = post(env, alice, url + '/analyse')
    assert response.status_code == 302, text(response)[:800]
    assert ai_calls() == 0


def test_conflicting_shopify_order_cannot_save_even_with_forged_matching(env, alice):
    url = check_of(upload(env, alice, shopify(order(), order(**{'Total': '105'}))))
    assert post(env, alice, url + '/analyse').status_code == 400
    assert post(env, alice, url + '/columns', {'header_row': '1', 'col_2': 'sale_date',
                                             'col_7': 'amount'}).status_code == 400
    assert not sales_store(env).list_uploads('id-alice@test.co')


def test_xlsx_worksheet_switch_reuses_the_same_normalization_and_approval(env, alice):
    from gambit.web.cleaned_data import xlsx_bytes
    workbook = xlsx_bytes({'Quarter': list(csv.reader(io.StringIO(PL.decode()))),
                           'Orders': list(csv.reader(io.StringIO(shopify(order(), order()).decode())))})
    url = check_of(upload(env, alice, workbook, name='synthetic.xlsx'))
    assert 'Quarterly totals identified' in text(alice.get(url))
    assert post(env, alice, url + '/sheet', {'sheet': '1'}).status_code == 302
    page = text(alice.get(url))
    assert 'Shopify orders' in page and '1 unique order' in page and '$95.00' in page
    assert not sales_store(env).list_uploads('id-alice@test.co')
    report_id = overview_id(post(env, alice, url + '/analyse'))
    stored = sales_store(env).lines('id-alice@test.co', report_id)
    assert len(stored) == 1 and str(stored[0].amount) == '95'


def test_saved_shopify_report_is_owner_scoped_and_deleted_with_its_provenance(env, alice):
    url = check_of(upload(env, alice, shopify(order(), order())))
    report_id = overview_id(post(env, alice, url + '/analyse'))
    bob = env.signed_in('bob@test.co')
    assert bob.get('/sales/' + report_id).status_code == 404
    assert bob.get('/sales/' + report_id + '/cleaned.xlsx').status_code == 404
    assert post(env, bob, '/sales/' + report_id + '/delete').status_code == 404
    assert post(env, alice, '/sales/' + report_id + '/delete').status_code == 302
    assert alice.get('/sales/' + report_id).status_code == 404
    assert sales_store(env).get_upload('id-alice@test.co', report_id) is None


def test_derived_refund_export_uses_validated_order_currency_on_blank_continuation(env, alice):
    first = order(**{'Refunded Amount': '', 'Financial Status': 'refunded'})
    continuation = {'Name': '#1', 'Refunded Amount': '104', 'Lineitem name': 'Extra'}
    url = check_of(upload(env, alice, shopify(first, continuation)))
    table = list(csv.DictReader(io.StringIO(text(alice.get(url + '/cleaned.csv')).lstrip('\ufeff'))))
    assert len(table) == 2
    assert [r['currency'] for r in table] == ['USD', 'USD']
