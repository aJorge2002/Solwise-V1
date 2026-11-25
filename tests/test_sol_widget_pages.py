"""Sol is present exactly once on public, account, private and error pages."""
import pytest
from test_financial_upload_web import FinEnv, text


@pytest.mark.parametrize('path', ['/', '/login', '/signup', '/forgot-password', '/help', '/about', '/privacy', '/files', '/not-a-page'])
def test_public_pages_and_errors_have_one_signed_out_sol(tmp_path, path):
    env = FinEnv(tmp_path)
    html = text(env.app.test_client().get(path))
    assert html.count('id="sol"') == 1
    assert 'data-signed-in="no"' in html and 'data-consent-url="/sol/consent"' in html
    assert env.model.calls == []


@pytest.mark.parametrize('path', ['/', '/workspace', '/financials', '/dashboard', '/help', '/account', '/about', '/privacy'])
def test_signed_in_pages_have_one_contextual_sol_with_explicit_consent(tmp_path, path):
    env = FinEnv(tmp_path)
    alice = env.signed_in('alice@test.co')
    html = text(alice.get(path))
    assert html.count('id="sol"') == 1
    assert 'data-signed-in="yes"' in html and 'data-panel-url="/sol/panel"' in html
    assert 'id="sol-consent"' in html and 'id="sol-clear"' in html
    assert env.model.calls == []
