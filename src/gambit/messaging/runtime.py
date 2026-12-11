"""Builds messaging for the web app: providers per agency and client (real or fake), the webhook dependencies, the
service, the event store and the worker. Channel handlers register in ``HANDLERS`` (kind -> fn(runtime, payload))."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import closing
from datetime import timedelta
from email.message import EmailMessage
from typing import Any

from gambit.crm.service import CrmService
from gambit.messaging import backfill, http, worker as worker_mod
from gambit.messaging.aws import AwsApi
from gambit.messaging.config import MessagingConfig
from gambit.messaging.events import EventStore
from gambit.messaging.fakes import FakeAws, FakePush, FakeTwilio
from gambit.messaging.push import PushApi
from gambit.messaging.rules import utc_naive
from gambit.integrations.http import ProviderError
from gambit.messaging.secrets import SealError, Sealer
from gambit.messaging.service import MessagingService, Providers
from gambit.messaging.twilio import TwilioApi
from gambit.web.hooks_routes import HookDeps

log = logging.getLogger(__name__)
HANDLERS: dict[str, Callable[["MessagingRuntime", dict[str, Any]], "str | None"]] = {}
STATUS_HANDLERS: dict[str, Callable[["MessagingRuntime", dict[str, Any]], None]] = {}   # "message" / "call"


def _status(rt: "MessagingRuntime", form: dict[str, Any]) -> None:
    handler = STATUS_HANDLERS.get("message" if form.get("MessageSid") else "call")
    if handler:
        handler(rt, form)


def _register_channels() -> None:
    from gambit.messaging import calls
    calls.register(HANDLERS)
    if calls.backfill_calls not in backfill.INBOUND:
        backfill.INBOUND.append(calls.backfill_calls)
    from gambit.messaging import outbox, sms
    sms.register(HANDLERS, STATUS_HANDLERS, outbox.SENDERS, outbox.FINDERS, backfill.INBOUND)
    from gambit.messaging import email_inbound
    email_inbound.register(HANDLERS, outbox.SENDERS, backfill.AGENCY_INBOUND)
    from gambit.crm.service import CONTACT_DELETE_HOOKS
    from gambit.messaging import deletes
    deletes.register(CONTACT_DELETE_HOOKS, outbox.MAINTENANCE)
    from gambit.messaging import notify
    notify.register(outbox.MAINTENANCE, CONTACT_DELETE_HOOKS)   # project 6: summaries and reports to the business
    STATUS_HANDLERS["call"] = HANDLERS.pop("call_status")
    HANDLERS["status"] = _status


_register_channels()
HEARTBEAT_LIMIT = timedelta(minutes=2)


class MessagingRuntime:
    def __init__(self, config: MessagingConfig, crm: CrmService, *, opener: Any = None, start_worker: bool = True,
                 environ: Any = None) -> None:
        self.config, self.crm = config, crm
        # 2026-11-24 (connect other apps): "Send to another app" posts go out only in live mode; tests put fakes here
        from gambit.automations import hooks as app_hooks
        self.app_opener: Any = app_hooks.https_opener if config.live else None
        self.app_resolver: Any = None   # None: the system's resolver
        self.app_environ = environ   # None: os.environ (the signing secret)
        self.opener = opener or http.default_opener()
        self.sealer = Sealer(config.key) if config.key else None
        self.fake_twilio, self.fake_aws = (FakeTwilio(), FakeAws()) if not config.live else (None, None)
        self.fake_push = FakePush() if not config.live else None
        self.msg = MessagingService(crm, self.providers)
        self.msg.url = self.url
        self.msg.reply_domain = config.reply_domain
        self.msg.secret = "unsubscribe:" + (config.key or "demo-only-secret")
        self.events = EventStore(crm.store)
        self.worker = worker_mod.Worker(crm.store, self.msg, events=self.events,
                                        retry_event=lambda e: self.handle(e["kind"], e["payload"]),
                                        notify_agency=self.notify_agency)
        if backfill.run not in worker_mod.PERIODIC:
            worker_mod.PERIODIC.append(backfill.run)
        from gambit.messaging import numbers
        if numbers.charge_held not in worker_mod.PERIODIC:   # phase 2: a held number costs every month
            worker_mod.PERIODIC.append(numbers.charge_held)
        from gambit.messaging import a2p as a2p_fees
        if a2p_fees.charge_campaigns not in worker_mod.PERIODIC:   # and an approved texting campaign too
            worker_mod.PERIODIC.append(a2p_fees.charge_campaigns)
        from gambit.messaging import a2p
        worker_mod.PERIODIC[:] = [j for j in worker_mod.PERIODIC if getattr(j, "__name__", "") != "a2p_poll"]

        def a2p_poll(msg: Any) -> None:
            a2p.poll_all(msg, self)
        worker_mod.PERIODIC.append(a2p_poll)
        from gambit.results import report as results_report   # project 6: monthly reports (checked with the 15 minute jobs)
        if results_report.monthly not in worker_mod.PERIODIC:
            worker_mod.PERIODIC.append(results_report.monthly)
        from gambit.results import drafts as results_drafts   # Stage 7: last month's reports drafted on the 1st
        if results_drafts.draft_job not in worker_mod.PERIODIC:
            worker_mod.PERIODIC.append(results_drafts.draft_job)
        from gambit.money import resale   # 2026-11-24 (white label part 2): sign ups expire; usage invoices on the 2nd
        if resale.rebill_and_expire not in worker_mod.PERIODIC:
            worker_mod.PERIODIC.append(resale.rebill_and_expire)
        from gambit.automations import engine as automations   # project 5: due automation steps every tick
        if automations.run_due not in worker_mod.TICK:
            worker_mod.TICK.append(automations.run_due)
        from gambit.messaging import ai_replies   # 2026-11-24: Sol answers texts and chats every tick
        if ai_replies.run_due not in worker_mod.TICK:
            worker_mod.TICK.append(ai_replies.run_due)
        from gambit.automations import agents as ai_agents   # 2026-11-24: agents write their messages every tick
        if ai_agents.run_due not in worker_mod.TICK:
            worker_mod.TICK.append(ai_agents.run_due)
        worker_mod.TICK[:] = [j for j in worker_mod.TICK if getattr(j, "__name__", "") != "app_deliveries"]

        def app_deliveries(msg: Any) -> None:   # right after the automations' due steps, which queue these
            app_hooks.deliver_due(msg.crm, opener=self.app_opener, now=msg.now(), resolver=self.app_resolver,
                                  environ=self.app_environ)
        worker_mod.TICK.append(app_deliveries)
        from gambit.messaging import porting
        worker_mod.PERIODIC[:] = [j for j in worker_mod.PERIODIC if getattr(j, "__name__", "") != "port_poll"]

        def port_poll(msg: Any) -> None:
            porting.poll_all(msg, self)
        worker_mod.PERIODIC.append(port_poll)
        if start_worker:
            self.worker.start()

    @property
    def public_url(self) -> str:
        return self.config.public_url or "http://localhost"

    def url(self, path: str) -> str:
        return self.public_url + path

    # ------------------------------------------------------------------ providers
    def _agency_settings(self, agency_id: int) -> dict[str, str]:
        return self.crm.agency_messaging(agency_id, self.sealer) if self.sealer else {}

    def providers(self, agency_id: int, client_id: int | None = None) -> Providers:
        if not self.config.live:
            return Providers(self.fake_twilio, self.fake_aws, self.fake_push)
        settings = self._agency_settings(agency_id)
        sid, token = settings.get("twilio_sid", ""), settings.get("twilio_token", "")
        if client_id is not None:
            with self.crm._reading() as conn:
                row = conn.execute("SELECT subaccount_sid, subaccount_token FROM messaging_accounts WHERE client_id = ?",
                                   (client_id,)).fetchone()
            if row and row["subaccount_sid"]:
                sid, token = row["subaccount_sid"], self.sealer.open(row["subaccount_token"])
        return Providers(TwilioApi(self.opener, sid, token),
                         AwsApi(self.opener, settings.get("aws_key_id", ""), settings.get("aws_secret", "")),
                         PushApi(self.opener))

    def token_for(self, account_sid: str) -> str | None:
        if not account_sid:
            return None
        if not self.config.live:
            return self.fake_twilio.token if account_sid == self.fake_twilio.sid else None
        with self.crm._reading() as conn:
            sub = conn.execute("SELECT subaccount_token FROM messaging_accounts WHERE subaccount_sid = ?",
                               (account_sid,)).fetchone()
            main = conn.execute("SELECT twilio_token FROM agency_messaging WHERE twilio_sid = ?", (account_sid,)).fetchone()
        sealed = (sub and sub[0]) or (main and main[0])
        return self.sealer.open(sealed) if sealed else None

    def owns(self, conn: Any, account_sid: str, client_id: int) -> bool:
        """Did the Twilio account that signed this webhook (its AccountSid) own this client's number or message?"""
        if not account_sid:
            return False
        if not self.config.live:
            return account_sid == self.fake_twilio.sid
        return conn.execute("SELECT 1 FROM client_accounts c LEFT JOIN messaging_accounts m ON m.client_id = c.id "
                            "LEFT JOIN agency_messaging a ON a.agency_id = c.agency_id WHERE c.id = ? AND "
                            "((m.subaccount_sid <> '' AND m.subaccount_sid = ?) OR (a.twilio_sid <> '' AND a.twilio_sid = ?))",
                            (client_id, account_sid, account_sid)).fetchone() is not None

    def sns_account_ok(self, account: str) -> bool:
        """Is this AWS account id one an agency set as its own (set-messaging --aws-account)?"""
        if not account:
            return False
        with self.crm._reading() as conn:
            return conn.execute("SELECT 1 FROM agency_messaging WHERE aws_account_id = ?", (account,)).fetchone() is not None

    def fetch_cert(self, url: str) -> bytes:
        return http.request(self.opener, "GET", url)[2]

    # ------------------------------------------------------------------ webhooks
    def handle(self, kind: str, payload: dict[str, Any]) -> str | None:
        handler = HANDLERS.get(kind)
        return handler(self, payload) if handler else None

    def hook_deps(self) -> HookDeps:
        return HookDeps(events=self.events, public_url=self.public_url, token_for=self.token_for,
                        fetch_cert=self.fetch_cert, handle=self.handle, runtime=self, sns_account_ok=self.sns_account_ok)

    # ------------------------------------------------------------------ health and alerts
    def heartbeat_stale(self) -> bool:
        with closing(self.crm.store.connect()) as conn:
            row = conn.execute("SELECT heartbeat_at FROM worker_lease WHERE id = 1").fetchone()
        if row is None or not row["heartbeat_at"]:
            return True
        return utc_naive(self.msg.now()) - utc_naive(row["heartbeat_at"]) > HEARTBEAT_LIMIT

    def notify(self, reasons: list[str]) -> None:
        """Every agency hears the same reasons (the older call; the worker uses ``notify_agency``)."""
        with self.crm._reading() as conn:
            agencies = [r[0] for r in conn.execute("SELECT agency_id FROM agency_messaging")]
        for agency_id in agencies:
            self.notify_agency(agency_id, reasons)

    def notify_agency(self, agency_id: int, reasons: list[str]) -> None:
        """Email one agency's owners from that agency's own sender (live); in demo, log only."""
        if not self.config.live:
            log.warning("Messaging alert (demo) for agency %s: %s", agency_id, " ".join(reasons))
            return
        with self.crm._reading() as conn:
            row = conn.execute("SELECT sender_email FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
            owners = [r[0] for r in conn.execute("SELECT email FROM members WHERE agency_id = ? AND role = 'owner'",
                                                 (agency_id,))]
        if row is None or not row["sender_email"]:
            log.warning("Messaging alert for agency %s not emailed: no sending address set", agency_id)
            return
        try:
            aws = self.providers(agency_id).aws
        except SealError:
            log.warning("Messaging alert for agency %s not emailed: its stored keys could not be opened", agency_id)
            return
        for owner in owners:
            mail = EmailMessage()
            mail["From"], mail["To"], mail["Subject"] = row["sender_email"], owner, "Solwise messaging needs a look"
            mail.set_content("\n".join(reasons) + "\n\nDetails: " + self.url("/agency/health"))
            try:
                aws.send_raw(from_=row["sender_email"], to=owner, raw=mail.as_bytes())
            except ProviderError as error:   # an alert that cannot be sent is logged, never raised
                log.warning("Could not email a messaging alert for agency %s (%s)", agency_id, error.code)
