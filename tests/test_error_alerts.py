"""Error page alerts (2026-11-23, owner: "do all four"): when Solwise shows someone an error page, the owner hears about
it by email, at most once an hour, with a count. The email names the page and the kind of error only (never the address
with its query, the visitor or their data). Off unless GAMBIT_ERROR_ALERTS_AGENCY names the agency whose owners hear it."""

from __future__ import annotations

from test_agency_web import AgencyEnv

from gambit.web.error_alerts import ErrorAlerts


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_at_most_one_email_an_hour_with_a_count():
    sent: list[list[str]] = []
    clock = Clock()
    alerts = ErrorAlerts(send=sent.append, clock=clock, run=lambda job: job())
    alerts.record("report_page", "KeyError")
    assert len(sent) == 1 and "report_page" in sent[0][0] and "KeyError" in sent[0][0]
    clock.now += 60
    alerts.record("overview", "ValueError")
    alerts.record("overview", "ValueError")
    assert len(sent) == 1   # quiet for an hour
    clock.now += 3600
    alerts.record("pay_page", "TypeError")
    assert len(sent) == 2 and "3 times" in sent[1][0] and "pay_page" in sent[1][0]


def test_a_failing_send_never_breaks_the_page():
    def boom(_reasons):
        raise RuntimeError("SES down")
    alerts = ErrorAlerts(send=boom, clock=Clock(), run=lambda job: job())
    alerts.record("overview", "ValueError")   # no exception


def test_the_app_reports_an_error_page_without_the_query(tmp_path):
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_ERROR_ALERTS_AGENCY": "1"})
    app = env.app
    app.testing = False   # a real error page, not an exception in the test
    alerts = app.config["ERROR_ALERTS"]
    sent: list[list[str]] = []
    alerts.send, alerts.run = sent.append, (lambda job: job())

    @app.route("/boom-for-test")
    def boom_for_test():
        raise ValueError("secret detail ann@x.example")
    got = app.test_client().get("/boom-for-test?email=ann@x.example")
    assert got.status_code == 500
    assert len(sent) == 1
    text = " ".join(sent[0])
    assert "boom_for_test" in text and "ValueError" in text
    assert "ann@x.example" not in text and "secret detail" not in text


def test_off_without_the_setting(tmp_path):
    env = AgencyEnv(tmp_path)
    assert env.app.config.get("ERROR_ALERTS") is None
