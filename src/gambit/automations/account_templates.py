"""Account templates (2026-11-24, spec docs/superpowers/specs/2026-11-24-account-templates-design.md; GHL calls these
snapshots). A template is one client's setup as JSON, with tags, stages, forms and fields named instead of numbered:
tags, custom fields, pipelines and their stages, forms, booking types (no people), the chat greeting, the review message
(never the review link) and automations. Never contacts, consents, notes, messages, calls, appointments, deals, money,
phone numbers, email domains, calendar people, hook addresses, reporting emails or activity.

Applying one adds what the client is missing, in one transaction, and never changes or deletes what it has: an item with
the same name is skipped and listed. Automations are added off (one "Turn them all on" press later); booking types get
the client's first active calendar person, or stay off without people. Every template, saved, uploaded or built in, is
checked strictly by ``validate``: known keys only, size and count limits, and the same checks as building by hand.
Owner and admin only (``workflow.manage``); agents and staff never; another agency's template is not found."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from gambit.automations import workflows
from gambit.automations.pipelines import DEFAULT_STAGES
from gambit.capture import forms as capture_forms
from gambit.capture.booking import Capture
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import FIELD_TYPES, CrmService, Principal, field_key
from gambit.crm.store import slugify

FORMAT = "solwise.account_template"
VERSION = 1
MAX_BYTES = 256 * 1024
MAX_FILE = MAX_BYTES + 8 * 1024   # the file adds a name and a description around the body
MAX_SAVED = 50
LIMITS = {"tags": 200, "fields": 100, "choices": 50, "pipelines": 10, "stages": 20, "forms": 20, "booking_types": 20,
          "automations": 50}
SECTIONS = (("tags", "Tags"), ("fields", "Custom fields"), ("pipelines", "Pipelines"), ("forms", "Forms"),
            ("booking_types", "Booking types"), ("chat", "Website chat"), ("review", "Review message"),
            ("automations", "Automations"))
BODY_KEYS = ("format", "version", "tags", "fields", "pipelines", "forms", "booking_types", "chat", "review", "automations")
STEP_KEYS: dict[str, tuple[str, ...]] = {
    "text": ("body",), "email": ("subject", "body"), "wait": ("amount", "unit"), "before_appointment": ("hours",),
    "move_stage": ("pipeline", "stage"), **{k: ("tag",) for k in workflows.TAG_STEPS}}
STEP_TEXT = {"body": 1600, "subject": 200}
EMAIL_BODY = 20000
CHAT_LABEL, REVIEW_LABEL = "Website chat", "Review message"
NOT_A_TEMPLATE = "That file is not a Solwise account template."
_BAD_NAME = re.compile(r"[<>\x00-\x1f\x7f]")
_FIELD_KEY = re.compile(r"[a-z0-9](?:[a-z0-9_]{0,98}[a-z0-9])?")   # only keys the store saves unchanged (field_key)
_BATCH = re.compile(r"[0-9a-f]{32}")


# ------------------------------------------------------------------ strict checks
def _shape(obj: Any, allowed: tuple[str, ...], what: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise Invalid(f"{what} is not in the right shape.")
    extra = sorted(str(k) for k in obj if k not in allowed)
    if extra:
        raise Invalid(f"{what} holds something Solwise does not know ({extra[0][:40]}).")
    return obj


def _list(value: Any, what: str, limit: int, *, low: int = 0) -> list[Any]:
    if value is None:
        value = []
    if not isinstance(value, list) or not low <= len(value) <= limit:
        raise Invalid(f"{what}: {low} to {limit} at most." if low else f"{what}: {limit} at most.")
    return value


def _name(value: Any, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise Invalid(f"{what} needs a name of 1 to {limit} characters.")
    text = value.strip()
    if _BAD_NAME.search(text):
        raise Invalid(f"{what} cannot hold < or > or hidden characters in its name.")
    return text


def _text(value: Any, what: str, limit: int, *, plain: bool = False) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value.strip()) > limit or "\x00" in value:
        raise Invalid(f"{what} is {limit} characters at most.")
    if plain and _BAD_NAME.search(value.strip()):
        raise Invalid(f"{what} cannot hold < or > or hidden characters.")
    return value.strip()


def _flag(value: Any, what: str) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        raise Invalid(f"{what} is true or false.")
    return value


def _whole(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Invalid(f"{what} is a whole number.")
    return value


def _unique(names: list[str], what: str) -> None:
    seen: set[str] = set()
    for name in names:
        if name.lower() in seen:
            raise Invalid(f"Two {what} are named {name}.")
        seen.add(name.lower())


def _steps(raw_steps: Any, tags: dict[str, str], stages: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    out = []
    for raw in _list(raw_steps, "An automation's steps", workflows.MAX_STEPS, low=1):
        kind = raw.get("type") if isinstance(raw, dict) else None
        if not isinstance(kind, str):
            raise Invalid("One of the steps is not one Solwise knows.")
        if kind == "send_to_app":
            raise Invalid("Send to another app steps are not kept in templates: the address belongs to one business.")
        if kind not in workflows.STEPS:
            raise Invalid("One of the steps is not one Solwise knows.")
        _shape(raw, ("type",) + STEP_KEYS.get(kind, ()), "A step")
        if kind in workflows.TAG_STEPS:
            tag = tags.get(str(raw.get("tag") or "").strip().lower())
            if tag is None:
                raise Invalid("A step uses a tag the template does not have.")
            out.append({"type": kind, "tag": tag})
            continue
        if kind == "move_stage":
            out.append({"type": kind, **_stage_ref(raw, stages)})
            continue
        for key, limit in STEP_TEXT.items():
            if key in raw:
                _text(raw[key], "A step's text", EMAIL_BODY if kind == "email" and key == "body" else limit)
        for key in ("amount", "hours"):
            if key in raw:
                _whole(raw[key], "A wait")
        out.append(workflows._clean_steps(None, 0, [dict(raw)])[0])   # no tag or stage here: the client is not needed
    return out


def _stage_ref(raw: Any, stages: dict[str, dict[str, str]]) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise Invalid("A stage is named by its pipeline and its stage.")
    pipeline = str(raw.get("pipeline") or "").strip().lower()
    stage = str(raw.get("stage") or "").strip().lower()
    names = stages.get(pipeline)
    if names is None or stage not in names:
        raise Invalid("An automation uses a stage the template does not have.")
    return {"pipeline": names[""], "stage": names[stage]}


def validate(body: Any) -> dict[str, Any]:
    """The template, cleaned, or Invalid. Used for uploads, for saved bodies and for the built in packs. Anything odd
    that slips past the checks (a wrong type deep inside) is the same plain refusal, never a crash."""
    try:
        return _validate(body)
    except (TypeError, ValueError, KeyError, AttributeError):
        raise Invalid(NOT_A_TEMPLATE) from None


def _validate(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise Invalid(NOT_A_TEMPLATE)
    try:
        size = len(json.dumps(body).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        raise Invalid(NOT_A_TEMPLATE) from None
    if size > MAX_BYTES:
        raise Invalid("A template is 256 KB at most.")
    _shape(body, BODY_KEYS, "The template")
    version = body.get("version")
    if body.get("format") != FORMAT or type(version) is not int or version != VERSION:
        raise Invalid("This is not a Solwise account template, or it comes from a newer Solwise.")
    out: dict[str, Any] = {"format": FORMAT, "version": VERSION}

    out["tags"] = [{"name": _name(_shape(t, ("name", "color"), "A tag").get("name"), "A tag", 100),
                    "color": _text(t.get("color"), "A tag's color", 20, plain=True)}
                   for t in _list(body.get("tags"), "Tags", LIMITS["tags"])]
    _unique([t["name"] for t in out["tags"]], "tags")
    tags = {t["name"].lower(): t["name"] for t in out["tags"]}

    out["fields"] = []
    for f in _list(body.get("fields"), "Custom fields", LIMITS["fields"]):
        _shape(f, ("key", "label", "type", "choices"), "A custom field")
        key = f.get("key")
        if not isinstance(key, str) or not _FIELD_KEY.fullmatch(key) or field_key(key) != key:
            raise Invalid("A custom field's key is lowercase letters, digits and _ only, with no _ at either end.")
        if not isinstance(f.get("type"), str) or f.get("type") not in FIELD_TYPES:
            raise Invalid("A custom field's type is not one Solwise knows.")
        choices = [_name(c, "A choice", 100) for c in _list(f.get("choices"), "Choices", LIMITS["choices"])]
        if f["type"] == "choice" and not choices:
            raise Invalid("A choice field needs its choices.")
        out["fields"].append({"key": key, "label": _name(f.get("label"), "A custom field", 100), "type": f["type"],
                              "choices": choices})
    _unique([f["key"] for f in out["fields"]], "custom fields")
    labels = {f["key"]: f["label"] for f in out["fields"]}

    out["pipelines"], stages = [], {}
    for p in _list(body.get("pipelines"), "Pipelines", LIMITS["pipelines"]):
        _shape(p, ("name", "stages"), "A pipeline")
        name = _name(p.get("name"), "A pipeline", 60)
        rows = []
        for s in _list(p.get("stages"), "A pipeline's stages", LIMITS["stages"], low=1):
            _shape(s, ("name", "kind"), "A stage")
            kind = "open" if s.get("kind") is None else s.get("kind")
            if not isinstance(kind, str) or kind not in ("open", "won", "lost"):
                raise Invalid("A stage is open, won or lost.")
            rows.append({"name": _name(s.get("name"), "A stage", 60), "kind": kind})
        _unique([s["name"] for s in rows], "stages in one pipeline")
        out["pipelines"].append({"name": name, "stages": rows})
        stages[name.lower()] = {"": name, **{s["name"].lower(): s["name"] for s in rows}}
    _unique([p["name"] for p in out["pipelines"]], "pipelines")

    out["forms"] = []
    for f in _list(body.get("forms"), "Forms", LIMITS["forms"]):
        _shape(f, ("name", "fields", "sms_text", "thank_you"), "A form")
        fields, keys = [], []
        for field in _list(f.get("fields"), "A form's fields", capture_forms.MAX_FIELDS, low=1):
            _shape(field, ("key", "label", "required"), "A form field")
            key = field.get("key")
            if not isinstance(key, str):
                raise Invalid("A form asks for a field the template does not have.")
            if key in capture_forms.STANDARD:
                default = capture_forms.STANDARD[key]
            elif key.startswith("field:") and key[6:] in labels:
                default = labels[key[6:]]
            else:
                raise Invalid("A form asks for a field the template does not have.")
            label = _text(field.get("label"), "A form field's label", 80, plain=True) or default
            keys.append(key)
            fields.append({"key": key, "label": label, "required": _flag(field.get("required"), "Required")})
        _unique(keys, "fields in one form")
        if not set(keys) & {"email", "phone"}:
            raise Invalid("A form needs an email or a phone field, so the business can answer.")
        out["forms"].append({"name": _name(f.get("name"), "A form", 80), "fields": fields,
                             "sms_text": _text(f.get("sms_text"), "A form's text opt in", 300),
                             "thank_you": _text(f.get("thank_you"), "A form's thank you", 500)})
    _unique([f["name"] for f in out["forms"]], "forms")
    form_names = {f["name"].lower(): f["name"] for f in out["forms"]}

    out["booking_types"] = []
    defaults = {"minutes": 60, "notice_minutes": 120, "buffer_minutes": 15, "days_ahead": 30}
    for b in _list(body.get("booking_types"), "Booking types", LIMITS["booking_types"]):
        _shape(b, ("name", "description", *defaults, "confirm_first"), "A booking type")
        numbers = {k: _whole(b.get(k, d), "A booking time") for k, d in defaults.items()}
        out["booking_types"].append({"name": _name(b.get("name"), "A booking type", 80),
                                     "description": _text(b.get("description"), "A booking's description", 300),
                                     **Capture._type_values(**numbers),
                                     "confirm_first": _flag(b.get("confirm_first"), "Confirm first")})
    _unique([b["name"] for b in out["booking_types"]], "booking types")

    chat = body.get("chat")
    out["chat"] = None if chat is None else {"on": _flag(_shape(chat, ("on", "greeting"), "The chat").get("on"), "Chat on"),
                                             "greeting": _text(chat.get("greeting"), "The chat greeting", 300)}
    review = body.get("review")
    out["review"] = None if review is None else {
        "message": _text(_shape(review, ("message",), "The review message").get("message"), "The review message", 600)}

    out["automations"] = []
    for a in _list(body.get("automations"), "Automations", LIMITS["automations"]):
        _shape(a, ("name", "trigger", "form", "stage", "steps"), "An automation")
        trigger = a.get("trigger")
        if not isinstance(trigger, str) or trigger not in workflows.TRIGGERS:
            raise Invalid("An automation starts in a way Solwise does not know.")
        form = stage = None
        if trigger == "form" and a.get("form") is not None:
            form = form_names.get(a["form"].strip().lower()) if isinstance(a["form"], str) else None
            if form is None:
                raise Invalid("An automation starts on a form the template does not have.")
        elif trigger == "stage":
            stage = _stage_ref(a.get("stage"), stages)
        if (a.get("form") is not None and trigger != "form") or (a.get("stage") is not None and trigger != "stage"):
            raise Invalid("An automation names a form or stage its start does not use.")
        out["automations"].append({"name": _name(a.get("name"), "An automation", 80), "trigger": trigger, "form": form,
                                   "stage": stage, "steps": _steps(a.get("steps"), tags, stages)})
    _unique([a["name"] for a in out["automations"]], "automations")
    return out


def read_file(data: bytes) -> tuple[str, str, dict[str, Any]]:
    """(name, description, body) from an uploaded file, or Invalid. Nothing else in the file is accepted."""
    if not data or len(data) > MAX_FILE:
        raise Invalid("A template file is 256 KB at most." if data else NOT_A_TEMPLATE)
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Invalid(NOT_A_TEMPLATE) from None
    _shape(raw, ("format", "version", "name", "description", "body"), "The file")
    if raw.get("format") != FORMAT or type(raw.get("version")) is not int or raw.get("version") != VERSION:
        raise Invalid(NOT_A_TEMPLATE)
    return (_name(raw.get("name"), "A template", 80), _text(raw.get("description"), "A description", 300, plain=True),
            validate(raw.get("body")))


def to_file(name: str, description: str, body: dict[str, Any]) -> bytes:
    """Compact, so any body that passes ``validate`` (measured with spaces) downloads within ``MAX_FILE`` and uploads again."""
    return json.dumps({"format": FORMAT, "version": VERSION, "name": name, "description": description, "body": body},
                      separators=(",", ":")).encode("utf-8")


# ------------------------------------------------------------------ reading a client's setup
def _first_by_name(rows: list[Any], notes: list[str], what: str) -> list[Any]:
    kept, seen = [], set()
    for row in rows:
        if row["name"].lower() in seen:
            notes.append(f"Two {what} are named {row['name']}: only the first is kept.")
            continue
        seen.add(row["name"].lower())
        kept.append(row)
    return kept


def _capture(conn: sqlite3.Connection, client_id: int) -> tuple[dict[str, Any], list[str]]:
    notes: list[str] = []
    tags = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM tags WHERE client_id = ?", (client_id,))}
    field_rows = conn.execute("SELECT * FROM custom_fields WHERE client_id = ? ORDER BY position, id", (client_id,)).fetchall()
    field_keys = {r["id"]: r["key"] for r in field_rows}
    pipes = _first_by_name(conn.execute("SELECT * FROM pipelines WHERE client_id = ? ORDER BY id", (client_id,)).fetchall(),
                           notes, "pipelines")
    stage_names: dict[int, dict[str, str]] = {}
    body_pipes = []
    for p in pipes:
        rows = conn.execute("SELECT * FROM pipeline_stages WHERE pipeline_id = ? ORDER BY position, id", (p["id"],)).fetchall()
        body_pipes.append({"name": p["name"], "stages": [{"name": s["name"], "kind": s["kind"]} for s in rows]})
        stage_names.update({s["id"]: {"pipeline": p["name"], "stage": s["name"]} for s in rows})
    form_rows = _first_by_name(conn.execute("SELECT * FROM forms WHERE client_id = ? ORDER BY id", (client_id,)).fetchall(),
                               notes, "forms")
    forms_out, form_names = [], {}
    for f in form_rows:
        fields = []
        for field in json.loads(f["fields"]):
            key = str(field.get("key", ""))
            if key.startswith("field:"):
                found = field_keys.get(int(key[6:]) if key[6:].isdigit() else 0)
                if found is None:
                    continue   # a custom field deleted since: the form simply no longer asks for it
                key = f"field:{found}"
            fields.append({"key": key, "label": field.get("label", ""), "required": bool(field.get("required"))})
        forms_out.append({"name": f["name"], "fields": fields, "sms_text": f["sms_text"], "thank_you": f["thank_you"]})
        form_names[f["id"]] = f["name"]
    types = _first_by_name(conn.execute("SELECT * FROM booking_types WHERE client_id = ? ORDER BY id", (client_id,)).fetchall(),
                           notes, "booking types")
    chat = conn.execute("SELECT chat_on, chat_greeting FROM capture_settings WHERE client_id = ?", (client_id,)).fetchone()
    review = conn.execute("SELECT message FROM review_settings WHERE client_id = ?", (client_id,)).fetchone()
    flows = []
    for wf in _first_by_name(conn.execute("SELECT * FROM workflows WHERE client_id = ? ORDER BY id", (client_id,)).fetchall(),
                             notes, "automations"):
        flow = _capture_flow(wf, tags, stage_names, form_names)
        if isinstance(flow, str):
            notes.append(f"{wf['name']} is left out: {flow}")
        else:
            flows.append(flow)
    raw = {"format": FORMAT, "version": VERSION,
           "tags": [{"name": r["name"], "color": r["color"]} for r in conn.execute(
               "SELECT name, color FROM tags WHERE client_id = ? ORDER BY lower(name), id", (client_id,))],
           "fields": [{"key": r["key"], "label": r["label"], "type": r["type"], "choices": json.loads(r["choices"])}
                      for r in field_rows],
           "pipelines": body_pipes, "forms": forms_out,
           "booking_types": [{"name": t["name"], "description": t["description"], "minutes": t["minutes"],
                              "notice_minutes": t["notice_minutes"], "buffer_minutes": t["buffer_minutes"],
                              "days_ahead": t["days_ahead"], "confirm_first": bool(t["confirm_first"])} for t in types],
           "chat": {"on": bool(chat["chat_on"]), "greeting": chat["chat_greeting"]} if chat else None,
           "review": {"message": review["message"]} if review and review["message"] else None,
           "automations": flows}
    return _keep_valid(raw, notes), notes


_ITEM = {"tags": ("The tag", "name"), "fields": ("The custom field", "label"), "pipelines": ("The pipeline", "name"),
         "forms": ("The form", "name"), "booking_types": ("The booking type", "name"),
         "automations": ("The automation", "name")}


def _keep_valid(raw: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    """The captured setup, cleaned. Live data was made by older builders and by hand, so when the whole fails the
    strict check, it is checked item by item in ``validate``'s order: an item that would fail is left out with a note
    naming it (a form simply stops asking for a field left out), and the save goes ahead with the rest."""
    try:
        return validate(raw)
    except Invalid:
        pass
    kept: dict[str, Any] = {"format": FORMAT, "version": VERSION}
    for key, label in SECTIONS:
        if key not in _ITEM:   # the chat and the review message: one each
            kept[key] = raw.get(key)
            try:
                validate(kept)
            except Invalid as e:
                kept[key] = None
                notes.append(f"The {label.lower()} is left out: {e}")
            continue
        kept[key] = []
        what, name_key = _ITEM[key]
        for item in raw.get(key) or []:
            if key == "forms":
                keys = {f["key"] for f in kept["fields"]}
                item = dict(item, fields=[x for x in item["fields"]
                                          if not str(x.get("key", "")).startswith("field:") or x["key"][6:] in keys])
            kept[key].append(item)
            try:
                validate(kept)
            except Invalid as e:
                kept[key].pop()
                notes.append(f"{what} {str(item.get(name_key) or item.get('key') or '')[:80]} is left out: {e}")
    return validate(kept)


def _capture_flow(wf: sqlite3.Row, tags: dict[int, str], stages: dict[int, dict[str, str]],
                  forms: dict[int, str]) -> dict[str, Any] | str:
    """The automation with names for ids, or why it cannot be kept."""
    flow: dict[str, Any] = {"name": wf["name"], "trigger": wf["trigger"], "form": None, "stage": None, "steps": []}
    if wf["trigger"] == "form" and wf["trigger_ref"] is not None:
        flow["form"] = forms.get(wf["trigger_ref"])
        if flow["form"] is None:
            return "its form is gone."
    if wf["trigger"] == "stage":
        flow["stage"] = stages.get(wf["trigger_ref"])
        if flow["stage"] is None:
            return "its stage is gone."
    for step in json.loads(wf["steps"]):
        kind = step.get("type")
        if kind == "send_to_app":
            return "Send to another app sends to one business's address, so it is not kept in templates."
        if kind in workflows.TAG_STEPS:
            if step.get("tag_id") not in tags:
                return "a tag it uses is gone."
            flow["steps"].append({"type": kind, "tag": tags[step["tag_id"]]})
        elif kind == "move_stage":
            if step.get("stage_id") not in stages:
                return "a stage it uses is gone."
            flow["steps"].append({"type": kind, **stages[step["stage_id"]]})
        else:
            flow["steps"].append(step)
    return flow


def _require(p: Principal) -> None:
    workflows._require_manage(p)


def capture(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> dict[str, Any]:
    """The client's setup as a template body (setup only; names, never ids)."""
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        _require(p)
        return _capture(conn, client_id)[0]
    return crm._read(actor, agency_id, go, client_id=client_id)


