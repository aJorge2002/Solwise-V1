"""White label part 1 (2026-11-24, spec docs/superpowers/specs/2026-11-24-white-label-design.md): an agency's brand and
its custom domain.

The brand (display name, logo, accent colour, support email, "Powered by Solwise" on or off) shows on its clients' public
pages, in the phone app and its sign in, and in emails to client users. Owners and admins change it (``brand.manage``);
staff, client logins and agents never do. A logo is PNG, JPEG or WebP only (never SVG: it can carry script), 200 KB at
most, checked by its first bytes and by the type the browser declared. An accent colour must read well on white (WCAG
contrast 4.5 to 1 or more).

A custom domain waits until the Solwise owner connects it at Cloudflare and marks it connected (the admin command). Only a
connected host is ever trusted: for the brand on sign in and for links in emails."""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import ADMIN_ACTOR, CrmService, Principal

MAX_LOGO = 200 * 1024
MAX_NAME = 60
MAX_HOST = 253
MIN_CONTRAST = 4.5
PLATFORM_DOMAIN = "solwise.org"
DNS_TARGET = "solwise.org"
LOGO_TYPES = ("image/png", "image/jpeg", "image/webp")
_DECLARED = {"image/png": "image/png", "image/jpeg": "image/jpeg", "image/jpg": "image/jpeg", "image/pjpeg": "image/jpeg",
             "image/webp": "image/webp"}
_EMAIL = re.compile(r"^[^@\s<>\"]+@[^@\s<>\"]+\.[^@\s<>\"]+$")
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_TOP = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
_ACCENT = re.compile(r"^#[0-9a-f]{6}$")


# ------------------------------------------------------------------ checks (pure)
def sniff(data: bytes) -> str | None:
    """The image type its first bytes say, among the three allowed; None for anything else (SVG, GIF, HTML ...)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def check_logo(data: bytes, declared: str) -> str:
    """The logo's type, or Invalid. The bytes and the declared type must both say the same allowed type."""
    if not data:
        raise Invalid("Choose a logo file first.")
    if len(data) > MAX_LOGO:
        raise Invalid("The logo must be 200 KB or smaller.")
    kind = sniff(data)
    said = _DECLARED.get((declared or "").split(";")[0].strip().lower())
    if kind is None or said != kind:
        raise Invalid("The logo must be a PNG, JPEG or WebP image.")
    return kind


