"""Business profile: what an owner's business is, the services it sells and the customers it wants (2026-12-19).

One owner-scoped store beside outreach.db (``business_profile.db``), with three things in it:

* the profile (one row per owner): provider type, team size, where and how the business works, capacity it chose to
  share, and its customer targeting (types, categories, sizes, value range, exclusions), each with a rule saying whether
  it is required, preferred or not used;
* services (many per owner, stable ids ``V1``, ``V2``...): what each service is, who it is for, and any setting that
  differs from the business default (``None`` means "use the business default");
* recommendation decisions: the customer suggestions the owner dismissed (accepted ones are written into the service
  itself, so they are explicit choices).

Identity (business name, contact name, website, address) and the supporting facts stay where they always were, in the
sender details of outreach.db: one authoritative place for each. A profile never approves a fact and never copies one.

Every change bumps the owner's ``revision``; forms carry the revision they were opened at and a save from an older
form is refused (``StaleProfile``), so an old tab never overwrites newer edits. A search saves the effective settings it
used (``searches``): the targeting only, never facts or contact details, so an older result can be explained after the
profile changes.

Pure functions (``effective``, ``rules_for``, ``summary``) take plain dicts and do no I/O."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from collections.abc import Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DB_FILENAME = "business_profile.db"
MAX_SERVICES = 12
MAX_TEXT = 600
MAX_SHORT = 120
MAX_LIST = 24
MAX_AREAS = 10

PROVIDER_TYPES = {"freelancer": "Independent freelancer", "sole_proprietor": "Sole proprietor", "agency": "Agency",
                  "contractor": "Contractor", "firm": "Professional firm", "other": "Other service business"}
TEAM_SIZES = {"1": "Just me", "2-5": "2–5 people", "6-10": "6–10 people", "11-25": "11–25 people", "26-50": "26–50 people",
              "51-100": "51–100 people", "101-250": "101–250 people", "251-500": "251–500 people", "501+": "501+ people",
              "unknown": "Prefer not to say"}
DELIVERY = {"onsite": "On site", "remote": "Remote", "hybrid": "Hybrid"}
REACH = {"local": "Local", "regional": "Regional", "national": "Nationwide", "international": "International"}
CUSTOMER_TYPES = {"business": "Businesses", "nonprofit": "Nonprofits", "government": "Government", "education": "Schools and colleges",
                  "household": "Households", "other": "Other"}
BUYER_SIZES = {"solo": "Solo business", "2-10": "2–10 employees", "11-50": "11–50", "51-200": "51–200", "201-500": "201–500",
               "501-1000": "501–1,000", "1001-5000": "1,001–5,000", "5001+": "5,001+"}
ENGAGEMENTS = {"one_off": "One-off projects", "recurring": "Recurring work"}
OPPORTUNITIES = {"both": "Businesses to approach and proposal requests", "posted": "Proposal requests only",
                 "prospects": "Businesses to approach only"}
CURRENCIES = ("USD", "CAD", "EUR", "GBP", "AUD")
RULES = {"required": "Required", "preferred": "Preferred", "none": "No preference"}
SIZE_RULES = {"preferred": "Preferred (unknown sizes stay in)", "required_known": "Required (leave out unknown sizes)",
              "none": "No preference"}
AVAILABILITY = {"": "Not shared", "now": "Available now", "date": "Available from a date", "limited": "Limited availability"}


class ProfileError(ValueError):
    """A form value that cannot be saved; the message is for the user."""


class StaleProfile(Exception):
    """The profile changed after this form was opened."""


# --------------------------------------------------------------------------------------------- cleaning input
def _text(value: object, limit: int = MAX_SHORT) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _para(value: object, limit: int = MAX_TEXT) -> str:
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in str(value or "").replace("\r", "").split("\n")]
    return "\n".join(x for x in lines if x)[:limit]


def _items(value: object, limit: int = MAX_LIST, size: int = 80) -> list[str]:
    """A list from a list or from comma- or line-separated text, trimmed, unique (case-insensitive), bounded."""
    raw = value if isinstance(value, (list, tuple)) else re.split(r"[,\n;]", str(value or ""))
    out: list[str] = []
    for item in raw:
        t = _text(item, size)
        if t and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out[:limit]


def _choice(value: object, allowed: Mapping[str, str] | Iterable[str], default: str = "") -> str:
    v = str(value or "").strip()
    return v if v in allowed else default


def _choices(values: Iterable[object], allowed: Mapping[str, str] | Iterable[str]) -> list[str]:
    allowed = list(allowed)
    got = {str(v) for v in values}
    return [k for k in allowed if k in got]


def _money(value: object, label: str) -> int | None:
    t = str(value or "").replace(",", "").replace("$", "").strip()
    if not t:
        return None
    if not t.isdigit() or len(t) > 9:
        raise ProfileError(f"{label} must be a whole number, such as 3000.")
    return int(t)


# --------------------------------------------------------------------------------------------- the model
def blank_profile() -> dict[str, Any]:
    return {"about": "", "industry": "", "provider_type": "", "provider_other": "", "team_size": "", "location": "",
            "delivery": [], "areas": [], "area_rule": "none", "reach": "", "travel": "",
            "capacity": {"available": "", "available_on": "", "projects": "", "duration": "", "minimum": "", "notes": ""},
            "customers": {"types": [], "categories": [], "custom": [], "sizes": [], "size_rule": "none",
                          "engagements": [], "opportunities": "both", "value_min": None, "value_max": None, "currency": "USD",
                          "budget_rule": "preferred", "exclude_categories": [], "exclude_words": [], "exclude_orgs": []}}


def clean_profile(form: Mapping[str, Any], old: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The profile from a form (``getlist`` style values as lists). Only the sections present in the form change, so
    the short setup and the full editor can both save. Raises ProfileError."""
    p = json.loads(json.dumps(old)) if old else blank_profile()
    base = blank_profile()
    for key, value in base.items():   # older rows gain new keys with their blank values
        p.setdefault(key, value)
        if isinstance(value, dict):
            for k2, v2 in value.items():
                p[key].setdefault(k2, v2)
    has = form.__contains__
    if has("about"):
        p["about"] = _para(form.get("about"))
    if has("industry"):
        p["industry"] = _text(form.get("industry"))
    if has("provider_type"):
        p["provider_type"] = _choice(form.get("provider_type"), PROVIDER_TYPES)
        p["provider_other"] = _text(form.get("provider_other")) if p["provider_type"] == "other" else ""
    if has("team_size"):
        p["team_size"] = _choice(form.get("team_size"), TEAM_SIZES)
    if has("location"):
        p["location"] = _text(form.get("location"))
    if has("delivery_sent"):
        p["delivery"] = _choices(_list(form, "delivery"), DELIVERY)
    if has("areas"):
        p["areas"] = _items(form.get("areas"), MAX_AREAS)
    if has("area_rule"):
        p["area_rule"] = _choice(form.get("area_rule"), RULES, "none")
    if has("reach"):
        p["reach"] = _choice(form.get("reach"), REACH)
    if has("travel"):
        p["travel"] = _text(form.get("travel"), 200)
    if has("available"):
        cap = p["capacity"]
        cap["available"] = _choice(form.get("available"), AVAILABILITY)
        on = _text(form.get("available_on"), 10)
        if cap["available"] == "date" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", on):
            raise ProfileError("Choose the date you are available from, or pick another availability.")
        cap["available_on"] = on if cap["available"] == "date" else ""
        for k in ("projects", "duration", "minimum", "notes"):
            cap[k] = _text(form.get(f"cap_{k}"), 200)
    c = p["customers"]
    if has("types_sent"):
        c["types"] = _choices(_list(form, "customer_types"), CUSTOMER_TYPES)
    if has("sizes_sent"):
        c["sizes"] = _choices(_list(form, "sizes"), BUYER_SIZES)
        c["size_rule"] = _choice(form.get("size_rule"), SIZE_RULES, "none")
        if c["size_rule"] == "required_known" and not c["sizes"]:
            raise ProfileError("Pick at least one customer size, or choose No preference for size.")
    if has("engagements_sent"):
        c["engagements"] = _choices(_list(form, "engagements"), ENGAGEMENTS)
    if has("opportunities"):
        c["opportunities"] = _choice(form.get("opportunities"), OPPORTUNITIES, "both")
    if has("value_min") or has("value_max"):
        c["value_min"], c["value_max"] = _money(form.get("value_min"), "Smallest project"), _money(form.get("value_max"), "Largest project")
        if c["value_min"] is not None and c["value_max"] is not None and c["value_min"] > c["value_max"]:
            raise ProfileError("The smallest project value is larger than the largest. Swap them or clear one.")
        c["currency"] = _choice(form.get("currency"), CURRENCIES, "USD")
        c["budget_rule"] = _choice(form.get("budget_rule"), {"preferred": "", "required": ""}, "preferred")
    if has("custom_categories"):
        c["custom"] = _items(form.get("custom_categories"), 12)
    if has("exclude_words"):
        c["exclude_words"] = _items(form.get("exclude_words"), 16)
    if has("exclude_orgs"):
        c["exclude_orgs"] = _items(form.get("exclude_orgs"), 24)
    if has("exclude_sent"):
        from gambit.outreach import buyer_recommend as rec
        c["exclude_categories"] = [k for k in _list(form, "exclude_categories") if k in rec.categories()][:MAX_LIST]
    if has("categories_sent"):
        from gambit.outreach import buyer_recommend as rec
        c["categories"] = [k for k in _list(form, "categories") if k in rec.categories()][:MAX_LIST]
    return p