def capture_notes(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> list[str]:
    """What a capture leaves out, and why."""
    def go(conn: sqlite3.Connection, p: Principal) -> list[str]:
        _require(p)
        return _capture(conn, client_id)[1]
    return crm._read(actor, agency_id, go, client_id=client_id)


# ------------------------------------------------------------------ applying
def _empty() -> dict[str, list[str]]:
    return {key: [] for key, _label in SECTIONS}


def _first_person(conn: sqlite3.Connection, client_id: int) -> sqlite3.Row | None:
    """The calendar person new booking types get: the client's first active one."""
    return conn.execute("SELECT id, name FROM calendar_people WHERE client_id = ? AND active = 1 ORDER BY id LIMIT 1",
                        (client_id,)).fetchone()


def _plan(conn: sqlite3.Connection, client_id: int, body: dict[str, Any]) -> dict[str, Any]:
    """What applying ``body`` adds and skips (same names), without writing. ``booking_person`` is who new booking
    types will book with (they go live at once), or None (they come in off)."""
    added, skipped, notes = _empty(), _empty(), []
    have_tags = {r[0].lower() for r in conn.execute("SELECT name FROM tags WHERE client_id = ?", (client_id,))}
    have_fields = {field_key(r[0]) for r in conn.execute("SELECT key FROM custom_fields WHERE client_id = ?", (client_id,))}
    have_pipes: dict[str, set[str]] = {}
    for r in conn.execute("SELECT p.name AS pipe, s.name AS stage FROM pipelines p LEFT JOIN pipeline_stages s ON "
                          "s.pipeline_id = p.id WHERE p.client_id = ? ORDER BY p.id", (client_id,)):
        have_pipes.setdefault(r["pipe"].lower(), set()).add((r["stage"] or "").lower())
    have = {table: {r[0].lower() for r in conn.execute(f"SELECT name FROM {table} WHERE client_id = ?", (client_id,))}
            for table in ("forms", "booking_types", "workflows")}
    for t in body["tags"]:
        (skipped if t["name"].lower() in have_tags else added)["tags"].append(t["name"])
    for f in body["fields"]:
        (skipped if field_key(f["key"]) in have_fields else added)["fields"].append(f["label"])
    for p in body["pipelines"]:
        (skipped if p["name"].lower() in have_pipes else added)["pipelines"].append(p["name"])
    for f in body["forms"]:
        (skipped if f["name"].lower() in have["forms"] else added)["forms"].append(f["name"])
    for b in body["booking_types"]:
        (skipped if b["name"].lower() in have["booking_types"] else added)["booking_types"].append(b["name"])
    if body["chat"] is not None:
        row = conn.execute("SELECT 1 FROM capture_settings WHERE client_id = ?", (client_id,)).fetchone()
        (skipped if row else added)["chat"].append(CHAT_LABEL)
    if body["review"] is not None:
        row = conn.execute("SELECT message FROM review_settings WHERE client_id = ?", (client_id,)).fetchone()
        (skipped if row and row["message"] else added)["review"].append(REVIEW_LABEL)
    for a in body["automations"]:
        if a["name"].lower() in have["workflows"]:
            skipped["automations"].append(a["name"])
            continue
        refs = ([a["stage"]] if a["stage"] else []) + [s for s in a["steps"] if s["type"] == "move_stage"]
        missing = next((r for r in refs if r["pipeline"].lower() in have_pipes
                        and r["stage"].lower() not in have_pipes[r["pipeline"].lower()]), None)
        if missing is not None:
            skipped["automations"].append(a["name"])
            notes.append(f"{a['name']} was not added: this client's {missing['pipeline']} pipeline has no "
                         f"{missing['stage']} stage.")
            continue
        added["automations"].append(a["name"])
    person = _first_person(conn, client_id)
    return {"added": added, "skipped": skipped, "notes": notes, "booking_person": person["name"] if person else None}


def preview(crm: CrmService, actor: Actor, agency_id: int, client_id: int, body: dict[str, Any]) -> dict[str, Any]:
    clean = validate(body)

    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        _require(p)
        return _plan(conn, client_id, clean)
    return crm._read(actor, agency_id, go, client_id=client_id)


def _log(crm: CrmService, conn: sqlite3.Connection, agency_id: int, client_id: int, batch: str, actor: Actor,
         target: str, target_id: int | None, summary: str) -> None:
    crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="template.apply",
             target_type=target, target_id=target_id, summary=summary)