def _luminance(hex_colour: str) -> float:
    def channel(part: str) -> float:
        c = int(part, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(hex_colour[i:i + 2]) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_with_white(hex_colour: str) -> float:
    """WCAG contrast ratio of ``#rrggbb`` against white (1 to 21)."""
    return 1.05 / (_luminance(hex_colour) + 0.05)


def check_accent(value: str) -> str:
    """``#rrggbb`` in lowercase, or '' for Solwise's own blue. White text on it and it on white must read well."""
    text = (value or "").strip().lower()
    if not text:
        return ""
    if not _ACCENT.match(text):
        raise Invalid("Type the colour like #1d4ed8.")
    if contrast_with_white(text) < MIN_CONTRAST:
        raise Invalid("That colour is too pale to read on white. Pick a darker one.")
    return text


def check_name(value: str) -> str:
    text = " ".join((value or "").split())
    if len(text) > MAX_NAME:
        raise Invalid("The name can be up to 60 characters.")
    if "<" in text or ">" in text:
        raise Invalid("The name cannot hold < or >.")
    return text


def check_email(value: str) -> str:
    text = (value or "").strip().lower()
    if text and (len(text) > 254 or not _EMAIL.match(text)):
        raise Invalid("That support email does not look right.")
    return text


def check_host(value: str) -> str:
    """A host name like app.agency.com in lowercase. Never Solwise's own domain or a part of it, never an address."""
    host = (value or "").strip().lower().removesuffix(".")
    labels = host.split(".")
    if (not host or len(host) > MAX_HOST or len(labels) < 2 or not all(_LABEL.match(x) for x in labels)
            or not _TOP.match(labels[-1])):
        raise Invalid("Type the domain like app.youragency.com.")
    if host == PLATFORM_DOMAIN or host.endswith("." + PLATFORM_DOMAIN):
        raise Invalid("Use your own domain, not solwise.org.")
    return host


def host_of(raw: str) -> str:
    """The host name of a request's Host value, lowercase, without its port; '' when it is an IPv6 address or empty."""
    text = (raw or "").strip().lower()
    if not text or text.startswith("["):
        return ""
    return text.split(":", 1)[0].removesuffix(".")


# ------------------------------------------------------------------ members (owner and admin)
def _require(p: Principal) -> None:
    if p.is_agent or "brand.manage" not in p.allowed:
        raise Forbidden("brand.manage")


def _row(conn: sqlite3.Connection, agency_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM agency_brand WHERE agency_id = ?", (agency_id,)).fetchone()


def settings(crm: CrmService, actor: Actor, agency_id: int) -> dict[str, Any]:
    """What the brand page shows (defaults when nothing is saved yet)."""
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        _require(p)
        row = _row(conn, agency_id)
        if row is None:
            return {"display_name": "", "accent": "", "support_email": "", "show_powered": True, "has_logo": False}
        return {"display_name": row["display_name"], "accent": row["accent"], "support_email": row["support_email"],
                "show_powered": bool(row["show_powered"]), "has_logo": bool(row["logo_type"])}
    return crm._read(actor, agency_id, go)


def save(crm: CrmService, actor: Actor, agency_id: int, *, display_name: str, accent: str, support_email: str,
         show_powered: bool, logo: tuple[bytes, str] | None = None, remove_logo: bool = False) -> None:
    """Everything is checked before anything is written; a bad value changes nothing."""
    name, colour, email = check_name(display_name), check_accent(accent), check_email(support_email)
    kind = check_logo(*logo) if logo is not None else None

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _require(p)
        now = crm._now()
        conn.execute("INSERT INTO agency_brand (agency_id, updated_at) VALUES (?, ?) ON CONFLICT(agency_id) DO NOTHING",
                     (agency_id, now))
        conn.execute("UPDATE agency_brand SET display_name = ?, accent = ?, support_email = ?, show_powered = ?, "
                     "updated_at = ? WHERE agency_id = ?", (name, colour, email, int(bool(show_powered)), now, agency_id))
        changes: dict[str, Any] = {"display_name": name, "accent": colour, "show_powered": bool(show_powered)}
        if kind is not None:
            conn.execute("UPDATE agency_brand SET logo = ?, logo_type = ? WHERE agency_id = ?", (logo[0], kind, agency_id))
            changes["logo"] = "new"
        elif remove_logo:
            conn.execute("UPDATE agency_brand SET logo = NULL, logo_type = '' WHERE agency_id = ?", (agency_id,))
            changes["logo"] = "removed"
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="brand.manage",
                 target_type="brand", target_id=agency_id, summary="Brand saved", changes=changes)
    crm._run(actor, agency_id, "brand.manage", apply=go)


def domains(crm: CrmService, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        _require(p)
        return [dict(r) for r in conn.execute("SELECT id, host, status, created_at, connected_at FROM agency_domains "
                                              "WHERE agency_id = ? ORDER BY id", (agency_id,))]
    return crm._read(actor, agency_id, go)


def add_domain(crm: CrmService, actor: Actor, agency_id: int, host: str) -> None:
    clean = check_host(host)

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _require(p)
        if conn.execute("SELECT 1 FROM agency_domains WHERE agency_id = ?", (agency_id,)).fetchone():
            raise Invalid("Your agency already has a domain. Remove it first to use another.")
        _taken(conn, clean, agency_id)
        # 2026-11-24 review: a waiting claim is not ownership, so another agency's waiting claim is replaced (written on
        # that agency's activity); Solwise names the agency it checked when it connects the domain
        old = conn.execute("SELECT id, agency_id FROM agency_domains WHERE host = ? AND status = 'waiting'",
                           (clean,)).fetchone()
        if old is not None:
            conn.execute("DELETE FROM agency_domains WHERE id = ?", (old["id"],))
            crm._log(conn, agency_id=old["agency_id"], client_id=None, batch_id=batch, actor=ADMIN_ACTOR,
                     action="brand.manage", target_type="domain", target_id=old["id"],
                     summary=f"Domain {clean} was claimed by another agency, so this waiting claim was removed")
        try:
            domain = int(conn.execute("INSERT INTO agency_domains (agency_id, host, created_at) VALUES (?, ?, ?)",
                                      (agency_id, clean, crm._now())).lastrowid)
        except sqlite3.IntegrityError:   # another agency's row landed at the same moment
            raise Invalid("That domain is already in use.") from None
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="brand.manage",
                 target_type="domain", target_id=domain, summary=f"Domain {clean} added, waiting for Solwise")
    crm._run(actor, agency_id, "brand.manage", apply=go)


def _taken(conn: sqlite3.Connection, host: str, agency_id: int) -> None:
    if conn.execute("SELECT 1 FROM agency_domains WHERE host = ? AND status = 'connected'", (host,)).fetchone():
        raise Invalid("That domain is already in use.")


def remove_domain(crm: CrmService, actor: Actor, agency_id: int, domain_id: int) -> None:
    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _require(p)
        row = conn.execute("SELECT host FROM agency_domains WHERE id = ? AND agency_id = ?", (domain_id, agency_id)).fetchone()
        if row is None:
            raise NotFound()
        conn.execute("DELETE FROM agency_domains WHERE id = ?", (domain_id,))
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="brand.manage",
                 target_type="domain", target_id=domain_id, summary=f"Domain {row['host']} removed")
    crm._run(actor, agency_id, "brand.manage", apply=go)


