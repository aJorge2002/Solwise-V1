"""run.py serves with Waitress (a production server) when it is installed, and falls back to Flask's development server only when asked."""
import sys
import types

import gambit.web.app as appmod


class Spy:
    def __init__(self):
        self.calls = []

    def serve(self, app, **kwargs):
        self.calls.append(kwargs)


def run_main(monkeypatch, tmp_path, argv=(), env=None):
    spy = Spy()
    fake = types.SimpleNamespace(serve=spy.serve)
    monkeypatch.setitem(sys.modules, "waitress", fake)
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    ran = []
    monkeypatch.setattr(appmod.Flask, "run", lambda self, **kw: ran.append(kw))
    code = appmod.main(["--db", str(tmp_path / "live.db"), *argv])
    return code, spy.calls, ran


def test_waitress_serves_on_this_computer_only_with_a_pool_of_threads_and_a_body_cap(monkeypatch, tmp_path):
    code, served, dev = run_main(monkeypatch, tmp_path)
    assert code == 0 and dev == [] and len(served) == 1
    call = served[0]
    assert call["host"] == "127.0.0.1" and call["port"] == 5000
    assert 4 <= call["threads"] <= 16 and call["max_request_body_size"] <= 64 * 1024 * 1024


def test_the_development_server_is_used_only_when_asked_for(monkeypatch, tmp_path):
    code, served, dev = run_main(monkeypatch, tmp_path, env={"GAMBIT_SERVER": "dev"})
    assert code == 0 and served == [] and len(dev) == 1 and dev[0]["host"] == "127.0.0.1"


def test_without_waitress_installed_it_still_starts_on_the_development_server(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "waitress", None)
    ran = []
    monkeypatch.setattr(appmod.Flask, "run", lambda self, **kw: ran.append(kw))
    assert appmod.main(["--db", str(tmp_path / "live.db")]) == 0 and len(ran) == 1


def test_behind_the_tunnel_waitress_keeps_the_https_address_the_visitor_used():
    """A real Waitress server: with GAMBIT_TRUST_PROXY on, X-Forwarded-Proto/Host from the local tunnel must reach the app (the sign-in form was blocked
    as 'not from this Solwise page' when Waitress dropped them)."""
    import http.client
    import threading

    from waitress import create_server

    def wsgi(environ, start_response):
        body = f"{environ['wsgi.url_scheme']}://{environ.get('HTTP_HOST')}".encode()
        start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
        return [body]

    def ask(env):
        server = create_server(wsgi, host="127.0.0.1", port=0, **appmod.waitress_options(env))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", server.effective_port, timeout=5)
            conn.request("GET", "/", headers={"Host": "127.0.0.1:5000", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "solwise.org"})
            return conn.getresponse().read().decode()
        finally:
            server.close()

    assert ask({"GAMBIT_TRUST_PROXY": "1"}) == "https://solwise.org"
    assert ask({}) == "http://127.0.0.1:5000"           # not behind a proxy: forwarded headers are never believed


def test_both_servers_start_the_held_upload_sweeper(monkeypatch, tmp_path):
    """Held files are deleted at their deadline even when nobody uses Solwise (privacy page: "then deleted")."""
    from gambit.web.held_uploads import HeldUploads
    started = []
    monkeypatch.setattr(HeldUploads, "start_sweeper", lambda self, interval=30.0: started.append(interval))
    run_main(monkeypatch, tmp_path)
    run_main(monkeypatch, tmp_path, env={"GAMBIT_SERVER": "dev"})
    assert len(started) == 2 and all(0 < i <= 60 for i in started)