def _fresh_slug(conn: sqlite3.Connection, table: str, client_id: int, name: str, fallback: str) -> str:
    root = slugify(name) or fallback
    slug, n = root, 1
    while conn.execute(f"SELECT 1 FROM {table} WHERE client_id = ? AND slug = ?", (client_id, slug)).fetchone():
        n += 1
        slug = f"{root[:36]}-{n}"
    return slug


def _apply(crm: CrmService, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
           body: dict[str, Any], name: str) -> dict[str, Any]:
    plan = _plan(conn, client_id, body)
    added, now = plan["added"], crm._now()
    for t in body["tags"]:
        if t["name"] in added["tags"]:
            crm._insert_tag(conn, batch, actor, agency_id, client_id, t["name"], t["color"])
    tag_ids = {r["name"].lower(): r["id"] for r in conn.execute("SELECT id, name FROM tags WHERE client_id = ?", (client_id,))}
    for f in body["fields"]:
        if f["label"] in added["fields"] and field_key(f["key"]) not in {r[0] for r in conn.execute(
                "SELECT key FROM custom_fields WHERE client_id = ?", (client_id,))}:
            crm._insert_field(conn, batch, actor, agency_id, client_id, f["key"], f["label"], f["type"], f["choices"])
    field_ids = {field_key(r["key"]): r["id"] for r in conn.execute("SELECT id, key FROM custom_fields WHERE client_id = ?",
                                                                    (client_id,))}
    for p in body["pipelines"]:
        if p["name"] in added["pipelines"]:
            pid = int(conn.execute("INSERT INTO pipelines (agency_id, client_id, name, created_at) VALUES (?, ?, ?, ?)",
                                   (agency_id, client_id, p["name"], now)).lastrowid)
            for position, s in enumerate(p["stages"]):
                conn.execute("INSERT INTO pipeline_stages (pipeline_id, client_id, name, position, kind) VALUES (?, ?, ?, ?, ?)",
                             (pid, client_id, s["name"], position, s["kind"]))
            _log(crm, conn, agency_id, client_id, batch, actor, "pipeline", pid, f"Pipeline {p['name']}")
    stage_ids: dict[tuple[str, str], int] = {}
    for r in conn.execute("SELECT s.id, s.name, p.name AS pipe FROM pipeline_stages s JOIN pipelines p ON p.id = s.pipeline_id "
                          "WHERE s.client_id = ? ORDER BY p.id DESC, s.id DESC", (client_id,)):
        stage_ids[(r["pipe"].lower(), r["name"].lower())] = r["id"]   # the first pipeline of a name wins
    for f in body["forms"]:
        if f["name"] not in added["forms"]:
            continue
        fields = [dict(x, key=f"field:{field_ids[field_key(x['key'][6:])]}") if x["key"].startswith("field:") else dict(x)
                  for x in f["fields"]]
        clean = capture_forms._clean_fields(conn, client_id, fields)
        form = int(conn.execute("INSERT INTO forms (agency_id, client_id, slug, name, fields, sms_text, thank_you, created_at) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (agency_id, client_id, _fresh_slug(conn, "forms", client_id, f["name"], "form"), f["name"],
                                 json.dumps(clean), f["sms_text"], f["thank_you"], now)).lastrowid)
        _log(crm, conn, agency_id, client_id, batch, actor, "form", form, f"Form {f['name']}")
    form_ids = {r["name"].lower(): r["id"] for r in conn.execute("SELECT id, name FROM forms WHERE client_id = ? ORDER BY id "
                                                                 "DESC", (client_id,))}
    person = _first_person(conn, client_id)
    for b in body["booking_types"]:
        if b["name"] not in added["booking_types"]:
            continue
        people = [int(person[0])] if person else []
        type_id = int(conn.execute(
            "INSERT INTO booking_types (agency_id, client_id, slug, name, description, minutes, notice_minutes, buffer_minutes, "
            "days_ahead, confirm_first, people, active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (agency_id, client_id, _fresh_slug(conn, "booking_types", client_id, b["name"], "booking"), b["name"],
             b["description"], b["minutes"], b["notice_minutes"], b["buffer_minutes"], b["days_ahead"],
             int(b["confirm_first"]), json.dumps(people), int(bool(people)), now)).lastrowid)
        _log(crm, conn, agency_id, client_id, batch, actor, "booking_type", type_id,
             f"Booking {b['name']}" + ("" if people else " (off until a person can be booked)"))
    if added["chat"]:
        conn.execute("INSERT INTO capture_settings (client_id, agency_id, chat_on, chat_greeting, updated_at) VALUES "
                     "(?, ?, ?, ?, ?)", (client_id, agency_id, int(body["chat"]["on"]), body["chat"]["greeting"], now))
        _log(crm, conn, agency_id, client_id, batch, actor, "chat", None, "Website chat set up")
    if added["review"]:
        conn.execute("INSERT INTO review_settings (client_id, agency_id, review_link, message, updated_at) VALUES "
                     "(?, ?, '', ?, ?) ON CONFLICT(client_id) DO UPDATE SET message = excluded.message, "
                     "updated_at = excluded.updated_at", (client_id, agency_id, body["review"]["message"], now))
        _log(crm, conn, agency_id, client_id, batch, actor, "review", None, "Review message set")
    flow_ids = []
    for a in body["automations"]:
        if a["name"] not in added["automations"]:
            continue
        steps = []
        for s in a["steps"]:
            if s["type"] in workflows.TAG_STEPS:
                steps.append({"type": s["type"], "tag_id": tag_ids[s["tag"].lower()]})
            elif s["type"] == "move_stage":
                steps.append({"type": "move_stage", "stage_id": stage_ids[(s["pipeline"].lower(), s["stage"].lower())]})
            else:
                steps.append(dict(s))
        ref = (form_ids[a["form"].lower()] if a["form"] else None) if a["trigger"] == "form" else \
            stage_ids[(a["stage"]["pipeline"].lower(), a["stage"]["stage"].lower())] if a["trigger"] == "stage" else None
        clean = workflows._clean_steps(conn, client_id, steps)
        ref = workflows._check_trigger(conn, client_id, a["trigger"], ref)
        wf = int(conn.execute("INSERT INTO workflows (agency_id, client_id, name, trigger, trigger_ref, steps, active, "
                              "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
                              (agency_id, client_id, a["name"], a["trigger"], ref, json.dumps(clean), now, now)).lastrowid)
        _log(crm, conn, agency_id, client_id, batch, actor, "workflow", wf, f"Automation {a['name']} (off)")
        flow_ids.append(wf)
    total_added = sum(len(v) for v in added.values())
    total_skipped = sum(len(v) for v in plan["skipped"].values())
    _log(crm, conn, agency_id, client_id, batch, actor, "account_template", None,
         f"Applied {name or 'a template'}: added {total_added}, skipped {total_skipped}")
    return plan | {"batch": batch, "workflow_ids": flow_ids, "booking_off": bool(added["booking_types"]) and person is None}


