"""/healthz: the always-on server's container check and uptime monitor ask it whether Solwise can read its database (2026-10-18)."""
import sqlite3

from gambit.web.app import create_app


def make_client(tmp_path):
    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"))
    app.config["TESTING"] = True
    return app, app.test_client()


def test_healthz_says_ok_when_the_database_answers(tmp_path):
    _, client = make_client(tmp_path)
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok\n"
    assert response.mimetype == "text/plain"
    assert response.headers["Cache-Control"] == "no-store"


def test_healthz_is_public_so_monitors_need_no_sign_in(tmp_path):
    from gambit.web.app import PRIVATE_ENDPOINTS
    _, client = make_client(tmp_path)
    assert "healthz" not in PRIVATE_ENDPOINTS
    assert client.get("/healthz").status_code == 200


def test_healthz_reports_503_without_detail_when_the_database_cannot_be_read(tmp_path, monkeypatch):
    app, client = make_client(tmp_path)

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error at /data/Gambit/gambit.db")

    monkeypatch.setattr("gambit.web.app.sqlite3.connect", broken)
    response = client.get("/healthz")
    assert response.status_code == 503
    body = response.get_data(as_text=True)
    assert body == "unavailable\n" and "/data" not in body
    assert response.headers["Cache-Control"] == "no-store"
