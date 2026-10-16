"""Task 11: separate uploads and workbook data sheets each keep their own report."""
import io
from pathlib import Path

from test_financial_upload_web import FinEnv
from xlsx_support import make_xlsx

FIX = Path(__file__).parent / 'fixtures' / 'zero_input'
OWNER = 'id-alice@test.co'


def post(env, client, files):
    return client.post('/financials/upload', data={
        'csrf': env.csrf(client), 'return_to': 'dashboard',
        'file': [(io.BytesIO(data), name) for name, data in files],
    }, content_type='multipart/form-data')


def test_three_files_save_and_are_listed(tmp_path):
    env = FinEnv(tmp_path, extra_env={'GAMBIT_AUTO_SAVE': 'on'})
    c = env.signed_in('alice@test.co')
    names = ('fictitious_sales_export.csv', 'live_test_pnl.csv', 'messy_balance_sheet.csv')
    result = post(env, c, [(n, (FIX / n).read_bytes()) for n in names])
    page = c.get(result.headers['Location']).get_data(as_text=True)
    assert page.count('Open report') == 3
    assert env.app.extensions['gambit'].held_uploads.pending(OWNER) == []


def test_different_workbook_sheets_produce_separate_reports(tmp_path):
    env = FinEnv(tmp_path, extra_env={'GAMBIT_AUTO_SAVE': 'on'})
    c = env.signed_in('alice@test.co')
    sales = [['Date', 'Product', 'Quantity', 'Unit Price', 'Total Sales']] + [
        [f'2026-01-{d:02d}', 'Tote', 2, 10, 20] for d in range(1, 5)]
    pl = [['Profit and Loss'], ['Amounts in USD'], ['Account', 'Jan 2025'],
          ['Sales', 1000], ['Rent', 200], ['Net profit', 800]]
    result = post(env, c, [('book.xlsx', make_xlsx({'Sales': sales, 'Profit': pl}))])
    page = c.get(result.headers['Location']).get_data(as_text=True)
    assert page.count('Open report') == 2, page[page.index('batch-files-title'):page.index('batch-ai-title')]
    state = env.app.extensions['gambit']
    assert len(state.sales_store().list_uploads(OWNER)) == 1


def test_mixed_batch_keeps_refusal_and_unresolved_file(tmp_path):
    env = FinEnv(tmp_path, extra_env={'GAMBIT_AUTO_SAVE': 'on'})
    c = env.signed_in('alice@test.co')
    files = [('sales.csv', (FIX / 'fictitious_sales_export.csv').read_bytes()),
             ('unreadable.csv', b''), ('unknown.csv', b'Account,2025\r\nSales,100\r\nMystery cost,40\r\n')]
    result = post(env, c, files)
    page = c.get(result.headers['Location']).get_data(as_text=True)
    assert page.count('Open report') == 1
    assert 'unreadable.csv was not accepted' in page
    assert 'Needs a look' in page


def test_auto_off_keeps_batch_check_flow(tmp_path):
    env = FinEnv(tmp_path)
    c = env.signed_in('alice@test.co')
    data = (FIX / 'fictitious_sales_export.csv').read_bytes()
    result = post(env, c, [('a.csv', data), ('b.csv', data)])
    page = c.get(result.headers['Location']).get_data(as_text=True)
    assert 'Open report' not in page
    assert len(env.app.extensions['gambit'].held_uploads.pending(OWNER)) == 2


def test_duplicate_balance_files_in_one_batch_are_not_saved_twice(tmp_path):
    env = FinEnv(tmp_path, extra_env={'GAMBIT_AUTO_SAVE': 'on'})
    client = env.signed_in('alice@test.co')
    data = (FIX / 'messy_balance_sheet.csv').read_bytes()
    response = post(env, client, [('first.csv', data), ('copy.csv', data)])
    page = client.get(response.headers['Location']).get_data(as_text=True)
    assert page.count('Open report') == 1
    assert 'repeats another file' in page
    assert env.app.extensions['gambit'].held_uploads.pending(OWNER) == []