def apply(crm: CrmService, actor: Actor, agency_id: int, client_id: int, body: dict[str, Any], *,
          name: str = "") -> dict[str, Any]:
    """Add what the client is missing, in one transaction (the caller's, if one is open). Returns the report:
    ``added`` and ``skipped`` names per section, ``notes``, the ``batch`` and the new automations' ids (all off)."""
    clean = validate(body)

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> dict[str, Any]:
        _require(p)
        return _apply(crm, conn, batch, actor, agency_id, client_id, clean, name)
    return crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go)


def _batch_flows(conn: sqlite3.Connection, agency_id: int, client_id: int, batch: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT w.id, w.name, w.active FROM activity a JOIN workflows w ON w.id = a.target_id AND w.client_id = a.client_id "
        "WHERE a.batch_id = ? AND a.agency_id = ? AND a.client_id = ? AND a.action = 'template.apply' AND "
        "a.target_type = 'workflow' ORDER BY w.id", (batch, agency_id, client_id))]


def added_in(crm: CrmService, actor: Actor, agency_id: int, client_id: int, batch: str) -> list[dict[str, Any]]:
    """The automations one apply added (that still exist), with whether each is on."""
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        _require(p)
        return _batch_flows(conn, agency_id, client_id, batch) if _BATCH.fullmatch(batch or "") else []
    return crm._read(actor, agency_id, go, client_id=client_id)


