"""Catch-up after downtime: Twilio does not resend missed status callbacks, so every 15 minutes (and on startup) the
worker reads the last 24 hours back from the providers. Outbound messages not yet final get their final status and price
here; incoming texts, calls and stored emails are added by hooks the channels register in ``INBOUND``."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from gambit.integrations.http import ProviderError
from gambit.messaging.rules import stamp, utc_naive
from gambit.messaging.secrets import SealError

log = logging.getLogger(__name__)
WINDOW = timedelta(hours=24)
TWILIO_STATUS = {"queued": "queued", "accepted": "queued", "sending": "sending", "sent": "sent", "delivered": "delivered",
                 "undelivered": "undelivered", "failed": "failed"}
INBOUND: list[Callable[..., None]] = []   # (msg, agency_id, client_id, providers, since)
AGENCY_INBOUND: list[Callable[..., None]] = []   # (msg, agency_id, providers): per agency, e.g. its inbound mail bucket


def price_micro(text: Any) -> int | None:
    try:
        return abs(int(Decimal(str(text)) * 1_000_000)) if text not in (None, "") else None
    except InvalidOperation:
        return None


def run(msg: Any) -> None:
    since = utc_naive(msg.now()) - WINDOW
    with msg.crm._reading() as conn:
        clients = [dict(r) for r in conn.execute("SELECT client_id, agency_id FROM messaging_accounts")]
        pending = [dict(r) for r in conn.execute(
            "SELECT id, client_id, agency_id, provider_id FROM messages WHERE direction = 'out' AND channel = 'sms' "
            "AND provider_id <> '' AND (status IN ('queued', 'sending', 'sent') OR price_micro IS NULL) "
            "AND status NOT IN ('cancelled') AND at >= ?", (stamp(since),))]   # only the window Twilio is asked about
    for row in pending:
        try:
            twilio = msg.providers(row["agency_id"], row["client_id"]).twilio
            remote = twilio.get_message(row["provider_id"])
        except (ProviderError, SealError) as error:
            log.warning("Back-fill could not read message %s (%s)", row["id"], type(error).__name__)
            continue
        status = TWILIO_STATUS.get(str(remote.get("status", "")))
        if status:
            with msg.crm.transaction() as conn:
                msg.update_status(conn, row["provider_id"], status, price_micro=price_micro(remote.get("price")))
    for client in clients:
        try:
            providers = msg.providers(client["agency_id"], client["client_id"])
        except SealError:   # a stored token the key cannot open: this client waits, the others go on
            log.warning("Back-fill skipped client %s: its stored Twilio token could not be opened", client["client_id"])
            continue
        for hook in INBOUND:
            try:
                hook(msg, client["agency_id"], client["client_id"], providers, since)
            except (ProviderError, SealError) as error:
                log.warning("Back-fill for client %s failed (%s)", client["client_id"], type(error).__name__)
    with msg.crm._reading() as conn:
        agencies = [r[0] for r in conn.execute("SELECT agency_id FROM agency_messaging WHERE inbound_bucket <> ''")]
    for agency_id in agencies:
        for hook in AGENCY_INBOUND:
            try:
                hook(msg, agency_id, msg.providers(agency_id))
            except (ProviderError, SealError) as error:
                log.warning("Back-fill for agency %s failed (%s)", agency_id, type(error).__name__)