# ------------------------------------------------------------------ the Solwise owner (admin command)
def _set_status(crm: CrmService, host: str, status: str, agency_id: int | None = None) -> None:
    clean = host_of(host)
    with crm.transaction() as conn:
        row = conn.execute("SELECT id, agency_id FROM agency_domains WHERE host = ?", (clean,)).fetchone()
        if row is None:
            raise NotFound()
        if agency_id is not None and int(row["agency_id"]) != int(agency_id):
            raise Invalid(f"{clean} is claimed by agency #{row['agency_id']}, not #{agency_id}. Nothing changed.")
        conn.execute("UPDATE agency_domains SET status = ?, connected_at = ? WHERE id = ?",
                     (status, crm._now() if status == "connected" else "", row["id"]))
        crm._log(conn, agency_id=row["agency_id"], client_id=None, batch_id=uuid.uuid4().hex, actor=ADMIN_ACTOR,
                 action="domain." + ("connect" if status == "connected" else "disconnect"), target_type="domain",
                 target_id=row["id"], summary=f"Domain {clean} {'connected' if status == 'connected' else 'disconnected'} by Solwise")


def connect_domain(crm: CrmService, host: str, agency_id: int | None = None) -> None:
    """After the hostname is set up at Cloudflare: Solwise now serves it with that agency's brand. ``agency_id`` is the
    agency Solwise checked owns the domain (the admin command requires it); a claim by any other agency is refused."""
    _set_status(crm, host, "connected", agency_id)


def disconnect_domain(crm: CrmService, host: str) -> None:
    _set_status(crm, host, "waiting")


def all_domains(crm: CrmService) -> list[dict[str, Any]]:
    with crm._reading() as conn:
        return [dict(r) for r in conn.execute("SELECT d.host, d.status, d.agency_id, a.name AS agency_name FROM agency_domains "
                                              "d JOIN agencies a ON a.id = d.agency_id ORDER BY d.status, d.host")]


# ------------------------------------------------------------------ public (no sign in)
def public(crm: CrmService, agency_id: int | None) -> dict[str, Any] | None:
    """What a public page, the phone app or an email shows; None when the agency saved no brand."""
    if agency_id is None:
        return None
    with crm._reading() as conn:
        row = _row(conn, agency_id)
    if row is None:
        return None
    return {"agency_id": agency_id, "name": row["display_name"], "accent": row["accent"],
            "support_email": row["support_email"], "show_powered": bool(row["show_powered"]),
            "has_logo": bool(row["logo_type"])}


def logo(crm: CrmService, agency_id: int) -> tuple[bytes, str] | None:
    with crm._reading() as conn:
        row = conn.execute("SELECT logo, logo_type FROM agency_brand WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is None or not row["logo_type"] or row["logo"] is None:
        return None
    return bytes(row["logo"]), row["logo_type"]


def agency_for_host(crm: CrmService, raw_host: str) -> int | None:
    """The agency whose connected domain this Host value names; None for every other host (waiting ones too)."""
    host = host_of(raw_host)
    if not host:
        return None
    with crm._reading() as conn:
        row = conn.execute("SELECT agency_id FROM agency_domains WHERE host = ? AND status = 'connected'", (host,)).fetchone()
    return int(row[0]) if row else None


def connected_host(crm: CrmService, agency_id: int | None) -> str | None:
    if agency_id is None:
        return None
    with crm._reading() as conn:
        row = conn.execute("SELECT host FROM agency_domains WHERE agency_id = ? AND status = 'connected' ORDER BY id LIMIT 1",
                           (agency_id,)).fetchone()
    return str(row[0]) if row else None


def sender_name(conn: sqlite3.Connection, agency_id: int) -> str:
    """The name emails to client users come from (inside a store connection); '' when none is saved."""
    row = conn.execute("SELECT display_name FROM agency_brand WHERE agency_id = ?", (agency_id,)).fetchone()
    return str(row[0]) if row and row[0] else ""