def turn_on_added(crm: CrmService, actor: Actor, agency_id: int, client_id: int, batch: str) -> int:
    """The "Turn them all on" button: turns on only the automations that apply added and are still off."""
    if not _BATCH.fullmatch(batch or ""):
        raise Invalid("Solwise does not know that template apply.")

    def go(conn: sqlite3.Connection, run_batch: str, p: Principal) -> int:
        _require(p)
        done = 0
        for flow in _batch_flows(conn, agency_id, client_id, batch):
            if flow["active"]:
                continue
            conn.execute("UPDATE workflows SET active = 1, updated_at = ? WHERE id = ? AND client_id = ?",
                         (crm._now(), flow["id"], client_id))
            crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=run_batch, actor=str(actor),
                     action="workflow.manage", target_type="workflow", target_id=flow["id"], summary=f"Turned on {flow['name']}")
            done += 1
        return done
    return int(crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go) or 0)


# ------------------------------------------------------------------ saved templates (per agency)
def _saved_row(conn: sqlite3.Connection, agency_id: int, template_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM account_templates WHERE id = ? AND agency_id = ?", (template_id, agency_id)).fetchone()
    if row is None:
        raise NotFound()
    return row


def _check_name(conn: sqlite3.Connection, agency_id: int, name: str, skip: int | None = None) -> None:
    if conn.execute("SELECT 1 FROM account_templates WHERE agency_id = ? AND lower(name) = lower(?) AND id IS NOT ?",
                    (agency_id, name, skip)).fetchone():
        raise Invalid("A template with that name already exists. Pick another name.")


def _insert_saved(crm: CrmService, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int | None,
                  name: str, description: str, body: dict[str, Any]) -> int:
    if conn.execute("SELECT COUNT(*) FROM account_templates WHERE agency_id = ?", (agency_id,)).fetchone()[0] >= MAX_SAVED:
        raise Invalid(f"An agency keeps {MAX_SAVED} templates at most. Delete one first.")
    _check_name(conn, agency_id, name)
    text = json.dumps(body)
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise Invalid("A template is 256 KB at most.")
    now = crm._now()
    tid = int(conn.execute("INSERT INTO account_templates (agency_id, name, description, body, version, created_by, "
                           "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (agency_id, name, description, text, VERSION, str(actor), now, now)).lastrowid)
    crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="template.create",
             target_type="account_template", target_id=tid, summary=f"Saved {name}")
    return tid


def save_from_client(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, name: str,
                     description: str = "") -> int:
    name, description = _name(name, "A template", 80), _text(description, "A description", 300, plain=True)

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        _require(p)
        return _insert_saved(crm, conn, batch, actor, agency_id, client_id, name, description, _capture(conn, client_id)[0])
    return crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go)


def save_upload(crm: CrmService, actor: Actor, agency_id: int, *, name: str, description: str, body: Any) -> int:
    name, description = _name(name, "A template", 80), _text(description, "A description", 300, plain=True)
    clean = validate(body)

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        _require(p)
        return _insert_saved(crm, conn, batch, actor, agency_id, None, name, description, clean)
    return crm._run(actor, agency_id, "workflow.manage", apply=go)


def rename_saved(crm: CrmService, actor: Actor, agency_id: int, template_id: int, *, name: str, description: str) -> None:
    name, description = _name(name, "A template", 80), _text(description, "A description", 300, plain=True)

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _require(p)
        _saved_row(conn, agency_id, template_id)
        _check_name(conn, agency_id, name, template_id)
        conn.execute("UPDATE account_templates SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                     (name, description, crm._now(), template_id))
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="template.create",
                 target_type="account_template", target_id=template_id, summary=f"Renamed {name}")
    crm._run(actor, agency_id, "workflow.manage", apply=go)


def delete_saved(crm: CrmService, actor: Actor, agency_id: int, template_id: int) -> None:
    """Clients already set up from it keep what they have."""
    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _require(p)
        row = _saved_row(conn, agency_id, template_id)
        conn.execute("DELETE FROM account_templates WHERE id = ?", (template_id,))
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="template.create",
                 target_type="account_template", target_id=template_id, summary=f"Deleted {row['name']}")
    crm._run(actor, agency_id, "workflow.manage", apply=go)


