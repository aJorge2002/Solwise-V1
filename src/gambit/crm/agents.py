"""What an approved agent request does. Each entry re-runs the queued call as the approving member, inside the approval's
transaction, and returns the note shown with the decision. Missing or archived targets are skipped, never an error."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from gambit.crm.access import Actor
from gambit.crm.errors import NotFound

if TYPE_CHECKING:
    from gambit.crm.service import CrmService

Handler = Callable[["CrmService", Actor, int, dict[str, Any]], str]


def _bulk(svc: CrmService, member: Actor, agency_id: int, req: dict[str, Any]) -> str:
    p, client = req["payload"], req["client_id"]
    wanted = p.get("contact_ids", [])
    live = svc.live_contact_ids(member, agency_id, client, wanted)
    skipped = len(wanted) - len(live)
    if not live:
        return f"Nothing to do: all {len(wanted)} contacts are gone or archived."
    add = svc.live_tag_ids(member, agency_id, client, p.get("add_tags", ()))
    remove = svc.live_tag_ids(member, agency_id, client, p.get("remove_tags", ()))
    gone_tags = len(set(p.get("add_tags", ())) | set(p.get("remove_tags", ()))) - len(set(add) | set(remove))
    if not add and not remove and not p.get("archive"):
        return "Nothing to do: the tags it named were deleted."
    done = svc.bulk_update(member, agency_id, client, live, add_tags=add, remove_tags=remove, archive=bool(p.get("archive")))
    return (f"Done for {done} contacts" + (f", {skipped} skipped (deleted or archived)" if skipped else "")
            + (f", {gone_tags} deleted tags left out" if gone_tags else "") + ".")


def _consent(svc: CrmService, member: Actor, agency_id: int, req: dict[str, Any]) -> str:
    p = req["payload"]
    try:
        svc.record_consent(member, agency_id, req["client_id"], p["contact_id"], channel=p["channel"], status=p["status"],
                           source=p["source"], evidence=p["evidence"])
    except NotFound:
        return "Nothing to do: the contact no longer exists."
    return "Consent recorded."


def _archive(svc: CrmService, member: Actor, agency_id: int, req: dict[str, Any]) -> str:
    archived = bool(req["payload"].get("archived", True))
    svc.archive_client(member, agency_id, req["client_id"], archived=archived)
    return "Client archived." if archived else "Client restored."


def _import(svc: CrmService, member: Actor, agency_id: int, req: dict[str, Any]) -> str:
    p = req["payload"]
    out = svc.import_records(member, agency_id, req["client_id"], p.get("records", []), overwrite=bool(p.get("overwrite")),
                             consent_confirmed=bool(p.get("consent_confirmed")), file_name=p.get("file_name", "import.csv"),
                             problems=p.get("problems", []))
    return f"Imported: {out['created']} new, {out['updated']} updated, {len(out['problems'])} problems."


DISPATCH: dict[str, Handler] = {
    "contact.import": _import,
    "contact.bulk_update": _bulk,
    "consent.record": _consent,
    "client.archive": _archive,
}