def _list(form: Mapping[str, Any], name: str) -> list[str]:
    getlist = getattr(form, "getlist", None)
    value = getlist(name) if getlist is not None else form.get(name)
    if value is None:
        return []
    return [str(v) for v in (value if isinstance(value, (list, tuple)) else [value])]


def clean_service(form: Mapping[str, Any], old: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """A service from its form. ``inherit_*`` checkboxes keep the business default (stored as None)."""
    from gambit.outreach import buyer_recommend as rec
    s = dict(old or {})
    s["name"] = _text(form.get("name"))
    if not s["name"]:
        raise ProfileError("Give the service a short name, such as Website design.")
    s["description"] = _para(form.get("description"))
    for key in ("specialties", "keywords"):
        s[key] = _items(form.get(key), 16)
    s["included"], s["excluded"] = _para(form.get("included"), 400), _para(form.get("excluded"), 400)
    s["pricing"] = _text(form.get("pricing"), 200)
    s["capacity"] = _text(form.get("service_capacity"), 200)
    s["engagement"] = _choice(form.get("engagement"), {"one_off": "", "recurring": "", "both": ""}) or None
    s["exclude_words"] = _items(form.get("service_exclude_words"), 16)
    if "categories_sent" in form:
        s["categories"] = [k for k in _list(form, "categories") if k in rec.categories()][:MAX_LIST]
    s.setdefault("categories", [])
    s["custom_categories"] = _items(form.get("service_custom_categories"), 12) if "service_custom_categories" in form \
        else s.get("custom_categories", [])
    s["facts"] = [f for f in _list(form, "facts") if re.fullmatch(r"S\d{1,4}", f)][:MAX_LIST] if "facts_sent" in form \
        else s.get("facts", [])
    s["delivery"] = None if form.get("inherit_delivery") else _choices(_list(form, "service_delivery"), DELIVERY)
    s["areas"] = None if form.get("inherit_areas") else _items(form.get("service_areas"), MAX_AREAS)
    s["sizes"] = None if form.get("inherit_sizes") else _choices(_list(form, "service_sizes"), BUYER_SIZES)
    if form.get("inherit_value"):
        s["value_min"] = s["value_max"] = None
    else:
        s["value_min"], s["value_max"] = _money(form.get("service_value_min"), "Smallest project"), \
            _money(form.get("service_value_max"), "Largest project")
        if s["value_min"] is not None and s["value_max"] is not None and s["value_min"] > s["value_max"]:
            raise ProfileError("The smallest project value is larger than the largest. Swap them or clear one.")
    if s["delivery"] == [] and not form.get("inherit_delivery"):
        s["delivery"] = None   # nothing ticked means "the business default", not "no way to deliver"
    if s["areas"] == [] and not form.get("inherit_areas"):
        s["areas"] = None
    if s["sizes"] == [] and not form.get("inherit_sizes"):
        s["sizes"] = None
    return s


# --------------------------------------------------------------------------------------------- resolving settings
def effective(profile: Mapping[str, Any], service: Mapping[str, Any]) -> dict[str, Any]:
    """The settings a search uses for one service: the service's own value where it has one, else the business
    default. ``from`` says which, for each setting, so the page can explain it."""
    p = profile or blank_profile()
    c = p.get("customers") or {}
    out: dict[str, Any] = {"service_id": service.get("id", ""), "service": service.get("name", ""), "from": {}}

    def pick(key: str, own: Any, default: Any) -> Any:
        out["from"][key] = "service" if own is not None else "business"
        return own if own is not None else default

    out["delivery"] = pick("delivery", service.get("delivery"), list(p.get("delivery") or []))
    out["areas"] = pick("areas", service.get("areas"), list(p.get("areas") or []))
    out["area_rule"] = p.get("area_rule") or "none"
    out["sizes"] = pick("sizes", service.get("sizes"), list(c.get("sizes") or []))
    out["size_rule"] = c.get("size_rule") or "none"
    vmin = service.get("value_min")
    vmax = service.get("value_max")
    own_value = vmin is not None or vmax is not None
    out["from"]["value"] = "service" if own_value else "business"
    out["value_min"] = vmin if own_value else c.get("value_min")
    out["value_max"] = vmax if own_value else c.get("value_max")
    out["currency"] = c.get("currency") or "USD"
    out["budget_rule"] = c.get("budget_rule") or "preferred"
    out["engagement"] = service.get("engagement") or ("both" if len(c.get("engagements") or []) != 1 else c["engagements"][0])
    cats = list(dict.fromkeys([*(service.get("categories") or []), *(c.get("categories") or [])]))
    excluded = set(c.get("exclude_categories") or [])
    out["categories"] = [k for k in cats if k not in excluded]   # an exclusion always wins over a choice
    out["excluded_categories"] = sorted(excluded)
    out["custom_categories"] = list(dict.fromkeys([*(service.get("custom_categories") or []), *(c.get("custom") or [])]))
    out["exclude_words"] = list(dict.fromkeys([*(c.get("exclude_words") or []), *(service.get("exclude_words") or [])]))
    out["exclude_orgs"] = list(c.get("exclude_orgs") or [])
    out["customer_types"] = list(c.get("types") or [])
    out["opportunities"] = c.get("opportunities") or "both"
    out["provider_type"] = p.get("provider_type") or ""
    out["team_size"] = p.get("team_size") or ""
    out["text"] = service_text(service)
    out["facts"] = list(service.get("facts") or [])
    return out


def service_text(service: Mapping[str, Any]) -> str:
    """The words that describe a service, for matching: name, description, specialties, keywords, included work."""
    parts = [service.get("name"), service.get("description"), ", ".join(service.get("specialties") or []),
             ", ".join(service.get("keywords") or []), service.get("included")]
    return " ".join(str(x) for x in parts if x).strip()


def apply_overrides(config: dict[str, Any], overrides: Mapping[str, Any], others: frozenset[str] = frozenset()
                    ) -> dict[str, Any]:
    """"Use for this search" changes: a copy of ``config`` with them applied, marked ``override``. Never saved to the
    profile."""
    out = json.loads(json.dumps(config))
    out.setdefault("overrides", [])
    if overrides.get("areas") is not None:
        out["areas"] = _items(overrides["areas"], MAX_AREAS)
        out["overrides"].append("areas")
    if overrides.get("sizes") is not None:
        out["sizes"] = _choices(overrides["sizes"], BUYER_SIZES)
        out["overrides"].append("sizes")
    if overrides.get("size_rule") in SIZE_RULES:
        out["size_rule"] = overrides["size_rule"]
        out["overrides"].append("size_rule")
    if overrides.get("categories") is not None:
        from gambit.outreach import buyer_recommend as rec
        # 2026-12-19 review: one search form serves several services, so a type another selected service chose stays
        # with that service and is never given to this one (that made "a customer type you chose for B" untrue);
        # a type no selected service chose applies to every service, as before
        own = set(config.get("categories") or [])
        keep = [k for k in overrides["categories"] if k in rec.categories() and (k in own or k not in others)
                and k not in set(out.get("excluded_categories") or [])]
        out["categories"] = keep
        out["overrides"].append("categories")
    return out


# --------------------------------------------------------------------------------------------- rules for posted requests
@dataclass(frozen=True)
class ServiceRules:
    """What a posted request must satisfy for one service, from the profile. Built only from what the owner chose."""
    service_id: str = ""
    name: str = ""
    text: str = ""
    remote_only: bool = False        # delivers remotely only: a request needing on-site work is excluded
    onsite_only: bool = False        # delivers on site only: a fully remote request still fits; the place must be checked
    areas: tuple[str, ...] = ()      # where on-site work can happen
    area_required: bool = False
    individual: bool = False         # a one-person business: "individual consultants may apply" matters
    exclude_words: tuple[str, ...] = ()
    value_min: int | None = None
    currency: str = "USD"
    budget_required: bool = False    # "I require a published budget of at least value_min"
    fact_ids: tuple[str, ...] = ()
    size_required: bool = False      # 2026-12-19: the owner requires a known buyer size (requests rarely state one)

    @property
    def asks_remote(self) -> bool:
        """Whether a missing "fully remote" line matters: only for a remote-only service."""
        return self.remote_only


def rules_for(config: Mapping[str, Any]) -> ServiceRules:
    delivery = set(config.get("delivery") or [])
    solo = config.get("team_size") == "1" or config.get("provider_type") in ("freelancer", "sole_proprietor")
    return ServiceRules(
        service_id=str(config.get("service_id") or ""), name=str(config.get("service") or ""), text=str(config.get("text") or ""),
        remote_only=delivery == {"remote"}, onsite_only=delivery == {"onsite"},
        areas=tuple(config.get("areas") or ()), area_required=config.get("area_rule") == "required",
        individual=solo, exclude_words=tuple(config.get("exclude_words") or ()),
        value_min=config.get("value_min"), currency=str(config.get("currency") or "USD"),
        budget_required=config.get("budget_rule") == "required" and config.get("value_min") is not None,
        fact_ids=tuple(config.get("facts") or ()),
        size_required=config.get("size_rule") == "required_known" and bool(config.get("sizes")))


# --------------------------------------------------------------------------------------------- summaries
def missing(profile: Mapping[str, Any] | None, services: list[dict[str, Any]], sender: Mapping[str, Any] | None) -> list[str]:
    """Important things a search would be better with, in plain words (never required)."""
    out = []
    active = [s for s in services if s.get("status") == "active"]
    p = profile or {}
    if not active:
        out.append("Add at least one service so Solwise knows what you sell.")
    if not (p.get("areas") or p.get("reach") in ("national", "international")):
        out.append("Say where you can work, so searches for businesses know where to look.")
    if active and not any(s.get("categories") for s in active) and not (p.get("customers") or {}).get("categories"):
        out.append("Choose the kinds of customers you want: open a service's customer suggestions.")
    facts = [f for f in (sender or {}).get("facts") or [] if isinstance(f, dict) and f.get("approved") is True]
    if not facts:
        out.append("Approve at least one supporting fact: outreach only uses facts you approved.")
    if not (sender or {}).get("business_name"):
        out.append("Add your business name in your sender details.")
    return out


# --------------------------------------------------------------------------------------------- the store
_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    owner_id TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS services (
    owner_id TEXT NOT NULL,
    id TEXT NOT NULL,
    data TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'archived')),
    position INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, id)
);
CREATE TABLE IF NOT EXISTS dismissed (
    owner_id TEXT NOT NULL,
    service_id TEXT NOT NULL,
    category TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (owner_id, service_id, category)
);
CREATE TABLE IF NOT EXISTS searches (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('prospects', 'posted')),
    run_id INTEGER,
    revision INTEGER NOT NULL,
    config TEXT NOT NULL,
    attribution TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS searches_owner ON searches (owner_id, kind, id);
