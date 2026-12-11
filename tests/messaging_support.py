"""Shared setup for the messaging tests: a CRM world plus a MessagingService with fake providers."""

from __future__ import annotations

from contextlib import closing

from agency_support import Clock, make_service, member, setup_two_agencies

from gambit.crm.access import Actor
from gambit.messaging.fakes import FakeAws, FakePush, FakeTwilio
from gambit.messaging.service import MessagingService, Providers


class World:
    def __init__(self, tmp_path, now: str = "2026-11-23T18:00:00+00:00") -> None:   # 10:00 in Los Angeles
        self.clock = Clock(now)
        self.crm = make_service(tmp_path, self.clock)
        self.a, self.b, self.owner, self.owner_b = setup_two_agencies(self.crm)
        self.client = self.crm.create_client(self.owner, self.a, name="Valley Plumbing",
                                             address="1 Main St, Fresno, CA 93721")
        self.twilio, self.aws, self.push = FakeTwilio(), FakeAws(), FakePush()
        self.msg = MessagingService(self.crm, lambda agency_id, client_id=None: Providers(self.twilio, self.aws, self.push))

    def contact(self, **fields) -> int:
        return self.crm.create_contact(self.owner, self.a, self.client, **fields)

    def ready_sms(self, client_id: int | None = None) -> None:
        cid = client_id or self.client
        with closing(self.crm.store.connect()) as conn:
            conn.execute("INSERT INTO messaging_accounts (client_id, agency_id, subaccount_sid, messaging_service_sid, "
                         "a2p_status, updated_at) VALUES (?, ?, 'ACsub', 'MGsvc', 'approved', 'now') "
                         "ON CONFLICT(client_id) DO UPDATE SET a2p_status = 'approved'", (cid, self.a))
            conn.execute("INSERT INTO phone_numbers (agency_id, client_id, number, twilio_sid, created_at) "
                         "VALUES (?, ?, '+15595550000', 'PN1', 'now')", (self.a, cid))

    def ready_email(self, client_id: int | None = None) -> None:
        cid = client_id or self.client
        with closing(self.crm.store.connect()) as conn:
            conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, from_name, status, created_at) "
                         "VALUES (?, ?, 'valleyplumbing.example', 'Valley Plumbing', 'verified', 'now')", (self.a, cid))

    def agent(self, actions) -> Actor:
        return Actor.agent(self.crm.register_agent(self.owner, self.a, name="Bot", purpose="", allowed_actions=actions))

    def staff(self, email="sam@a.com") -> Actor:
        return member(self.crm, self.a, email)

    def rows(self, sql, *args):
        with closing(self.crm.store.connect()) as conn:
            return [dict(r) for r in conn.execute(sql, args)]