def _counts(body: dict[str, Any]) -> dict[str, int]:
    return {key: len(body.get(key) or []) for key in ("tags", "pipelines", "forms", "booking_types", "automations")}


def list_saved(crm: CrmService, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        _require(p)
        rows = conn.execute("SELECT * FROM account_templates WHERE agency_id = ? ORDER BY lower(name), id", (agency_id,))
        return [{k: r[k] for k in ("id", "name", "description", "created_at", "updated_at")} |
                {"counts": _counts(json.loads(r["body"]))} for r in rows]
    return crm._read(actor, agency_id, go)


def get_saved(crm: CrmService, actor: Actor, agency_id: int, template_id: int) -> dict[str, Any]:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        _require(p)
        row = _saved_row(conn, agency_id, template_id)
        return dict(row) | {"body": validate(json.loads(row["body"]))}
    return crm._read(actor, agency_id, go)


def body_for(crm: CrmService, actor: Actor, agency_id: int, ref: str) -> tuple[str, dict[str, Any]]:
    """(name, body) for ``pack:<key>`` or ``saved:<id>``; anything else is not found."""
    kind, _, key = (ref or "").partition(":")
    if kind == "saved" and key.isascii() and key.isdigit() and len(key) < 19:
        got = get_saved(crm, actor, agency_id, int(key))
        return got["name"], got["body"]
    if kind == "pack" and key in PACKS:
        crm._read(actor, agency_id, lambda conn, p: _require(p))
        return PACKS[key]["name"], PACKS[key]["body"]
    raise NotFound()


def choices(crm: CrmService, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
    """Every template this member may apply: the ready packs, then the agency's saved ones."""
    saved = list_saved(crm, actor, agency_id)
    return ([{"ref": f"pack:{k}", "name": p["name"], "description": p["description"], "kind": "pack",
              "counts": _counts(p["body"])} for k, p in PACKS.items()] +
            [{"ref": f"saved:{t['id']}", "name": t["name"], "description": t["description"], "kind": "saved",
              "counts": t["counts"]} for t in saved])


# ------------------------------------------------------------------ ready packs, built from the ready made automations
def _ready(key: str, *, form: str | None = None, stage: dict[str, str] | None = None) -> dict[str, Any]:
    t = workflows.TEMPLATES[key]
    return {"name": t["name"], "trigger": t["trigger"], "form": form if t["trigger"] == "form" else None,
            "stage": stage if t["trigger"] == "stage" else None, "steps": json.loads(json.dumps(t["steps"]))}


def _pack(*, pipeline: str, stages: tuple[tuple[str, str], ...], tags: tuple[str, ...], form: str, booking: dict[str, Any],
          ready: tuple[str, ...]) -> dict[str, Any]:
    quote = {"pipeline": pipeline, "stage": "Quote sent"}
    return validate({
        "format": FORMAT, "version": VERSION, "tags": [{"name": t, "color": ""} for t in tags], "fields": [],
        "pipelines": [{"name": pipeline, "stages": [{"name": n, "kind": k} for n, k in stages]}],
        "forms": [{"name": form, "fields": [{"key": "name", "label": "Name", "required": True},
                                            {"key": "phone", "label": "Phone", "required": False},
                                            {"key": "email", "label": "Email", "required": True},
                                            {"key": "message", "label": "How can we help?", "required": False}],
                   "sms_text": "", "thank_you": ""}],
        "booking_types": [booking], "chat": None, "review": {"message": workflows.DEFAULT_REVIEW},
        "automations": [_ready(k, form=form, stage=quote) for k in ready]})


PACKS: dict[str, dict[str, Any]] = {
    "home_services": {"name": "Home services", "description": "Plumbers, HVAC and electricians: quotes, visits and tune ups.",
                      "body": _pack(pipeline="Sales", stages=DEFAULT_STAGES, tags=("Lead", "Customer", "Emergency"),
                                    form="Quote request",
                                    booking={"name": "Free estimate", "minutes": 60, "notice_minutes": 120,
                                             "buffer_minutes": 30, "days_ahead": 30, "confirm_first": True},
                                    ready=("missed_call_text_back", "quote_reply", "quote_follow_up", "reminders",
                                           "thank_you_after_job", "review_after_job", "seasonal_tune_up"))},
    "health_beauty": {"name": "Health and beauty", "description": "Dentists, salons and spas: bookings, reminders and rebooking.",
                      "body": _pack(pipeline="New clients", stages=(("New lead", "open"), ("Quote sent", "open"),
                                                                    ("Booked", "open"), ("Regular", "won"), ("Lost", "lost")),
                                    tags=("New client", "Regular", "VIP"), form="Book a visit",
                                    booking={"name": "Appointment", "minutes": 45, "notice_minutes": 120,
                                             "buffer_minutes": 15, "days_ahead": 60, "confirm_first": False},
                                    ready=("welcome_lead", "reminders", "we_missed_you", "no_show_email", "checkup_recall",
                                           "review_after_job"))},
    "restaurants_shops": {"name": "Restaurants and shops",
                          "description": "Cafes, restaurants and shops: reviews, win backs and event requests.",
                          "body": _pack(pipeline="Events", stages=(("New request", "open"), ("Quote sent", "open"),
                                                                   ("Booked", "won"), ("Lost", "lost")),
                                        tags=("Regular", "Event", "Catering"), form="Event request",
                                        booking={"name": "Group table", "minutes": 90, "notice_minutes": 240,
                                                 "buffer_minutes": 15, "days_ahead": 60, "confirm_first": True},
                                        ready=("missed_call_text_back", "welcome_lead", "quote_follow_up", "review_blast",
                                               "win_back"))},
    "any_business": {"name": "Any business", "description": "A simple start for any local business.",
                     "body": _pack(pipeline="Sales", stages=DEFAULT_STAGES, tags=("Lead", "Customer"), form="Contact us",
                                   booking={"name": "Call back", "minutes": 30, "notice_minutes": 60, "buffer_minutes": 15,
                                            "days_ahead": 30, "confirm_first": False},
                                   ready=("missed_call_text_back", "welcome_lead", "email_reminders",
                                          "thank_you_after_job", "review_after_job", "referral_ask"))},
}