"""
_TABLES = ("profiles", "services", "dismissed", "searches")
MAX_SEARCHES_KEPT = 50


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _owner(owner_id: str) -> str:
    owner = str(owner_id or "")
    if not owner:
        raise ValueError("owner required")
    return owner


class BusinessProfileStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with closing(self._open()) as conn:
            conn.executescript(_SCHEMA)

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # ---- reads
    def revision(self, owner_id: str) -> int:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT revision FROM profiles WHERE owner_id = ?", (_owner(owner_id),)).fetchone()
        return int(row["revision"]) if row else 0

    def profile(self, owner_id: str) -> dict[str, Any] | None:
        """The saved profile with ``revision``, or None when this owner never made one."""
        with closing(self._open()) as conn:
            row = conn.execute("SELECT data, revision, updated_at FROM profiles WHERE owner_id = ?", (_owner(owner_id),)).fetchone()
        if row is None:
            return None
        data = clean_profile({}, _decode(row["data"]))
        return {**data, "revision": int(row["revision"]), "updated_at": row["updated_at"]}

    def services(self, owner_id: str, *, include_archived: bool = True) -> list[dict[str, Any]]:
        q = "SELECT id, data, status, updated_at FROM services WHERE owner_id = ?" + ("" if include_archived else " AND status = 'active'")
        with closing(self._open()) as conn:
            rows = conn.execute(q + " ORDER BY position, id", (_owner(owner_id),)).fetchall()
        return [{**_decode(r["data"]), "id": r["id"], "status": r["status"], "updated_at": r["updated_at"]} for r in rows]

    def service(self, owner_id: str, service_id: str) -> dict[str, Any] | None:
        return next((s for s in self.services(owner_id) if s["id"] == service_id), None)

    def dismissed(self, owner_id: str, service_id: str) -> set[str]:
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT category FROM dismissed WHERE owner_id = ? AND service_id = ?",
                                (_owner(owner_id), service_id)).fetchall()
        return {r["category"] for r in rows}

    # ---- writes (each one transaction, revision checked and bumped inside it)
    def _write(self, owner_id: str, expected: int | None, work: Any) -> int:
        owner = _owner(owner_id)
        with self._lock, closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT revision, data FROM profiles WHERE owner_id = ?", (owner,)).fetchone()
                current = int(row["revision"]) if row else 0
                if expected is not None and expected != current:
                    raise StaleProfile()
                data = _decode(row["data"]) if row else blank_profile()
                result = work(conn, data)
                revision = current + 1
                conn.execute("INSERT INTO profiles (owner_id, data, revision, updated_at) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT(owner_id) DO UPDATE SET data = excluded.data, revision = excluded.revision, "
                             "updated_at = excluded.updated_at",
                             (owner, json.dumps(result if isinstance(result, dict) else data), revision, _now()))
                conn.execute("COMMIT")
                return revision
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def save_profile(self, owner_id: str, data: Mapping[str, Any], *, expected: int | None) -> int:
        clean = {k: v for k, v in clean_profile({}, data).items() if k not in ("revision", "updated_at")}
        return self._write(owner_id, expected, lambda conn, old: clean)

    def add_service(self, owner_id: str, service: Mapping[str, Any], *, expected: int | None) -> tuple[str, int]:
        made: dict[str, str] = {}

        def work(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
            rows = conn.execute("SELECT id, position FROM services WHERE owner_id = ?", (_owner(owner_id),)).fetchall()
            if len(rows) >= MAX_SERVICES:
                raise ProfileError(f"A profile holds up to {MAX_SERVICES} services. Archive or remove one first.")
            # 2026-12-19 review: ids that past searches used are never given to a new service, so an old search (kept
            # when the profile is deleted) can never point at a different service
            used = [int(r["id"][1:]) for r in rows if r["id"][1:].isdigit()]
            for (config,) in conn.execute("SELECT config FROM searches WHERE owner_id = ?", (_owner(owner_id),)):
                used += [int(s["service_id"][1:]) for s in _decode(config).get("services") or []
                         if isinstance(s, dict) and str(s.get("service_id") or "")[1:].isdigit()]
            n = max(used or [0]) + 1
            made["id"] = f"V{n}"
            body = {k: v for k, v in service.items() if k not in ("id", "status", "updated_at")}
            conn.execute("INSERT INTO services (owner_id, id, data, status, position, updated_at) VALUES (?, ?, ?, 'active', ?, ?)",
                         (_owner(owner_id), made["id"], json.dumps(body), max([r["position"] for r in rows] or [0]) + 1, _now()))
            return data
        revision = self._write(owner_id, expected, work)
        return made["id"], revision

    def update_service(self, owner_id: str, service_id: str, service: Mapping[str, Any], *, expected: int | None) -> int:
        def work(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
            body = {k: v for k, v in service.items() if k not in ("id", "status", "updated_at")}
            cur = conn.execute("UPDATE services SET data = ?, updated_at = ? WHERE owner_id = ? AND id = ?",
                               (json.dumps(body), _now(), _owner(owner_id), service_id))
            if cur.rowcount != 1:
                raise ProfileError("That service no longer exists.")
            return data
        return self._write(owner_id, expected, work)

    def set_status(self, owner_id: str, service_id: str, status: str, *, expected: int | None) -> int:
        if status not in ("active", "archived"):
            raise ValueError(status)

        def work(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
            cur = conn.execute("UPDATE services SET status = ?, updated_at = ? WHERE owner_id = ? AND id = ?",
                               (status, _now(), _owner(owner_id), service_id))
            if cur.rowcount != 1:
                raise ProfileError("That service no longer exists.")
            return data
        return self._write(owner_id, expected, work)

    def decide(self, owner_id: str, service_id: str, category: str, decision: str, *, expected: int | None) -> int:
        """accept: add the category to the service's chosen customers; dismiss: hide the suggestion; restore: show it
        again; exclude: add it to the business's excluded categories (and take it off every service)."""
        owner = _owner(owner_id)

        def work(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
            row = conn.execute("SELECT data FROM services WHERE owner_id = ? AND id = ?", (owner, service_id)).fetchone()
            if row is None:
                raise ProfileError("That service no longer exists.")
            svc = _decode(row["data"])
            cats = list(svc.get("categories") or [])
            if decision == "accept":
                if category not in cats:
                    cats.append(category)
                conn.execute("DELETE FROM dismissed WHERE owner_id = ? AND service_id = ? AND category = ?", (owner, service_id, category))
                c = (data.setdefault("customers", {}))
                c["exclude_categories"] = [k for k in c.get("exclude_categories") or [] if k != category]
            elif decision == "remove":
                cats = [k for k in cats if k != category]
            elif decision == "dismiss":
                cats = [k for k in cats if k != category]
                conn.execute("INSERT OR REPLACE INTO dismissed (owner_id, service_id, category, at) VALUES (?, ?, ?, ?)",
                             (owner, service_id, category, _now()))
            elif decision == "restore":
                conn.execute("DELETE FROM dismissed WHERE owner_id = ? AND service_id = ? AND category = ?", (owner, service_id, category))
            elif decision == "exclude":
                c = data.setdefault("customers", {})
                ex = list(c.get("exclude_categories") or [])
                if category not in ex:
                    ex.append(category)
                c["exclude_categories"] = ex
                c["categories"] = [k for k in c.get("categories") or [] if k != category]
                cats = [k for k in cats if k != category]
            else:
                raise ValueError(decision)
            svc["categories"] = cats[:MAX_LIST]
            conn.execute("UPDATE services SET data = ?, updated_at = ? WHERE owner_id = ? AND id = ?",
                         (json.dumps(svc), _now(), owner, service_id))
            return data
        return self._write(owner_id, expected, work)

    # ---- searches
    def record_search(self, owner_id: str, kind: str, config: Mapping[str, Any], *, run_id: int | None = None) -> int:
        owner = _owner(owner_id)
        with self._lock, closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            rev = conn.execute("SELECT revision FROM profiles WHERE owner_id = ?", (owner,)).fetchone()
            cur = conn.execute("INSERT INTO searches (owner_id, kind, run_id, revision, config, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                               (owner, kind, run_id, int(rev["revision"]) if rev else 0, json.dumps(config), _now()))
            conn.execute("DELETE FROM searches WHERE owner_id = ? AND id NOT IN (SELECT id FROM searches WHERE owner_id = ? "
                         "ORDER BY id DESC LIMIT ?)", (owner, owner, MAX_SEARCHES_KEPT))
            conn.execute("COMMIT")
            return int(cur.lastrowid or 0)

    def attribute(self, owner_id: str, run_id: int, found: Mapping[str, list[str]]) -> None:
        """Which customer categories each business of a Leads run was found through (by lower-case name)."""
        owner = _owner(owner_id)
        with self._lock, closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT id, attribution FROM searches WHERE owner_id = ? AND kind = 'prospects' AND run_id = ? "
                               "ORDER BY id DESC LIMIT 1", (owner, run_id)).fetchone()
            if row is not None:
                have = _decode(row["attribution"])
                for name, cats in found.items():
                    have[name] = list(dict.fromkeys([*(have.get(name) or []), *cats]))[:8]
                conn.execute("UPDATE searches SET attribution = ? WHERE id = ?", (json.dumps(dict(list(have.items())[-2000:])), row["id"]))
            conn.execute("COMMIT")

    def search_for_run(self, owner_id: str, run_id: int) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM searches WHERE owner_id = ? AND kind = 'prospects' AND run_id = ? ORDER BY id DESC LIMIT 1",
                               (_owner(owner_id), run_id)).fetchone()
        return _search(row)

    def last_search(self, owner_id: str, kind: str) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM searches WHERE owner_id = ? AND kind = ? ORDER BY id DESC LIMIT 1",
                               (_owner(owner_id), kind)).fetchone()
        return _search(row)

    def delete_owner(self, owner_id: str) -> None:
        owner = _owner(owner_id)
        with self._lock, closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            for table in _TABLES:
                conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner,))   # noqa: S608 - fixed table names
            conn.execute("COMMIT")

    def delete_profile(self, owner_id: str) -> None:
        """Remove the profile, services and suggestions decisions; search history stays for older results."""
        owner = _owner(owner_id)
        with self._lock, closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            for table in ("profiles", "services", "dismissed"):
                conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner,))   # noqa: S608
            conn.execute("COMMIT")


