"""Shared setup for the agency CRM tests (project 1): a temp crm.db, a service, two agencies with signed-in members.
(Named agency_support because crm_support.py already holds the CRM-export import fixtures.)"""

from __future__ import annotations

from contextlib import closing

from gambit.crm.access import Actor
from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore


class Clock:
    def __init__(self, now: str = "2026-11-22T12:00:00+00:00") -> None:
        self.now = now

    def __call__(self) -> str:
        return self.now


def make_service(tmp_path, clock: Clock | None = None) -> CrmService:
    return CrmService(CrmStore(tmp_path / "crm.db", clock=clock or Clock()))


def member(svc: CrmService, agency_id: int, email: str, role: str = "staff") -> Actor:
    """Add a member (unless it is the agency's first owner) and sign them in once, returning their actor."""
    if role != "owner":
        svc.add_member(agency_id, email, role)
    user_id = "u-" + email
    svc.memberships_for(user_id, email, True)
    return Actor.user(user_id)


def setup_two_agencies(svc: CrmService):
    a = svc.create_agency("Agency A", "owner@a.com")
    b = svc.create_agency("Agency B", "owner@b.com")
    owner_a = member(svc, a, "owner@a.com", "owner")
    owner_b = member(svc, b, "owner@b.com", "owner")
    return a, b, owner_a, owner_b


def count_rows(svc: CrmService, table: str) -> int:
    with closing(svc.store.connect()) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