def _decode(text: Any) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _search(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {"id": row["id"], "kind": row["kind"], "run_id": row["run_id"], "revision": row["revision"],
            "config": _decode(row["config"]), "attribution": _decode(row["attribution"]), "created_at": row["created_at"]}



# --------------------------------------------------------------------------------------------- interfaces for searches
def selected(services: list[dict[str, Any]], ids: Iterable[str]) -> list[dict[str, Any]]:
    """The active services named by ``ids``, in profile order; no ids means every active service."""
    wanted = [i for i in ids if i]
    active = [s for s in services if s.get("status") == "active"]
    return [s for s in active if s["id"] in wanted] if wanted else active


def configs_for(profile: Mapping[str, Any] | None, services: list[dict[str, Any]], overrides: Mapping[str, Any] | None = None
                ) -> list[dict[str, Any]]:
    """The effective settings of each service for one search, with "Use for this search" changes applied."""
    out = [effective(profile or blank_profile(), s) for s in services]
    if not overrides:
        return out
    chosen = [set(c.get("categories") or []) for c in out]
    return [apply_overrides(c, overrides, frozenset().union(*(chosen[:i] + chosen[i + 1:])))
            for i, c in enumerate(out)]


def capabilities_for(sender: Mapping[str, Any] | None, configs: list[dict[str, Any]]) -> Any:
    """The posted-request capabilities for these services: the owner's approved facts (only approved ones, exactly as
    approved), the services' words, and each service's own rules."""
    from gambit.outreach.proposal_match import Capabilities
    base = Capabilities.from_sender(sender)
    words = "; ".join(c["text"] for c in configs if c.get("text"))
    facts = base.facts
    # 2026-12-19 review: a service that names its supporting facts is matched with those only; one that names none
    # uses every approved fact, as before. Still approved facts only: naming an unapproved one adds nothing.
    if configs and all(c.get("facts") for c in configs):
        chosen = {f for c in configs for f in c["facts"]}
        facts = tuple(f for f in base.facts if f.id in chosen)
    return Capabilities(facts, words or base.service, tuple(rules_for(c) for c in configs))


def snapshot(configs: list[dict[str, Any]], revision: int) -> dict[str, Any]:
    """What a search saves about the settings it used: targeting only, never facts or contact details."""
    keep = ("service_id", "service", "delivery", "areas", "area_rule", "sizes", "size_rule", "value_min", "value_max",
            "currency", "budget_rule", "engagement", "categories", "excluded_categories", "custom_categories",
            "exclude_words", "exclude_orgs", "customer_types", "opportunities", "overrides", "from",
            "places", "custom_search")   # 2026-12-19: each service's own places and own-type name words
    return {"revision": revision, "services": [{k: c.get(k) for k in keep if k in c} for c in configs]}


SIZE_UNKNOWN = ("Size: unknown. Solwise's business list does not publish employee counts, so size was not used to filter "
                "or rank this search. Check it before writing.")


def found_labels(found: Iterable[str]) -> list[str]:
    """Plain names for why a business was found: category labels and the owner's own types' name words."""
    from gambit.outreach import buyer_recommend as rec
    out = []
    for k in found:
        if k.startswith("custom:"):
            out.append(f'Name includes "{k[7:]}"')
        elif not k.startswith("place:"):
            out.append(rec.category_label(k))
    return list(dict.fromkeys(out))


def explain_prospect(categories_found: Iterable[str], configs: list[dict[str, Any]], *, in_area: bool) -> dict[str, list[str]]:
    """Why a business from a profile search was shown, what still needs checking, by service. Category-level words
    only: never a claim about the business's needs.

    2026-12-19 (refinement): a business counts for a service only when it was found as one of that service's own
    customer types AND around one of that service's own places (searches with services in different areas)."""
    from gambit.outreach import buyer_recommend as rec
    found = list(categories_found)
    places = [k[6:] for k in found if k.startswith("place:")]
    terms = {k[7:] for k in found if k.startswith("custom:")}
    why: list[str] = []
    services = []
    for c in configs:
        own_places = [x for x in c.get("places") or [] if x in places]
        if places and c.get("places") is not None and not own_places:
            continue   # found around another service's place only
        where = f", found around {own_places[0]}, in this service's area" if own_places else ""
        hit = [k for k in found if k in (c.get("categories") or [])]
        own = [(name, term) for name, term in (c.get("custom_search") or {}).items() if term and term in terms]
        if hit:
            services.append(c.get("service") or "")
            why.append(f"{rec.category_label(hit[0])}: a customer type you chose for {c.get('service')}{where}.")
        elif own:
            services.append(c.get("service") or "")
            why.append(f'Its business name includes "{own[0][1]}", for your own customer type "{own[0][0]}" '
                       f"({c.get('service')}){where}.")
    if not places:   # searches saved before places were recorded
        areas = list(dict.fromkeys(a for c in configs if c.get("categories") for a in (c.get("areas") or [])))
        if in_area and areas:   # how it was found, not a claim that its work site is in the area
            why.append(f"Found by a search around {', '.join(areas[:4])}{' and more' if len(areas) > 4 else ''}.")
    check = []
    if terms:
        check.append("Found by its name only: confirm it really is that kind of business.")
    sized = [c for c in configs if (c.get("size_rule") or "none") != "none" and c.get("sizes")
             and (not services or c.get("service") in services)]
    if sized:
        wanted = ", ".join(dict.fromkeys(BUYER_SIZES.get(s, s) for c in sized for s in c["sizes"]))
        if any(c.get("size_rule") == "required_known" for c in sized):
            check.append("Needs review: size unknown. A confirmed employee count is required.")
        check.append(SIZE_UNKNOWN + f" Your size choice: {wanted}.")
    check.append("Whether they need this service is unknown: a fitting category is not a request for contact.")
    return {"services": [s for s in dict.fromkeys(services) if s], "why": why, "check": check}


def prospect_context(search: Mapping[str, Any], prospect: Mapping[str, Any]) -> dict[str, Any]:
    """Use the saved settings on both Leads and the profile results page."""
    configs = search["config"].get("services") or []
    cats = search["attribution"].get(str(prospect.get("organization") or "").lower()) or []
    explanation = explain_prospect(cats, configs, in_area=True)
    return {**explanation, "size_review": any(c.get("size_rule") == "required_known" and
            (not explanation["services"] or c.get("service") in explanation["services"]) for c in configs)}
