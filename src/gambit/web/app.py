"""The gambit. discovery web app: small, server-rendered and meant for one person's computer.

It listens on 127.0.0.1 only. Without accounts it is one person's tool with no login, so it must
not be exposed to a network. With accounts on (``GAMBIT_AUTH_ENABLED``), workspace pages and every
route that can call a paid service need a verified user, and website research is kept per account.
Searches run only when the Discover button is clicked. Live searches go to the public
Overpass API, at most one at a time and no more often than every COOLDOWN_SECONDS.
Results are saved through the existing ingestion pipeline and read back from SQLite.
Demo mode uses fictional records and a separate database file, never the real one.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import logging
import math
import os
import re
import secrets
import sqlite3
import sys
import threading
import urllib.parse
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from flask import Flask, abort, g, make_response, redirect, render_template, request, session, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

from gambit.auth import access
from gambit.auth import client as auth_client
from gambit.auth import security as auth_security
from gambit.auth.config import auth_enabled, load_auth_config
from gambit.auth.session_db import SessionStoreError, SQLiteSessionStore
from gambit.auth.sessions import DEFAULT_ABSOLUTE_TTL_SECONDS, SessionStore
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository
from gambit.insights import glossary
from gambit.balance_store import BalanceStore
from gambit.documents_store import DocumentStore
from gambit.sources_store import SourceStore
from gambit.insights.chat_store import ChatStore
from gambit.insights.ledger import AiLedger, limits_from_env, pricing_from_env
from gambit.insights.metering import RunMeter, tool_fee_micro_from_env

from gambit.db.connection import (
    SchemaVersionError,
    UnsafeDatabasePathError,
    connect,
    init_db,
    resolve_db_path,
)
from gambit.discovery import business_types, geocoding, overpass, service, suggestions
from gambit.finance import companies as finance_companies
from gambit.finance import demo as finance_demo
from gambit.finance import workspace
from gambit.web.help_flow import register_help_routes
from gambit.web import sol_limits
from gambit.web.sol_routes import register_sol_routes
from gambit.web.home_page import build_home, doc_period
from gambit.web import home_glance
from gambit.insights.patterns import notable_patterns
from gambit.insights.viewmodel import build_dashboard
from gambit.web import apple_story, financials, onboarding, welcome
from gambit.web.diagnosis import register_diagnosis_routes
from gambit.sales_store import SalesStore
from gambit.web import balance_flow, docs_flow, pdf_flow, sales_flow
from gambit.web.held_uploads import HeldUploads
from gambit.web.auto_save import auto_on
from gambit.web.upload_limits import UploadRateLimit
from gambit.web.chat_limits import ChatRateLimit
from gambit.web.waitlist import Waitlist, clean_email
from gambit.web.areas_page import load_owner_data, register_areas_routes
from gambit.web.charts import grouped_bar_chart
from gambit.web import overview_page
from gambit.insights.patterns import money_text as _money_text
from gambit.insights.owner_overview import pl_period_text
from gambit.web.sales_report import register_report_routes
from gambit.research import groq
from gambit.research import service as research_service
from gambit.research import store as research_store
from gambit.research import discovery as site_discovery
from gambit.research import websites, workflow
from gambit.research.pages import COVERAGE_LABELS, reclassify_saved_report
from gambit.research.safe_fetch import SiteFetcher
from gambit.research.deep_research import store as deep_store
from gambit.research.deep_research.agent import run_deep_research
from gambit.research.deep_research.contracts import SOURCE_FIRST, ClarificationNeeded, DeepResearchError, ResearchRequest

log = logging.getLogger(__name__)

COOLDOWN_SECONDS = 5  # minimum gap between live searches, to be polite to the free service
DEFAULT_PORT = 5000
# M5.2: business search is paused in the running app (owner decision, 2026-10-11). The panel says it is on the way, and
# no map or geocoding request can run. Flip to False to bring search back unchanged. Tests build apps unpaused by default.
SEARCH_PAUSED = True
BUSINESS_LIST_LIMIT = 100
_BUSINESS_REF = re.compile(r"[A-Za-z0-9_-]{1,64}")  # shape of a saved business id in a query string
TYPE_INPUT_LIMIT = 80  # longest typed business type kept; the form field allows 60
INVALID_ZIP_MESSAGE = "Enter a five-digit U.S. ZIP code, like 93401."
INVALID_RADIUS_MESSAGE = "Choose a radius of 5, 10, 25 or 50 miles."
ZIP_SAMPLE_MESSAGE = "Sample data has no locations, so ZIP and radius are not used. Clear the ZIP box, or switch to live data."
DEFAULT_RADIUS_MILES = 10
INVALID_NAME_MESSAGE = (
    "Enter at least three letters or numbers (and at most 60), such as part of a business name, "
    "or choose one of the business types."
)

# Workspace pages and every route that can call OpenStreetMap, Groq or a website. With accounts on,
# each needs a verified user; without accounts the app is one person's local tool and they stay open.
from gambit.web.workspace_routes import ENDPOINTS as WORKSPACE_ENDPOINTS, daily_from_env as workspace_daily, register_workspace_routes
from gambit.workspace.store import WorkspaceStore
from gambit.integrations import config as integrations_config
from gambit.integrations.http import default_opener as calendar_default_opener
from gambit.integrations.service import Calendars
from gambit.integrations.store import IntegrationsStore
from gambit.web.calendar_connections import ENDPOINTS as CALENDAR_ENDPOINTS, register_calendar_connection_routes
from gambit.billing.gateway import config_from_env as stripe_config_from_env
from gambit.billing.store import BillingStore
from gambit.brief.store import DraftStore
from gambit.web.billing_routes import ENDPOINTS as BILLING_ENDPOINTS, Billing, MeteredLedger, register_billing_routes
from gambit.web.brief_routes import ENDPOINTS as BRIEF_ENDPOINTS, register_brief_routes

PRIVATE_ENDPOINTS = frozenset({
    "workspace", "explore", "discover", "businesses", "research_run", "research_view",
    "website_form", "website_submit", "companies", "company",
    "financials", "financials_template", "financials_upload", "financial_report", "financial_explain", "financial_delete",
    "source_change", "source_check",
    "financial_chat", "financial_chat_clear",
    "financial_check", "financial_check_download", "financial_check_answers", "financial_check_analyse", "financial_check_cancel",
    "financial_check_kind", "financial_check_columns", "financial_check_ai_suggest", "financial_check_sheet",
    "financial_balance_report", "financial_balance_delete", "financial_check_help", "financial_check_pdf_read", "financial_check_review", "financial_check_review_decide", "financial_batch", "financial_batch_review", "financial_document_report", "financial_document_delete",
    "sales_overview", "sales_download", "sales_report", "sales_products_csv", "account_delete_data", "sales_delete", "sales_delete_names", "areas", "dashboard", "areas_retention", "areas_pricing",
    "business_diagnosis", "sol_panel", "sol_ask", "sol_consent", "sol_clear", "upload_summary_dismiss",
    *WORKSPACE_ENDPOINTS,   # 2026-10-20: the Workspace (chat, plans, calendar), all private and owner-scoped
    *CALENDAR_ENDPOINTS,    # 2026-10-20: connected calendars (Google Calendar, Calendly)
    *BILLING_ENDPOINTS,     # 2026-11-08: billing, checkout return and access codes (signed in, never behind the paywall)
    *BRIEF_ENDPOINTS,       # 2026-11-08: the first paid task after the free brief
})
# 2026-10-20 (owner): with the beta access code on, these need an account that has entered the code (or is older than the gate).
ACCESS_GATED_ENDPOINTS = PRIVATE_ENDPOINTS | {"deep_research_home", "deep_research_start", "deep_research_report"}
# A POST-only route returns to its page after sign-in.
_RETURN_AFTER_LOGIN = {
    "source_change": "/workspace", "source_check": "/workspace", "account_delete_data": "/account",
    "discover": "/explore", "financials_upload": "/workspace", "financial_explain": "/financials", "financial_delete": "/financials",
    "financial_chat": "/financials", "financial_chat_clear": "/financials", "financial_balance_delete": "/workspace", "financial_check_help": "/workspace", "financial_check_pdf_read": "/workspace", "financial_check_review": "/workspace", "financial_check_review_decide": "/workspace", "financial_batch_review": "/workspace", "financial_document_delete": "/workspace",
    "financial_check_answers": "/workspace", "financial_check_analyse": "/workspace", "financial_check_cancel": "/workspace",
    "financial_check_kind": "/workspace", "financial_check_sheet": "/workspace", "financial_check_columns": "/workspace", "financial_check_ai_suggest": "/workspace",
    "sales_delete": "/workspace", "sales_delete_names": "/workspace",
    "sol_ask": "/workspace", "sol_consent": "/workspace", "sol_clear": "/workspace", "upload_summary_dismiss": "/workspace",
    **{endpoint: "/work/chat" for endpoint in WORKSPACE_ENDPOINTS},   # a Workspace POST returns to the Workspace after sign-in
    **{endpoint: "/work/connections" for endpoint in CALENDAR_ENDPOINTS},
}


class AuthConfigurationError(RuntimeError):
    """Accounts were asked for (GAMBIT_AUTH_ENABLED) but the settings are missing or invalid."""


class DeploymentConfigurationError(RuntimeError):
    """GAMBIT_ENV is not 'local' or 'production', or production was asked for with accounts off (launch gate D3)."""


PUBLIC_URL_VAR = "GAMBIT_PUBLIC_URL"  # e.g. https://solwise.org: the address every emailed link (confirm, reset) points to
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]", "0.0.0.0"})


def public_base_url(environ: Any) -> str | None:
    """GAMBIT_PUBLIC_URL as scheme://host[:port], or None when unset. Only https, except a loopback address for local work;
    no path, query or credentials. A wrong value stops the app rather than emailing people a broken link (2026-10-15)."""
    raw = str((environ if environ is not None else os.environ).get(PUBLIC_URL_VAR, "") or "").strip().rstrip("/")
    if not raw:
        return None
    parts = urllib.parse.urlsplit(raw)
    host = (parts.hostname or "").lower()
    if (parts.scheme not in ("https", "http") or not host or parts.path or parts.query or parts.fragment or parts.username
            or (parts.scheme == "http" and host not in _LOOPBACK_HOSTS)):
        raise DeploymentConfigurationError(f"{PUBLIC_URL_VAR} must look like https://solwise.org (no path).")
    return f"{parts.scheme}://{parts.netloc.lower()}"


ENV_VAR = "GAMBIT_ENV"  # "local" (the default) or "production"; production is also the gambit.web.wsgi entry


class AiConfigurationError(RuntimeError):
    """A GAMBIT_AI_* price or limit is not a valid amount. The app will not guess at spending limits."""

# Filters for the results of the latest search: (key, label).
RESULT_FILTERS = (
    ("all", "All"),
    ("new", "New"),
    ("saved", "Already saved"),
    ("review", "Needs review"),
    ("website", "Has website"),
)


def _matches(row: service.BusinessRow, show: str) -> bool:
    if show == "new":
        return row.status == "new"
    if show == "saved":
        return row.status in ("known", "known_changed")
    if show == "review":
        return row.status == "known_changed" or row.possible_duplicate
    if show == "website":
        return bool(row.website_url)
    return True


class _State:
    def __init__(self, paths: dict[str, Any], fetch: service.Fetch, clock: Callable[[], float]):
        self.paths = paths
        self.fetch = fetch
        self.clock = clock
        self.ready: set[str] = set()  # modes whose database has been initialised
        self.init_lock = threading.Lock()
        self.search_lock = threading.Lock()  # one search at a time
        self.last: dict[tuple[str, str], dict[str, Any]] = {}  # most recent outcome per (mode, viewer)
        self.last_live_search: float | None = None
        # AI research: where reports live, how pages and the model are reached, and the outcome
        # of the latest run per business (shown once on the research page after the redirect).
        self.research_dir: Any = None
        self.site_fetcher_factory: research_service.FetcherFactory = SiteFetcher
        self.client_factory: research_service.ClientFactory | None = None
        self.environ: Any = None
        self.research_lock = threading.Lock()  # one research run at a time
        self.websites_dir: Any = None  # analyst-confirmed websites (JSON files beside the database)
        self.discovery_dir: Any = None  # saved website searches (JSON files beside the database)
        self.website_lock = threading.Lock()  # one website check at a time
        # Notices and latest-search outcomes are keyed by (viewer, ...) so one account never sees another's.
        self.website_notes: dict[tuple[str, str], Any] = {}
        self.research_notes: dict[tuple[str, str], dict[str, Any]] = {}
        self.geocoder: Any = None  # resolves a typed city to a validated area (set in create_app)
        # Authentication (optional; set in create_app). ``auth_config`` is None when auth is
        # disabled: the auth routes show a "not configured" page and the app is the local
        # single-person tool. Asking for auth with bad settings stops create_app instead.
        self.auth_config: Any = None
        self.public_url: str | None = None  # GAMBIT_PUBLIC_URL, for emailed links
        self.auth_client_factory: Callable[[Any], Any] | None = None
        self.sessions: Any = None
        self.login_throttle: Any = None
        # Beta access code (2026-10-20): on with GAMBIT_ACCESS_CODE, and always in production with accounts on.
        self.access_code: str = ""
        self.access_store: Any = None  # access.AccessStore when the gate is on, else None
        self.access_throttle: Any = None
        # Paywall (2026-11-08): on in production with accounts on (or with GAMBIT_PAYWALL=1); None leaves the app free.
        self.billing: Any = None
        # Deep Research: owner-scoped reports beside the database; one run at a time.
        self.deep_research_dir: Any = None
        self.deep_research_lock = threading.Lock()

    @property
    def auth_on(self) -> bool:
        return self.auth_config is not None


def _mode() -> str:
    try:
        wanted = request.values.get("mode")
    except RequestEntityTooLarge:  # an over-size upload: the error page must still render, using the query string only
        wanted = request.args.get("mode")
    return "demo" if wanted == "demo" else "live"


def _require_same_origin() -> None:
    """Refuse form posts that come from another website."""
    if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
        abort(403)
    origin = request.headers.get("Origin")
    if origin is not None and origin != request.host_url.rstrip("/"):
        abort(403)


def create_app(
    *,
    db_path: str | None = None,
    demo_db_path: str | None = None,
    fetch: service.Fetch | None = None,
    clock: Callable[[], float] = time.monotonic,
    research_dir: str | None = None,
    websites_dir: str | None = None,
    discovery_dir: str | None = None,
    site_fetcher_factory: research_service.FetcherFactory | None = None,
    client_factory: research_service.ClientFactory | None = None,
    geocoder: geocoding.Geocoder | None = None,
    geocode_cache_dir: str | None = None,
    auth_client_factory: Callable[[Any], Any] | None = None,
    session_store: SessionStore | SQLiteSessionStore | None = None,
    sessions_db_path: str | None = None,
    deep_research_dir: str | None = None,
    books_db_path: str | None = None,
    ai_db_path: str | None = None,
    sales_db_path: str | None = None,
    chat_db_path: str | None = None,
    balance_db_path: str | None = None,
    documents_db_path: str | None = None,
    sources_db_path: str | None = None,
    environ: Any = None,
    search_paused: bool = False,
    held_uploads: HeldUploads | None = None,
    upload_limit: UploadRateLimit | None = None,
    production: bool = False,
    calendar_opener: Any = None,
    billing_db_path: str | None = None,
    stripe_gateway_factory: Any = None,
) -> Flask:
    """Build the app. ``fetch`` and ``clock`` can be replaced in tests; paths default to the
    per-user app-data folder (never OneDrive), with demo data in its own file beside it.
    The research arguments replace website access, the Groq client and the environment
    (where GROQ_API_KEY is read) so tests never touch the network. ``geocoder`` can be injected
    in tests; otherwise one is built, disabled unless the environment opts in. ``production`` (or GAMBIT_ENV=production)
    forces a Secure session cookie and needs accounts on (launch gate D3)."""
    deploy_env = environ if environ is not None else os.environ
    env_name = str(deploy_env.get(ENV_VAR) or "").strip()
    if env_name not in ("", "local", "production"):
        raise DeploymentConfigurationError(f"{ENV_VAR} must be 'local' or 'production' (got {env_name[:20]!r}).")
    production = production or env_name == "production"
    live_path = resolve_db_path(db_path)
    demo_path = resolve_db_path(demo_db_path) if demo_db_path else live_path.with_name("gambit-demo.db")
    state = _State({"live": live_path, "demo": demo_path}, fetch or overpass.fetch_elements, clock)
    state.research_dir = research_dir or research_store.research_dir_for(live_path)
    state.websites_dir = websites_dir or websites.websites_dir_for(live_path)
    state.discovery_dir = discovery_dir or site_discovery.discovery_dir_for(live_path)
    state.deep_research_dir = deep_research_dir or deep_store.deep_research_dir_for(live_path)
    if site_fetcher_factory is not None:
        state.site_fetcher_factory = site_fetcher_factory
    state.client_factory = client_factory
    state.search_paused = search_paused
    state.held_uploads = held_uploads or HeldUploads()  # uploads being checked: memory only, 15 minutes, per owner
    state.upload_limit = upload_limit or UploadRateLimit()  # 20 an hour, 60 a day per account, memory only (D5)
    state.chat_limit = ChatRateLimit()  # D4: 20 questions an hour, 60 a day, one at a time per account, memory only
    state.environ = environ
    if geocoder is not None:
        state.geocoder = geocoder
    else:
        cache_dir = geocode_cache_dir or geocoding.geocode_cache_dir_for(live_path)
        state.geocoder = geocoding.Geocoder(
            enabled=geocoding.geocoder_enabled(environ),
            endpoint=geocoding.endpoint_from(environ),
            cache_dir=cache_dir,
        )

    # Authentication wiring (optional, disabled unless the environment opts in and validates).
    state.auth_config = load_auth_config(environ)
    if state.auth_config is None and auth_enabled(environ):
        # Fail closed: never run with private pages open because an account setting is wrong.
        raise AuthConfigurationError(
            "GAMBIT_AUTH_ENABLED is set, but SUPABASE_URL (https), SUPABASE_PUBLISHABLE_KEY and "
            "GAMBIT_FLASK_SECRET_KEY (at least 32 characters) are not all set correctly."
        )
    state.production = production
    state.public_url = public_base_url(deploy_env)
    try:   # 2026-10-20: Google Calendar and Calendly; a half-set or invalid setting stops startup (fail closed)
        integrations = integrations_config.load(deploy_env)
    except integrations_config.IntegrationsConfigError as error:
        raise DeploymentConfigurationError(str(error)) from None
    if production and state.public_url and urllib.parse.urlsplit(state.public_url).hostname in _LOOPBACK_HOSTS:
        raise DeploymentConfigurationError(f"In production {PUBLIC_URL_VAR} cannot be this computer's own address.")
    if production and state.auth_config is not None and not state.public_url:
        log.warning("%s is not set: email links will use the address each request came in on.", PUBLIC_URL_VAR)
    if production and state.auth_config is None:
        # Without accounts every private page is open to anyone who can reach the server.
        raise DeploymentConfigurationError(
            "Production needs accounts on: set GAMBIT_AUTH_ENABLED, SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY and "
            "GAMBIT_FLASK_SECRET_KEY.")
    # With accounts on, sign-ins live in sessions.db (GAMBIT_SESSIONS_DB_PATH), so a restart keeps owners signed in
    # while GAMBIT_FLASK_SECRET_KEY stays the same. Without accounts no session is ever made: memory only, no file.
    if session_store is not None:
        state.sessions = session_store
    else:
        state.sessions = SQLiteSessionStore(sessions_db_path) if state.auth_config else SessionStore()
    state.login_throttle = auth_security.LoginThrottle()
    # Beta access code (2026-10-20, owner): one code sent to testers by email. In production the gate is always on with
    # accounts on, so a missing setting lets nobody new in (they join the waitlist) rather than opening sign-up.
    state.access_code = str(deploy_env.get(access.CODE_ENV_VAR) or "").strip()
    if state.auth_config is not None and (state.access_code or production):
        state.access_store = access.AccessStore(live_path.with_name("access.db"))
        state.access_store.started_at()  # fixed now, so accounts from before the gate keep signing in as before
        state.access_throttle = auth_security.LoginThrottle(max_attempts=5, window_seconds=3600)
        if not state.access_code:
            log.warning("%s is not set: new accounts cannot enter a code and can only join the waitlist.",
                        access.CODE_ENV_VAR)
    # Paywall (2026-11-08): with accounts on, production always charges (GAMBIT_PAYWALL=1 turns it on locally). Missing
    # Stripe settings close checkout only; paid routes stay locked, so turning sales off never opens them.
    paywall_wanted = str(deploy_env.get("GAMBIT_PAYWALL", "") or "").strip().lower() in ("1", "true", "yes", "on")
    if state.auth_config is not None and (production or paywall_wanted):
        billing_store = BillingStore(billing_db_path or deploy_env.get("GAMBIT_BILLING_DB_PATH") or live_path.with_name("billing.db"))
        billing_store.fixed_time("paywall_started_at")
        stripe_config, stripe_missing = stripe_config_from_env(deploy_env, state.public_url)
        if stripe_missing:
            log.warning("Checkout is closed until these settings are present: %s", ", ".join(stripe_missing))
        state.billing = Billing(billing_store, stripe_config, stripe_missing, gateway_factory=stripe_gateway_factory)
    # The client factory builds a stateless AuthClient from the config; tests inject a fake.
    state.auth_client_factory = auth_client_factory or (lambda cfg: auth_client.AuthClient(cfg))

    # AI prices and spending limits come from the environment and are validated now: an invalid value stops
    # the app rather than leaving spending unlimited or unpriced.
    try:
        ai_pricing, ai_limits, ai_search_fee = pricing_from_env(environ), limits_from_env(environ), tool_fee_micro_from_env(environ)
        sol_daily = sol_limits.daily_questions_from_env(environ)
    except ValueError as error:
        raise AiConfigurationError(str(error)) from None
    state.sol_limit = sol_limits.make_limit(sol_daily)  # Sol: per-account daily questions, memory only
    state.workspace_limit = ChatRateLimit(per_hour=workspace_daily(environ if environ is not None else os.environ),
                                          per_day=workspace_daily(environ if environ is not None else os.environ))

    app = Flask(__name__)
    app.extensions["gambit"] = state
    app.config["MAX_CONTENT_LENGTH"] = financials.REQUEST_LIMIT  # uploads are small by design; larger requests get a 413
    # The session cookie carries only an opaque id; it must still be signed. Use the configured
    # secret when auth is on, otherwise an ephemeral per-process key (no auth cookies are issued
    # when auth is off, so this only needs to be present, not stable).
    app.secret_key = state.auth_config.flask_secret_key if state.auth_config else secrets.token_urlsafe(32)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_NAME="gambit_session",
        # A signed-in cookie lives as long as the session can (7 days), so closing the browser does not sign the owner
        # out; the server still ends the session after 12 idle hours or 7 days.
        PERMANENT_SESSION_LIFETIME=timedelta(seconds=DEFAULT_ABSOLUTE_TTL_SECONDS),
        # Do not re-send the cookie on every page: its 7-day expiry counts from sign-in (it is re-sent only when the
        # session changes, e.g. at sign-in or sign-out).
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    # Behind an HTTPS tunnel or proxy (opt-in): trust its X-Forwarded-Proto/Host so the browser's https:// origin matches,
    # and send the session cookie over HTTPS only. Off by default, so forwarded headers are otherwise ignored.
    proxy_env = environ if environ is not None else os.environ
    if str(proxy_env.get("GAMBIT_TRUST_PROXY", "")).strip() in ("1", "true", "True", "yes", "on"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)  # type: ignore[method-assign]
        app.config["SESSION_COOKIE_SECURE"] = True
    if production:  # always HTTPS-only in production (HttpOnly and SameSite=Lax are set above for every mode)
        app.config["SESSION_COOKIE_SECURE"] = True

    def database(mode: str) -> sqlite3.Connection:
        cache = g.setdefault("databases", {})
        if mode not in cache:
            conn = connect(state.paths[mode])
            try:
                with state.init_lock:
                    if mode not in state.ready:
                        init_db(conn)
                        state.ready.add(mode)
            except BaseException:
                conn.close()
                raise
            cache[mode] = conn
        return cache[mode]

    @app.teardown_appcontext
    def close_databases(_error: BaseException | None) -> None:
        for conn in g.pop("databases", {}).values():
            conn.close()

    app.jinja_env.globals["glossary"] = glossary.lookup  # V1 2A: fixed term explanations, also inside imported macros

    @app.url_defaults
    def version_static_files(endpoint: str, values: dict[str, Any]) -> None:
        """Stylesheet and script links carry the file's change time, so a browser that cached an old copy (static files are cached for hours)
        fetches the new one after an update."""
        if endpoint == "static" and "v" not in values and str(values.get("filename", "")).endswith((".css", ".js")):  # not fonts: their preload must match the CSS
            try:
                values["v"] = int((Path(app.static_folder or "") / values["filename"]).stat().st_mtime)
            except OSError:
                pass

    @app.context_processor
    def template_helpers() -> dict[str, Any]:
        mode = _mode()

        def mode_url(endpoint: str, **values: Any) -> str:
            if mode == "demo":
                values["mode"] = "demo"
            return url_for(endpoint, **values)

        return {
            "mode": mode,
            "mode_url": mode_url,
            "search_paused": state.search_paused,
            "auto_save_on": auto_on(state.environ),
            "status_labels": service.STATUS_LABELS,
            "attribution": overpass.ATTRIBUTION,
            "copyright_url": overpass.COPYRIGHT_URL,
            "cooldown_seconds": COOLDOWN_SECONDS,
            "verification_labels": websites.METHODS,
            "csp_nonce": _csp_nonce(),
            # 2026-10-20: the Add reports panel (on every signed-in page) states the real limits
            "upload_rules": {"files": financials.MAX_BATCH_FILES, "pl_mb": financials.UPLOAD_LIMIT // (1024 * 1024),
                             "sales_mb": financials.SALES_UPLOAD_LIMIT // (1024 * 1024)},
        }

    @app.before_request
    def require_sign_in() -> Any:
        """With accounts on, a private endpoint needs a user confirmed with Supabase on this request,
        checked before the route runs, so a signed-out request never reaches a search, fetch or model.
        With the access code on, a signed-in account that has not entered it goes to the code page instead."""
        if not state.auth_on or request.endpoint not in ACCESS_GATED_ENDPOINTS:
            return None
        back = (request.full_path.rstrip("?") if request.method == "GET"
                else _RETURN_AFTER_LOGIN.get(request.endpoint, request.path))
        user = current_user()
        if request.endpoint in PRIVATE_ENDPOINTS:
            g.user = user
            if user is None:
                return redirect(url_for("login", next=back))
        if user is not None and state.billing is not None:
            if not state.billing.entitlement_for(user.id).active:
                state.billing.beta_grace(user.id, state.access_store is not None and let_in(user))
            blocked = state.billing.gate(user, request.endpoint, back)
            return None if blocked is None else _no_store(make_response(blocked))
        if user is not None and not let_in(user):
            return _no_store(make_response(redirect(url_for("access_page", next=back))))
        return None

    @app.teardown_request
    def billing_usage(_error: BaseException | None) -> None:
        """Count the analysis or AI reply this request completed; release any hold it did not use."""
        if state.billing is not None and request.endpoint is not None:
            try:
                state.billing.finish_request()
            except Exception as error:  # noqa: BLE001 - a counting failure must not turn a finished page into an error
                log.error("Usage could not be recorded (%s)", type(error).__name__)

    def let_in(user: Any) -> bool:
        """Whether this account may see private pages: always without the gate; with it, once the code was entered, or
        when the account (or this sign-in) is older than the gate."""
        store = state.access_store
        if store is None or store.is_unlocked(user.id):
            return True
        started = store.started_at()
        if user.created_at is not None and user.created_at < started:
            store.unlock(user.id, "existing account")
            return True
        stored = _current_session()
        if stored is not None and stored.user_id == user.id and stored.created_at < started:
            store.unlock(user.id, "existing sign-in")
            return True
        return False

    def _csp_nonce() -> str:
        """One random value per response; only inline scripts carrying it may run (2026-10-15 security review)."""
        if "csp_nonce" not in g:
            g.csp_nonce = secrets.token_urlsafe(16)
        return g.csp_nonce

    @app.after_request
    def security_headers(response: Any) -> Any:
        """2026-10-15 (tester saw a fake "13 viruses" notification; nothing in Solwise caused it): the browser is told to
        run only Solwise's own scripts and Cloudflare's analytics beacon (added at Cloudflare's edge), never to frame
        Solwise inside another site, never to guess a file's type, and to send other sites no full addresses."""
        headers = response.headers
        headers.setdefault("Content-Security-Policy", "; ".join((
            "default-src 'self'",
            f"script-src 'self' 'nonce-{_csp_nonce()}' https://static.cloudflareinsights.com",
            "style-src 'self' 'unsafe-inline'",   # style attributes only; no stylesheet comes from elsewhere
            "img-src 'self' data:", "font-src 'self'",
            "connect-src 'self' https://cloudflareinsights.com",
            # 2026-11-08: a plan button posts here and is redirected to Stripe's hosted checkout or billing portal; browsers
            # apply form-action to that redirect, so exactly those two Stripe pages are allowed as well.
            "object-src 'none'", "base-uri 'self'", "form-action 'self' https://checkout.stripe.com https://billing.stripe.com",
            "frame-ancestors 'none'",
        )))
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
        return response

    @app.after_request
    def private_pages_not_cached(response: Any) -> Any:
        if state.auth_on and (request.endpoint in PRIVATE_ENDPOINTS or g.get("user") is not None):
            response.headers["Cache-Control"] = "no-store"
        return response

    def viewer() -> str:
        """Whose private state a private endpoint uses: the verified user's id with accounts on, ""
        for the local single-person app."""
        return g.user.id if state.auth_on else ""

    def research_dir_for(user_id: str) -> Any:
        """Website-research reports: one folder per account with accounts on (named by a hash of the
        id), the one local folder without. Reports from before accounts were on stay unseen."""
        if not state.auth_on:
            return state.research_dir
        if not user_id:
            raise ValueError("an account id is required")
        return Path(state.research_dir) / "accounts" / hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:32]

    def name_search_refusal(typed: str) -> dict[str, str] | None:
        """Why this text cannot be searched, or None when it can (as a name). Nothing is searched for a refusal."""
        if not typed:
            return {"code": "missing_type", "message": business_types.MISSING_MESSAGE}
        if overpass.name_category(typed) is None:
            return {"code": "invalid_name", "message": INVALID_NAME_MESSAGE}
        return None

    def _run_bounded(
        outcome: dict[str, Any], mode: str, category_key: str | None, *,
        area_key: str | None = None, area: overpass.Area | None = None, name_category: overpass.Category | None = None,
    ) -> dict[str, Any]:
        """Shared cooldown + discovery for a resolved category and a validated area. The area is
        either a fixed key or an ``Area`` object already range- and size-checked by geocoding;
        either way, only numeric bounds and fixed category filters reach the Overpass query."""
        with state.search_lock:
            if mode == "live":
                now = state.clock()
                if state.last_live_search is not None and now - state.last_live_search < COOLDOWN_SECONDS:
                    wait = math.ceil(COOLDOWN_SECONDS - (now - state.last_live_search))
                    outcome["error"] = {
                        "code": "cooldown",
                        "message": f"Please wait {wait} more second{'s' if wait != 1 else ''} before "
                        "searching OpenStreetMap again. The pause keeps Solwise polite to a free service.",
                    }
                    return outcome
                state.last_live_search = now  # counted even if the search fails
            try:
                outcome["run"] = service.run_discovery(
                    database(mode),
                    mode=mode,
                    category_key=category_key,
                    name_category=name_category,
                    area_key=area_key,
                    area=area,
                    fetch=state.fetch,
                )
            except overpass.DiscoveryError as error:
                outcome["error"] = {"code": error.code, "message": error.message}
            else:
                run = outcome["run"]
                if run.returned == 0 and mode == "live":  # an empty search, never an error: practical next steps
                    outcome["suggestions"] = suggestions.for_empty_search(
                        typed=outcome.get("typed", ""), name_search=bool(outcome.get("name_search")),
                        zip_code=outcome.get("zip", ""), radius=outcome.get("radius"),
                        larger_radius=outcome.get("larger_radius"), typed_location=outcome.get("typed_location", ""),
                    )
        return outcome

    def search(mode: str, category_key: str, area_key: str) -> dict[str, Any]:
        outcome: dict[str, Any] = {"category": category_key, "area": area_key}
        if category_key not in overpass.CATEGORIES or area_key not in overpass.AREAS:
            outcome["error"] = {
                "code": "invalid_choice",
                "message": "Please choose a location and an industry from the lists.",
            }
            return outcome
        return _run_bounded(outcome, mode, category_key, area_key=area_key)

    def search_by_type(mode: str, typed_text: str, area_key: str) -> dict[str, Any]:
        """Run a search for what an analyst typed against a fixed area. A supported category name searches
        that category; any other text is a business-name search. Either way only a fixed category key, or
        the strict pattern ``overpass.clean_name_query`` makes, can reach the Overpass query. Text with too
        little to search is refused without a search or a cooldown."""
        typed = onboarding.clean_text(typed_text, TYPE_INPUT_LIMIT)
        category_key = business_types.resolve(typed)
        if category_key is None:
            refusal = name_search_refusal(typed)
            if refusal is not None:
                return {"category": "", "area": area_key, "typed": typed, "supported": business_types.supported_labels(), "error": refusal}
            outcome: dict[str, Any] = {"category": "", "area": area_key, "typed": typed, "name_search": True,
                                       "supported": business_types.supported_labels()}
            if area_key not in overpass.AREAS:
                outcome["error"] = {"code": "invalid_choice", "message": "Please choose a location from the list."}
                return outcome
            return _run_bounded(outcome, mode, None, area_key=area_key, name_category=overpass.name_category(typed))
        outcome = search(mode, category_key, area_key)
        outcome["typed"] = typed
        return outcome

    def search_by_zip(
        outcome: dict[str, Any], mode: str, zip_typed: str, radius_text: str, category_key: str | None,
        name_category: overpass.Category | None,
    ) -> dict[str, Any]:
        """Search within a radius of a ZIP code. The ZIP and radius are validated first (a refusal makes no
        lookup and no search); the ZIP is resolved by the geocoder; the search then runs on the circle around
        that point. A ZIP that cannot be resolved is reported, never replaced by another place."""
        outcome["typed_zip"] = zip_typed[:12]
        zip_code = geocoding.normalize_zip(zip_typed)
        if zip_code is None:
            outcome["error"] = {"code": "invalid_zip", "message": INVALID_ZIP_MESSAGE}
            return outcome
        if radius_text == "":
            miles = DEFAULT_RADIUS_MILES
        elif radius_text in {str(choice) for choice in overpass.RADIUS_CHOICES}:
            miles = int(radius_text)
        else:
            outcome["error"] = {"code": "invalid_radius", "message": INVALID_RADIUS_MESSAGE}
            return outcome
        outcome["zip"], outcome["radius"] = zip_code, miles
        outcome["larger_radius"] = next((choice for choice in overpass.RADIUS_CHOICES if choice > miles), None)
        if mode == "demo":
            outcome["error"] = {"code": "zip_demo", "message": ZIP_SAMPLE_MESSAGE}
            return outcome
        try:
            place = state.geocoder.resolve_zip(zip_code)
        except geocoding.GeocodingError as error:
            # The location service's own failures get their own code: Overpass uses the same words
            # ("timeout", "unreachable"), and the two must not be mistaken for each other.
            service_failure = error.code in ("service_error", "timeout", "unreachable", "too_large", "unreadable")
            outcome["error"] = {"code": "location_service_error" if service_failure else error.code, "message": error.message}
            return outcome
        area = overpass.area_around(place.lat, place.lon, miles, key=f"zip:{zip_code}:r{miles}",
                                    label=f"ZIP {zip_code} (within {miles} miles)")
        outcome["area"], outcome["location_label"] = area.key, place.display_name
        return _run_bounded(outcome, mode, category_key, area=area, name_category=name_category)

    def search_by_type_and_location(
        mode: str, typed_type: str, typed_location: str, chosen_place: str | None = None,
        zip_code: str = "", radius_text: str = "",
    ) -> dict[str, Any]:
        """Resolve a typed business type and a typed city, then search the validated area.

        The business type is resolved first (no geocoding happens for an unsupported type, so a
        bad type costs no request and no cooldown). The location is resolved by the geocoder, which
        serves the cache first and only makes a live request when enabled. On ambiguity the outcome
        carries the candidate list for the person to choose from; nothing is searched until one
        place is chosen. Only the geocoder's validated numeric bounds reach the discovery service.
        """
        typed_t = onboarding.clean_text(typed_type, TYPE_INPUT_LIMIT)
        typed_loc = onboarding.clean_text(typed_location, TYPE_INPUT_LIMIT)
        outcome: dict[str, Any] = {
            "category": "", "area": "", "typed": typed_t, "typed_location": typed_loc,
            "supported": business_types.supported_labels(),
        }
        category_key = business_types.resolve(typed_t)
        name_category = None
        if category_key is None:
            refusal = name_search_refusal(typed_t)
            if refusal is not None:
                outcome["error"] = refusal
                return outcome
            name_category = overpass.name_category(typed_t)  # not a category: search listing names instead
            outcome["name_search"] = True
        else:
            outcome["category"] = category_key
        if zip_code.strip():  # a ZIP code stands in for the city, which is ignored
            return search_by_zip(outcome, mode, zip_code.strip(), radius_text, category_key, name_category)
        # A location that names a configured area (e.g. San Luis Obispo) resolves from the fixed
        # AREAS registry first, with no geocoding call, so it works in demo mode and when live
        # geocoding is disabled. Only a genuine city-name match resolves this way; an unrelated
        # city falls through to the geocoder and is never silently treated as a configured area.
        if not chosen_place:
            configured = onboarding.area_for_location(typed_loc)
            if configured is not None:
                outcome["area"] = configured.key
                outcome["location_label"] = configured.label
                return _run_bounded(outcome, mode, category_key, area_key=configured.key, name_category=name_category)
        try:
            if chosen_place:
                place = state.geocoder.resolve_choice(typed_loc, chosen_place)
            else:
                place = state.geocoder.resolve(typed_loc)
        except geocoding.GeocodingError as error:
            outcome["error"] = {"code": error.code, "message": error.message}
            if error.code == "ambiguous":
                outcome["candidates"] = [c.display_name for c in error.candidates]
            return outcome
        outcome["area"] = place.area.key
        outcome["location_label"] = place.display_name
        return _run_bounded(outcome, mode, category_key, area=place.area, name_category=name_category)

    def search_by_type(mode: str, typed_text: str, area_key: str) -> dict[str, Any]:
        """Run a search for what an analyst typed against a fixed area. A supported category name searches
        that category; any other text is a business-name search. Either way only a fixed category key, or
        the strict pattern ``overpass.clean_name_query`` makes, can reach the Overpass query. Text with too
        little to search is refused without a search or a cooldown."""
        typed = onboarding.clean_text(typed_text, TYPE_INPUT_LIMIT)
        category_key = business_types.resolve(typed)
        if category_key is None:
            refusal = name_search_refusal(typed)
            if refusal is not None:
                return {"category": "", "area": area_key, "typed": typed, "supported": business_types.supported_labels(), "error": refusal}
            outcome: dict[str, Any] = {"category": "", "area": area_key, "typed": typed, "name_search": True,
                                       "supported": business_types.supported_labels()}
            if area_key not in overpass.AREAS:
                outcome["error"] = {"code": "invalid_choice", "message": "Please choose a location from the list."}
                return outcome
            return _run_bounded(outcome, mode, None, area_key=area_key, name_category=overpass.name_category(typed))
        outcome = search(mode, category_key, area_key)
        outcome["typed"] = typed
        return outcome

    @app.get("/explore")
    def explore() -> str:
        if state.search_paused:
            return render_template("search_paused.html", page="discover")
        mode = _mode()
        last = state.last.get((mode, viewer()))
        show = request.args.get("show", "all")
        if show not in dict(RESULT_FILTERS):
            show = "all"
        all_rows = last["run"].rows if last and "run" in last else []
        # The way forward from a result: its research page (a plain link; nothing runs until the
        # button there is clicked). "Researched" is looked up in the viewer's own reports only.
        saved = [row for row in all_rows if row.business_id and not row.is_demo]
        researchable = {row.business_id for row in saved if research_service.is_eligible(row, mode)}
        researched = {row.business_id for row in saved if research_store.has_report(row.business_id, research_dir_for(viewer()))}
        return render_template(
            "index.html",
            researchable=researchable,
            researched=researched,
            page="discover",
            categories=list(overpass.CATEGORIES.values()),
            type_suggestions=business_types.suggestions(),
            supported_types=business_types.supported_labels(),
            areas=list(overpass.AREAS.values()),
            stats=service.overview(database(mode)),
            last=last,
            filters=RESULT_FILTERS,
            show=show,
            counts={key: sum(_matches(row, key) for row in all_rows) for key, _ in RESULT_FILTERS},
            rows=[row for row in all_rows if _matches(row, show)],
        )

    @app.post("/discover")
    def discover() -> Any:
        _require_same_origin()
        if state.search_paused:  # nothing is searched, geocoded or saved
            return render_template("search_paused.html", page="discover")
        mode = _mode()
        if "location" in request.form:  # the Discover page: typed business type + typed city
            state.last[mode, viewer()] = search_by_type_and_location(
                mode,
                request.form.get("business_type", ""),
                request.form["location"],
                request.form.get("chosen_place") or None,
                request.form.get("zip", ""),
                request.form.get("radius", ""),
            )
        elif "business_type" in request.form:  # a typed type against a fixed area key
            state.last[mode, viewer()] = search_by_type(mode, request.form["business_type"], request.form.get("area", ""))
        else:  # a category key posted directly (still validated against the fixed list)
            state.last[mode, viewer()] = search(mode, request.form.get("category", ""), request.form.get("area", ""))
        return redirect(url_for("explore", mode="demo" if mode == "demo" else None, _anchor="results"))

    @app.get("/businesses")
    def businesses() -> str:
        conn = database(_mode())
        q = request.args.get("q", "").strip()[:80]
        industry = request.args.get("industry", "").strip()
        website_only = request.args.get("website") == "1"
        mode = _mode()
        confirmed = (
            tuple(sorted({*websites.confirmed_ids(state.websites_dir), *site_discovery.selected_ids(state.discovery_dir)}))
            if mode == "live"
            else ()
        )
        rows = service.saved_businesses(
            conn,
            BUSINESS_LIST_LIMIT,
            query=q or None,
            industry=industry or None,
            with_website=website_only,
            also_with_website=confirmed,
        )
        if mode == "live":
            site_discovery.apply_discovered(rows, state.discovery_dir)
            websites.apply_confirmed(rows, state.websites_dir)
        stats = service.overview(conn)
        if confirmed:  # confirmed websites count as websites even though the database holds none
            marks = ",".join("?" for _ in confirmed)
            stats["with_website"] += conn.execute(
                f"SELECT COUNT(*) FROM businesses WHERE primary_domain IS NULL AND id IN ({marks})", confirmed
            ).fetchone()[0]
        return render_template(
            "businesses.html",
            page="saved",
            rows=rows,
            researchable={row.business_id for row in rows if research_service.is_eligible(row, mode)},
            researched={
                row.business_id for row in rows
                if row.business_id and research_store.has_report(row.business_id, research_dir_for(viewer()))
            },
            stats=stats,
            industries=service.industries(conn),
            q=q,
            industry=industry,
            website_only=website_only,
            filtered=bool(q or industry or website_only),
        )

    def research_notice(business: service.BusinessRow, search_again: bool = False) -> dict[str, Any]:
        """Research one business: find its website if needed, then analyse it. This is the only place
        the web and the model are used for research."""
        if not research_service.is_eligible(business, "live"):
            return {"error": {"code": "not_eligible", "message": "Only saved, real businesses can be researched."}}
        if not state.research_lock.acquire(blocking=False):
            return {"error": {"code": "busy", "message": "Another research run is still in progress. Wait for it to finish, then try again."}}
        try:
            outcome = workflow.run_business_research(
                database("live"),
                business,
                research_dir=research_dir_for(viewer()),
                discovery_dir=state.discovery_dir,
                websites_dir=state.websites_dir,
                fetcher_factory=state.site_fetcher_factory,
                client_factory=state.client_factory,
                environ=state.environ,
                search_again=search_again,
            )
            return {
                "ok": True,
                "from_cache": outcome.research.from_cache,
                "searched": outcome.searched,
                "found_by_search": outcome.discovery is not None and outcome.research.report.get("website_source") == "groq_discovery",
            }
        except research_service.ResearchError as error:
            return {"error": {"code": error.code, "message": error.message}}
        except Exception:  # never show a traceback to the page
            app.logger.exception("research failed")
            return {"error": {"code": "unexpected", "message": "Research stopped unexpectedly and nothing was saved."}}
        finally:
            state.research_lock.release()

    @app.post("/research/<business_id>")
    def research_run(business_id: str) -> Any:
        """The only route that starts research. It never runs on GET, refresh or filtering."""
        _require_same_origin()
        if state.search_paused:  # launch gate D4: no paid call or shared write while search is paused
            return _no_store(make_response(render_template("search_paused.html", page="discover")))
        if _mode() != "live":
            abort(404)
        business = service.business_by_id(database("live"), business_id)
        if business is None:
            abort(404)
        state.research_notes[viewer(), business_id] = research_notice(business, search_again=request.form.get("search_again") == "1")
        return redirect(url_for("research_view", business_id=business_id))

    @app.get("/research/<business_id>")
    def research_view(business_id: str) -> str:
        """Show the saved report. Read-only: no website or AI request is ever made here."""
        if _mode() != "live":
            abort(404)
        business = service.business_by_id(database("live"), business_id)
        if business is None:
            abort(404)
        site_discovery.apply_discovered([business], state.discovery_dir)
        websites.apply_confirmed([business], state.websites_dir)
        try:
            search = site_discovery.load_discovery(business_id, state.discovery_dir)
        except research_store.ReportError:
            search = None
        report, problem = None, None
        try:
            report = research_store.load_report(business_id, research_dir_for(viewer()))
            if report is not None:
                report = reclassify_saved_report(report)  # display only; nothing is written on a GET
        except research_store.ReportError as error:
            problem = str(error)
        return render_template(
            "research.html",
            page="saved",
            business=business,
            report=report,
            problem=problem,
            notice=state.research_notes.pop((viewer(), business_id), None),
            can_research=research_service.is_eligible(business, "live"),
            model_id=groq.MODEL_ID,
            coverage_labels=COVERAGE_LABELS,
            search=search,
            outcome_labels=site_discovery.OUTCOME_LABELS,
        )

    def render_website(business: service.BusinessRow, status: int = 200, **context: Any) -> tuple[str, int]:
        """The add/confirm-website page. ``business`` is the plain database row."""
        shown = dataclasses.replace(business)
        site_discovery.apply_discovered([shown], state.discovery_dir)
        websites.apply_confirmed([shown], state.websites_dir)
        try:
            record = websites.load_confirmed(business.business_id or "", state.websites_dir)
        except research_store.ReportError:
            record = None
        return (
            render_template(
                "website.html",
                page="saved",
                business=shown,
                osm_url=business.website_url,
                record=record,
                **context,
            ),
            status,
        )

    def live_business(business_id: str) -> service.BusinessRow:
        if _mode() != "live":
            abort(404)
        business = service.business_by_id(database("live"), business_id)
        if business is None or business.is_demo:
            abort(404)
        return business

    @app.get("/website/<business_id>")
    def website_form(business_id: str) -> tuple[str, int]:
        """Read-only: shows the website status and the form. Nothing is fetched here."""
        business = live_business(business_id)
        return render_website(
            business, notice=state.website_notes.pop((viewer(), business_id), None),
            value=request.args.get("url", "")[:websites.MAX_URL_CHARS], outcome=None, error=None,
        )

    @app.post("/website/<business_id>")
    def website_submit(business_id: str) -> Any:
        """Check a website against the saved business and, if it matches, save it as confirmed."""
        _require_same_origin()
        if state.search_paused:  # launch gate D4: no paid call or shared write while search is paused
            return _no_store(make_response(render_template("search_paused.html", page="discover")))
        business = live_business(business_id)
        value = request.form.get("url", "")[:websites.MAX_URL_CHARS + 50]
        attest = request.form.get("attest") == "1"
        replace = request.form.get("replace") == "1"
        context: dict[str, Any] = {"notice": None, "value": value, "outcome": None, "error": None}
        if not state.website_lock.acquire(blocking=False):
            context["error"] = "Another website check is still running. Wait for it to finish, then try again."
            return render_website(business, **context)
        try:
            outcome = websites.confirm_website(
                database("live"),
                business,
                value,
                directory=state.websites_dir,
                fetcher_factory=state.site_fetcher_factory,
                attest=attest,
                replace=replace,
                discovery_directory=state.discovery_dir,
            )
        except websites.WebsiteError as error:
            context["error"] = error.message
            return render_website(business, **context)
        except Exception:  # never show a traceback to the page
            app.logger.exception("website check failed")
            context["error"] = "The website check stopped unexpectedly and nothing was saved."
            return render_website(business, **context)
        finally:
            state.website_lock.release()
        if outcome.status == "saved":
            state.website_notes[viewer(), business_id] = outcome
            return redirect(url_for("website_form", business_id=business_id))
        context.update(outcome=outcome, replace=replace)
        return render_website(business, **context)

    # ---- home, analyst entry and the guided business-owner flow -----------------------------------
    # The flow keeps its state in the page address (name, place, chosen business, chosen goals), so
    # nothing is stored, a refresh repeats only a read, and nothing here starts research by itself.

    def with_websites(rows: list[service.BusinessRow], mode: str) -> list[service.BusinessRow]:
        if mode == "live":
            site_discovery.apply_discovered(rows, state.discovery_dir)
            websites.apply_confirmed(rows, state.websites_dir)
        return rows

    def flow_args() -> dict[str, str]:
        return {
            "name": onboarding.clean_text(request.values.get("name")),
            "location": onboarding.clean_text(request.values.get("location")),
        }

    def required_errors() -> dict[str, str]:
        args, errors = flow_args(), {}
        if not args["name"]:
            errors["name"] = "Enter your business's name."
        if not args["location"]:
            errors["location"] = "Enter the city or area where it is located."
        return errors

    def render_start(errors: dict[str, str] | None = None, status: int = 200) -> tuple[str, int]:
        return render_template("owner_start.html", page="owner", step=1, errors=errors or {}, **flow_args()), status

    def find_context(extra: dict[str, Any] | None = None) -> dict[str, Any]:
        mode, args = _mode(), flow_args()
        rows = with_websites(service.saved_businesses(database(mode), 500), mode)
        context: dict[str, Any] = {
            "page": "owner", "step": 2, "searched": request.args.get("searched") == "1", "search_error": None,
            "matches": onboarding.match_businesses(rows, args["name"], args["location"]),
            "area": onboarding.area_for_location(args["location"]),
            "categories": list(overpass.CATEGORIES.values()), "areas": list(overpass.AREAS.values()), **args,
        }
        context.update(extra or {})
        return context

    def owner_business(business_id: str) -> service.BusinessRow:
        mode = _mode()
        business = service.business_by_id(database(mode), business_id)
        if business is None:
            abort(404)
        with_websites([business], mode)
        return business

    waitlist = Waitlist(state.paths["live"].with_name("waitlist.db"))

    def _funnel(name: str, subject: str) -> None:
        """2026-11-10: one funnel row (once per visitor, no content); a lost row never breaks the page."""
        try:
            state.billing.store.record(name, subject)
        except Exception as error:  # noqa: BLE001
            log.warning("Funnel step not recorded (%s)", type(error).__name__)

    @app.get("/")
    def home() -> str:
        """The public landing page. It holds no live data, so it is the same in both data modes."""
        _ensure_csrf()  # the waitlist form posts back here
        if state.billing is not None:   # 2026-11-08: the paid launch opens on the free business brief
            _funnel("home_viewed", "v:" + hashlib.sha256((request.remote_addr or "").encode()).hexdigest()[:12])
            return render_template("opening.html", page="home", sales_open=state.billing.sales_open)
        status = request.args.get("waitlist", "")
        return render_template("landing.html", page="home", preview=apple_story.stage(2),
                               waitlist=status if status in ("joined", "invalid", "later") else "")

    @app.post("/waitlist", endpoint="waitlist_join")
    def waitlist_join() -> Any:
        """Join the waitlist: an email address only. A filled hidden field (a bot) is thanked and ignored."""
        _require_same_origin()
        _check_csrf_or_403()
        if request.form.get("website"):
            return redirect(url_for("home", waitlist="joined", _anchor="waitlist"))
        email = clean_email(request.form.get("email", "")[:400])
        if email is None:
            return redirect(url_for("home", waitlist="invalid", _anchor="waitlist"))
        if not waitlist.allow(request.remote_addr or "unknown"):
            return redirect(url_for("home", waitlist="later", _anchor="waitlist"))
        waitlist.add(email)
        send_to_supabase_waitlist(email, "landing")
        return redirect(url_for("home", waitlist="joined", _anchor="waitlist"))

    def send_to_supabase_waitlist(email: str, source: str, user_id: str | None = None) -> None:
        """2026-10-20 (owner): the waitlist lives in Supabase. The local copy (waitlist.db) is always written first, so a
        Supabase failure loses nobody; ``python -m gambit.waitlist_sync`` sends the local copy later."""
        if not state.auth_on:
            return
        try:
            _auth_client().join_waitlist(email, source, user_id)
        except auth_client.AuthError as error:
            log.warning("The Supabase waitlist could not be reached (%s); the address is kept in waitlist.db", error.code)

    @app.get("/workspace", endpoint="workspace")  # named function: ``workspace`` is the finance module here
    def workspace_home() -> Any:
        """The dashboard: upload first, then this account's recent analyses. Read-only; never fetches or calls a model."""
        return dashboard_page(None, 200)

    @app.get("/start", endpoint="welcome")
    def welcome_flow() -> str:
        """The two-question welcome flow. The answers are in the address; unknown ones are ignored."""
        step, role, goal = welcome.step(request.args.get("role"), request.args.get("goal"))
        context: dict[str, Any] = {"page": "start", "step": step, "role": role, "goal": goal, "roles": welcome.ROLES}
        if step == "goal":
            context.update(goals=welcome.GOALS[role.key], role_page=welcome.ROLE_PAGES[role.key])
        elif step == "result":
            result = welcome.result(role.key, goal.key)
            action_url, action_label = url_for(result.endpoint), result.action
            if result.endpoint == "workspace" and state.auth_on and _current_session() is None:
                # Research needs an account when accounts are on: offer sign-in, then the workspace.
                action_url, action_label = url_for("login") + "?next=" + url_for("workspace"), "Sign in to research"
            context.update(result=result, action_url=action_url, action_label=action_label)
        return render_template("start.html", **context)

    @app.get("/for/owners")
    def for_owners() -> str:
        return render_template("for_owners.html", page="owners", goal=welcome.goal("owner", request.args.get("goal")))

    @app.get("/for/analysts")
    def for_analysts() -> str:
        return render_template("for_analysts.html", page="analysts", goal=welcome.goal("analyst", request.args.get("goal")))

    @app.get("/analyst")
    def analyst() -> Any:
        """The old analyst entry page; its tools now live on the workspace overview."""
        return redirect(url_for("for_analysts"))

    @app.get("/owner")
    def owner_start() -> Any:
        return render_start()

    @app.get("/owner/find")
    def owner_find() -> Any:
        errors = required_errors()
        if errors:
            return render_start(errors, 400)
        return render_template("owner_find.html", **find_context())

    @app.post("/owner/find")
    def owner_find_on_map() -> Any:
        """The explicit "Find my business" action: one search of the public OpenStreetMap data."""
        _require_same_origin()
        if state.search_paused:  # launch gate D4: no paid call or shared write while search is paused
            return _no_store(make_response(render_template("search_paused.html", page="discover")))
        errors = required_errors()
        if errors:
            return render_start(errors, 400)
        args, mode = flow_args(), _mode()
        category, area = request.form.get("category", ""), onboarding.area_for_location(args["location"])
        if category not in overpass.CATEGORIES:
            return render_template("owner_find.html", **find_context({"search_error": "Choose the kind of business to look for."})), 400
        if area is None:
            covered = " and ".join(a.label for a in overpass.AREAS.values())
            message = f"The public map search covers {covered} only, and \"{args['location']}\" is outside it. Nothing was searched."
            return render_template("owner_find.html", **find_context({"search_error": message}))
        outcome = search(mode, category, area.key)
        if "error" in outcome:
            return render_template("owner_find.html", **find_context({"search_error": outcome["error"]["message"]}))
        return redirect(url_for("owner_find", name=args["name"], location=args["location"], searched=1, mode="demo" if mode == "demo" else None))

    @app.get("/owner/confirm/<business_id>")
    def owner_confirm(business_id: str) -> str:
        business = owner_business(business_id)
        return render_template(
            "owner_confirm.html", page="owner", step=3, business=business,
            website_status=onboarding.website_status(business), **flow_args(),
        )

    @app.get("/owner/not-found")
    def owner_not_found() -> str:
        args = flow_args()
        return render_template(
            "owner_not_found.html", page="owner", step=3, area=onboarding.area_for_location(args["location"]),
            categories=list(overpass.CATEGORIES.values()), areas=list(overpass.AREAS.values()), search_error=None, **args,
        )

    def render_goals(business: service.BusinessRow, chosen: list[str], error: str | None = None, status: int = 200) -> tuple[str, int]:
        return render_template(
            "owner_goals.html", page="owner", step=4, business=business, goals=onboarding.GOALS,
            chosen=chosen, error=error, unsure=onboarding.UNSURE, **flow_args(),
        ), status

    @app.get("/owner/goals/<business_id>")
    def owner_goals(business_id: str) -> Any:
        return render_goals(owner_business(business_id), onboarding.selected_goals(request.args.getlist("focus")))

    @app.get("/owner/preview/<business_id>")
    def owner_preview(business_id: str) -> Any:
        business = owner_business(business_id)
        chosen = onboarding.selected_goals(request.args.getlist("focus"))
        if not chosen:
            return render_goals(business, [], "Choose at least one area, or \"I'm not sure yet\".", 400)
        mode, report = _mode(), None
        # A public page: with accounts on it shows only the signed-in viewer's own research.
        g.user = current_user() if state.auth_on else None
        if mode == "live" and (g.user is not None or not state.auth_on):
            try:
                report = research_store.load_report(business_id, research_dir_for(viewer()))
            except research_store.ReportError:
                report = None
            report = reclassify_saved_report(report) if report else None
        wanted = [key for key in chosen if key != onboarding.UNSURE]
        hypotheses = report["hypotheses"] if report else []
        labels = research_service.validation.CATEGORIES
        return render_template(
            "owner_preview.html", page="owner", step=5, business=business, report=report, chosen=chosen,
            website_status=onboarding.website_status(business), labels=labels, unsure=onboarding.UNSURE,
            matched=[h for h in hypotheses if h["category"] in wanted],
            others=[h for h in hypotheses if h["category"] not in wanted],
            gaps=[(key, labels[key], onboarding.DATA_NEEDED[key]) for key in wanted if not any(h["category"] == key for h in hypotheses)],
            observed=[s for s in (report["observed_signals"] if report else []) if s["origin"] == "page_quote"][:3],
            can_research=research_service.is_eligible(business, mode), **flow_args(),
        )

    # ---- the public Apple example: verified historical figures, no sign-in, no network, no model ----

    @app.get("/demo/apple", endpoint="apple_demo")
    def apple_demo() -> str:
        number = apple_story.parse_step(request.args.get("step"))
        current = apple_story.stage(number)
        guess = apple_story.parse_guess(current, request.args.get("guess"))
        tone, note = apple_story.feedback(current, guess) if guess else ("", "")
        chosen = next((o for o in current.options if o.key == guess), None)
        return render_template("apple_demo.html", page="apple", stages=apple_story.stages(), stage=current,
                               guess=guess, chosen=chosen, tone=tone, note=note, last=apple_story.LAST)

    @app.get("/demo/apple/summary")
    def apple_summary() -> str:
        return render_template("apple_summary.html", page="apple", summary=apple_story.summary())

    @app.get("/demo/apple/dashboard")
    def apple_dashboard() -> str:
        return render_template("apple_dashboard.html", page="apple", board=apple_story.dashboard())

    @app.get("/healthz")
    def healthz() -> Any:
        """Public, for the server's container check and uptime monitor (2026-10-18): "ok" when the main database answers a
        read, otherwise 503 with no detail, so a visitor never learns a path or an error."""
        try:
            database("live").execute("SELECT 1").fetchone()
            body, status = "ok\n", 200
        except (sqlite3.Error, OSError, RuntimeError):
            body, status = "unavailable\n", 503
        response = make_response(body, status)
        response.mimetype = "text/plain"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/about")
    def about() -> str:
        """Public: what happens to uploaded files, in plain words (2026-11-10)."""
        environ = state.environ if state.environ is not None else os.environ
        contact = str(environ.get("GAMBIT_PRIVACY_CONTACT") or "").strip()
        return render_template("about.html", page="about",
                               contact=contact if re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[a-z]{2,}", contact) else "")

    @app.get("/files")
    def accepted_files() -> str:
        """Public: which documents and file types Solwise reads, which it refuses, and why (2026-10-13)."""
        return render_template("accepted_files.html", page="files")

    @app.get("/terms")
    def terms() -> str:
        """Public: the beta terms of use, in plain words (2026-10-18)."""
        environ = state.environ if state.environ is not None else os.environ
        contact = str(environ.get("GAMBIT_PRIVACY_CONTACT") or "").strip()
        return render_template("terms.html", page="terms",
                               contact=contact if re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[a-z]{2,}", contact) else "")

    @app.get("/privacy")
    def privacy() -> str:
        """Public: what is kept, for how long, what the AI provider sees, the cookie, how to delete (2026-10-12)."""
        environ = state.environ if state.environ is not None else os.environ
        contact = str(environ.get("GAMBIT_PRIVACY_CONTACT") or "").strip()
        return render_template("privacy.html", page="privacy",
                               contact=contact if re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[a-z]{2,}", contact) else "")

    # ---------------------------------------------------------------- public companies

    def company_listings(mode: str) -> list[workspace.Listing]:
        """Live mode offers the pilot public companies; demo mode only fictional ones."""
        if mode == "demo":
            return [workspace.Listing(key, ticker, name, None, True)
                    for key, (ticker, name, _builder) in finance_demo.DEMO_COMPANIES.items()]
        return [workspace.Listing(c.cik, c.ticker, c.name, c.cik, False) for c in finance_companies.COMPANIES.values()]

    def company_data(listing: workspace.Listing) -> dict[str, Any] | None:
        """The facts document behind a company, with when and where it came from, or None.

        Only demo companies have data: no live financial data source is connected (the SEC EDGAR
        integration was discontinued), so a live company always shows the unavailable state."""
        if listing.demo:
            return {"payload": finance_demo.demo_payload(listing.key), "retrieved_at": None, "source_url": None}
        return None

    def find_listing(company_id: str) -> workspace.Listing:
        listing = next((item for item in company_listings(_mode()) if item.key == company_id), None)
        if listing is None:
            abort(404)
        return listing

    @app.get("/companies")
    def companies() -> str:
        mode, query = _mode(), onboarding.clean_text(request.args.get("q", ""), TYPE_INPUT_LIMIT)
        listings = company_listings(mode)
        results = workspace.find_companies(query, listings)
        chosen = request.args.get("select", "")
        selected = next((item for item in results if item.key == chosen), results[0] if results else None)
        preview = None
        if selected is not None:
            data = company_data(selected)
            preview = workspace.build_workspace(
                selected, data["payload"] if data else None, retrieved_at=data and data["retrieved_at"],
            )
        return render_template(
            "companies.html", page="companies", query=query, results=results, selected=selected,
            preview=preview, total=len(listings),
        )

    @app.get("/companies/<company_id>")
    def company(company_id: str) -> str:
        listing = find_listing(company_id)
        data = company_data(listing)
        view = workspace.build_workspace(
            listing, data["payload"] if data else None,
            retrieved_at=data and data["retrieved_at"], source_url=data and data["source_url"],
        )
        return render_template(
            "company.html", page="companies", view=view, classes=workspace.CLASSIFICATIONS,
        )

    # ---------------------------------------------------------------- authentication

    def _auth_client() -> Any:
        return state.auth_client_factory(state.auth_config)

    def _ensure_csrf() -> str:
        """Return the session's CSRF token, creating one if needed."""
        token = session.get("csrf")
        if not token:
            token = auth_security.new_csrf_token()
            session["csrf"] = token
            # 2026-10-15 (tester's "Request blocked" at signup): a browser-session cookie is thrown away when iPhone Safari is
            # closed in the background while the signup tab stays open, so the form came back with a token nothing matched.
            # The cookie holds only this token (and an opaque id once signed in); keeping it for the session lifetime lets
            # an open form still work. HttpOnly, SameSite=Lax and Secure are unchanged.
            session.permanent = True
        return token

    def _current_session() -> Any:
        """The live server-side Session for this request's cookie, or None. A sessions file that cannot be read signs
        the request out (fail closed); only the error's type is logged."""
        try:
            return state.sessions.get(session.get("sid"))
        except sqlite3.Error as error:
            log.error("The sessions store could not be read (%s); the request is treated as signed out",
                      type(error).__name__)
            return None

    def current_user() -> auth_client.AuthUser | None:
        """The signed-in identity for this request, or None.

        Launch gate D2 (owner, 2026-10-12): Supabase checks the password once, at sign-in. After that Solwise's own
        server-side session is the authority until sign-out, a password reset, 12 idle hours or 7 days. No page asks
        Supabase again, so its tokens are not kept and an outage does not sign anyone out. Trade-off: an account
        deleted or banned at Supabase keeps its live Solwise session until one of those limits.
        """
        stored = _current_session()
        if stored is None or not state.auth_on:
            return None
        return auth_client.AuthUser(id=stored.user_id, email=stored.email, email_confirmed=stored.email_confirmed)

    @app.context_processor
    def auth_helpers() -> dict[str, Any]:
        user = None
        if state.auth_on and session.get("sid"):
            stored = _current_session()
            if stored is not None:
                # A lightweight, non-verifying hint for the nav only (templates show email).
                user = {"email": stored.email, "email_confirmed": stored.email_confirmed}
        # 2026-10-20: the Add reports panel warns that a new upload replaces a file still waiting for an answer (held_uploads)
        waiting = len(state.held_uploads.pending(stored.user_id)) if user is not None else 0
        # Signed-in visitors see the info pages (files, about, privacy) inside the app, with the sidebar and a way home.
        billing_nav = None
        if user is not None and state.billing is not None:  # the plan chip and the "no access" / "test access" notes
            try:
                billing_nav = state.billing.entitlement_for(stored.user_id)
            except Exception as error:  # noqa: BLE001 - a page still draws; the gate itself fails closed
                log.error("Billing state could not be read for the page (%s)", type(error).__name__)
        return {"auth_on": state.auth_on, "access_gate": state.access_store is not None, "nav_user": user,
                "billing_nav": billing_nav, "paywall_on": state.billing is not None,
                "sales_open": state.billing is not None and state.billing.sales_open, "csrf_token": _ensure_csrf() if user is not None else session.get("csrf", ""),
                "layout_template": "base.html" if user is not None else "_public_base.html", "add_waiting": waiting,
                "last_business_name": (lambda: last_business_name(stored.user_id)) if user is not None else (lambda: "")}

    def last_business_name(owner_id: str) -> str:
        """2026-10-20: the name on the owner's newest named profit and loss, filled in (and changeable) on the Add reports panel,
        so a newer report keeps the business name. Read only when a page draws the panel."""
        try:   # the owner's own reports only: one linked to a researched business carries that business's name, not theirs
            service = books_service()
            own = {w.workspace_id for w in service.list_workspaces(owner_id) if w.business_ref is None}
            named = [r for r in service.list_reports(owner_id) if r.workspace_id in own
                     and r.business_label and r.business_label.strip().casefold() not in ("unnamed business", "untitled analysis")]
        except Exception as exc:
            log.warning("The last business name could not be read (%s)", type(exc).__name__)
            return ""
        return named[-1].business_label if named else ""   # the store lists oldest first

    def _no_store(response: Any) -> Any:
        response.headers["Cache-Control"] = "no-store"
        return response

    def _auth_disabled_page() -> tuple[str, int]:
        return show_error(
            "Sign-in is not set up",
            "Accounts are not configured in this build of Solwise. The rest of the app works without signing in.",
            404,
        )

    def _email_link(endpoint: str) -> str | None:
        """Where a Supabase email (confirm, resend, reset) sends the owner back to. 2026-10-15 (tester: "Access to 127.0.0.1
        was denied"): the canonical GAMBIT_PUBLIC_URL when set, else this request's own address. In production a link to
        this computer is never emailed: None leaves Supabase to use its Site URL instead."""
        link = (state.public_url + url_for(endpoint)) if state.public_url else url_for(endpoint, _external=True)
        if state.production and (urllib.parse.urlsplit(link).hostname or "") in _LOOPBACK_HOSTS:
            log.error("An email link would point to this computer (%s); none was sent. Set %s.", endpoint, PUBLIC_URL_VAR)
            return None
        return link

    def _check_csrf_or_403() -> None:
        if not auth_security.csrf_ok(session.get("csrf"), request.form.get("csrf")):
            abort(403)

    def _expired_form_message() -> str | None:
        """For the sign-up and sign-in forms, AFTER the same-origin check: None when the form's token matches. Otherwise
        nothing is done with the form and the owner gets the form back (with a fresh token) and a message that says
        what happened, instead of a dead-end "Request blocked" page. A cross-site post never gets here."""
        if auth_security.csrf_ok(session.get("csrf"), request.form.get("csrf")):
            return None
        had_cookie = app.config["SESSION_COOKIE_NAME"] in request.cookies
        session.pop("csrf", None)
        _ensure_csrf()
        if had_cookie:
            return ("This page had been open for a while, so for your security nothing was sent. Check your details and "
                    "press the button again.")
        return ("Your browser did not keep Solwise's security cookie, so nothing was sent. Allow cookies for this site "
                "(on an iPhone: Settings, Safari, turn off Block All Cookies), or open the page in Safari or Chrome rather "
                "than an app's built-in browser, then press the button again.")

    @app.get("/signup")
    def signup() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _ensure_csrf()
        wanted = auth_security.safe_redirect(request.args.get("next"), default="")
        if wanted:  # 2026-11-08: a plan or setup chosen before the account existed comes back after the first sign-in
            session["after_signup"] = wanted
        lookup = app.extensions.get("brief_lookup")
        saved = lookup() if lookup else None   # 2026-11-08: "Keep your brief" when one was just made
        return _no_store(make_response(render_template("signup.html", page="account", error=None, email="",
                                                       saved_brief=(saved or {}).get("brief"))))

    @app.post("/signup")
    def signup_submit() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _require_same_origin()
        email = (request.form.get("email") or "").strip()[:auth_security.MAX_EMAIL_LEN]
        password = request.form.get("password") or ""
        def again(message: str, status: int = 400) -> Any:
            return _no_store(make_response(render_template("signup.html", page="account", error=message, email=email), status))
        if (expired := _expired_form_message()) is not None:
            return again(expired, 403)
        if not auth_security.looks_like_email(email):
            return again("Enter a valid email address.")
        if not auth_security.password_acceptable(password):
            return again(f"Choose a password of at least {auth_security.MIN_PASSWORD_LEN} characters.")
        try:
            result = _auth_client().sign_up(email, password, redirect_to=_email_link("auth_confirmed"))
        except auth_client.AuthError as error:
            # Generic: do not reveal whether the email is already registered when avoidable.
            return again(error.message if error.code in ("invalid_input", "rate_limited") else
                         "We could not create the account. If you already have one, try signing in.",
                         503 if error.retryable else 400)
        if state.billing is not None and result.user is not None:  # 2026-11-08 funnel: an opaque account id only
            state.billing.store.record("signup_completed", result.user.id)
        if not result.needs_confirmation:  # Supabase's "Confirm email" is off: the account is ready now
            session["login_notice"] = "Your account is ready. Sign in."
            return redirect(url_for("login"))
        # With email confirmation on, no session is issued; send the user to the check-email page.
        return redirect(url_for("check_email", email=email))

    @app.get("/check-email")
    def check_email() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _ensure_csrf()
        return _no_store(make_response(render_template("check_email.html", page="account",
                                                       email=(request.args.get("email") or "").strip()[:254],
                                                       resent=request.args.get("sent") == "1")))

    # ---------------------------------------------------------------- M5.3: resend, confirmed links, password reset
    # Every answer is the same whether or not the email has an account. Supabase's tokens arrive in the link's #fragment,
    # which browsers never send to a server; only the reset form posts its token, once, to set the new password.

    @app.post("/check-email/resend", endpoint="check_email_resend")
    def check_email_resend() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _require_same_origin()
        _check_csrf_or_403()
        email = (request.form.get("email") or "").strip()[:auth_security.MAX_EMAIL_LEN]
        key = "resend:" + email.lower()
        if auth_security.looks_like_email(email) and not state.login_throttle.blocked(key):
            state.login_throttle.record(key)
            try:
                _auth_client().resend_confirmation(email, redirect_to=_email_link("auth_confirmed"))
            except auth_client.AuthError:
                pass  # unknown, already confirmed or rate-limited: the answer is the same
        return redirect(url_for("check_email", email=email, sent="1"))

    @app.get("/auth/confirmed", endpoint="auth_confirmed")
    def auth_confirmed() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _ensure_csrf()
        return _no_store(make_response(render_template("auth_confirmed.html", page="account")))

    @app.get("/forgot-password", endpoint="forgot_password")
    def forgot_password() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _ensure_csrf()
        return _no_store(make_response(render_template("forgot_password.html", page="account", sent=False, email="")))

    @app.post("/forgot-password", endpoint="forgot_password_submit")
    def forgot_password_submit() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _require_same_origin()
        _check_csrf_or_403()
        email = (request.form.get("email") or "").strip()[:auth_security.MAX_EMAIL_LEN]
        key = "recover:" + email.lower()
        if auth_security.looks_like_email(email) and not state.login_throttle.blocked(key):
            state.login_throttle.record(key)
            try:
                _auth_client().recover(email, redirect_to=_email_link("reset_password"))
            except auth_client.AuthError:
                pass  # the same answer either way
        return _no_store(make_response(render_template("forgot_password.html", page="account", sent=True, email="")))

    @app.get("/reset-password", endpoint="reset_password")
    def reset_password() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _ensure_csrf()
        return _no_store(make_response(render_template("reset_password.html", page="account", error=None)))

    @app.post("/reset-password", endpoint="reset_password_submit")
    def reset_password_submit() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _require_same_origin()
        _check_csrf_or_403()
        token = (request.form.get("access_token") or "").strip()
        password = request.form.get("password") or ""

        def again(message: str) -> Any:
            return _no_store(make_response(render_template("reset_password.html", page="account", error=message), 400))
        if not token or len(token) > 4096:
            return again("That reset link is not valid. Ask for a new one.")
        if not auth_security.password_acceptable(password):
            return again(f"Choose a password of at least {auth_security.MIN_PASSWORD_LEN} characters.")
        try:
            _auth_client().update_password(token, password)
        except auth_client.AuthError as error:
            if error.retryable:
                return again("The sign-in service is not responding. Try again shortly.")
            return again("That reset link has expired or was already used. Ask for a new one.")
        # The new password ends every Solwise session of that account (R1.4). Supabase names the account once; if it
        # cannot, the reset still stands and the other sessions end at their limits.
        try:
            state.sessions.destroy_user(_auth_client().get_user(token).id)
        except auth_client.AuthError:
            pass
        except sqlite3.Error as error:
            log.error("The sessions store could not end the account's sessions after a reset (%s)", type(error).__name__)
        session["login_notice"] = "Your password was changed. Sign in with the new one."
        return redirect(url_for("login"))

    @app.get("/login")
    def login() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _ensure_csrf()
        nxt = auth_security.safe_redirect(request.args.get("next") or session.get("after_signup"), default="/workspace")
        return _no_store(make_response(render_template("login.html", page="account", error=None, email="", next=nxt,
                                                       notice=session.pop("login_notice", None))))

    @app.post("/login")
    def login_submit() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _require_same_origin()
        email = (request.form.get("email") or "").strip()[:auth_security.MAX_EMAIL_LEN]
        password = request.form.get("password") or ""
        nxt = auth_security.safe_redirect(request.form.get("next"), default="/workspace")
        def again(message: str, status: int = 400) -> Any:
            return _no_store(make_response(render_template("login.html", page="account", error=message, email=email, next=nxt), status))
        if (expired := _expired_form_message()) is not None:
            return again(expired, 403)
        throttle_key = email.lower()
        if state.login_throttle.blocked(throttle_key):
            return again("Too many attempts. Please wait a minute and try again.", 429)
        if not auth_security.looks_like_email(email) or not password:
            state.login_throttle.record(throttle_key)
            return again("That email or password is not correct.")
        try:
            user, _tokens = _auth_client().sign_in(email, password)  # the tokens are dropped, never stored (D2)
        except auth_client.AuthError as error:
            state.login_throttle.record(throttle_key)
            if error.code == "email_not_confirmed":
                return redirect(url_for("check_email", email=email))
            return again(error.message, 503 if error.retryable else 400)
        state.login_throttle.reset(throttle_key)
        if state.access_store is not None:
            let_in(user)  # an account made before the gate is let in now, while Supabase's account date is at hand
        # New server-side session; rotate the id to defeat session fixation.
        try:
            sid = state.sessions.create(user)
            sid = state.sessions.rotate(sid) or sid
        except sqlite3.Error as error:
            log.error("The sessions store could not save a sign-in (%s)", type(error).__name__)
            return again("Sign-in is not available right now. Try again shortly.", 503)
        setup = session.get("setup")  # 2026-11-08: the setup answers given before sign-in (low-sensitivity, never access)
        session.clear()
        session["sid"] = sid
        session["csrf"] = auth_security.new_csrf_token()
        if setup:
            session["setup"] = setup
        session.permanent = True  # the cookie lasts as long as the session may (PERMANENT_SESSION_LIFETIME)
        return _no_store(make_response(redirect(nxt)))

    # ---------------------------------------------------------------- 2026-10-20: the beta access code

    def _access_user(next_path: str) -> tuple[Any, Any]:
        """(user, None) for a signed-in account while the gate is on; otherwise (None, response). With the paywall on the
        shared beta code is retired: these pages lead to plan choice (where a personal test code can be entered)."""
        if state.billing is not None:
            return None, redirect(url_for("plans"))
        if state.access_store is None:
            return None, _auth_disabled_page()
        user = current_user()
        if user is None:
            return None, redirect(url_for("login", next=next_path))
        return user, None

    def _render_access(user: Any, nxt: str, error: str | None = None, status: int = 200) -> Any:
        return _no_store(make_response(render_template("access.html", page="account", access_locked=True, user=user, next=nxt,
                                                       error=error), status))

    @app.get("/access", endpoint="access_page")
    def access_page() -> Any:
        """Asks a new account for the access code, or offers the waitlist."""
        user, response = _access_user("/access")
        if response is not None:
            return response
        nxt = auth_security.safe_redirect(request.args.get("next"), default="/workspace")
        if let_in(user):
            return _no_store(make_response(redirect(nxt)))
        _ensure_csrf()
        return _render_access(user, nxt)

    @app.post("/access", endpoint="access_submit")
    def access_submit() -> Any:
        user, response = _access_user("/access")
        if response is not None:
            return response
        _require_same_origin()
        _check_csrf_or_403()
        nxt = auth_security.safe_redirect(request.form.get("next"), default="/workspace")
        key = "access:" + user.id
        if state.access_throttle.blocked(key):
            return _render_access(user, nxt, "Too many tries. Wait an hour, or join the waitlist below.", 429)
        if not access.code_matches(request.form.get("code"), state.access_code):
            state.access_throttle.record(key)
            return _render_access(user, nxt, "That code does not match. Check your invite email and try again.", 400)
        state.access_throttle.reset(key)
        state.access_store.unlock(user.id, "code")
        return _no_store(make_response(redirect(nxt)))

    @app.post("/access/waitlist", endpoint="access_waitlist_join")
    def access_waitlist_join() -> Any:
        """'I don't have a code': this account's email joins the waitlist (Supabase, plus the local copy)."""
        user, response = _access_user("/access")
        if response is not None:
            return response
        _require_same_origin()
        _check_csrf_or_403()
        email = clean_email(user.email)
        if email is not None:
            waitlist.add(email)
            send_to_supabase_waitlist(email, "signup", user.id)
        return _no_store(make_response(redirect(url_for("access_waitlist"))))

    @app.get("/access/waitlist", endpoint="access_waitlist")
    def access_waitlist() -> Any:
        user, response = _access_user("/access/waitlist")
        if response is not None:
            return response
        if let_in(user):
            return _no_store(make_response(redirect(url_for("workspace"))))
        _ensure_csrf()
        return _no_store(make_response(render_template("access_waitlist.html", page="account", access_locked=True, user=user)))

    @app.post("/logout")
    def logout() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _require_same_origin()
        _check_csrf_or_403()
        # Solwise holds no Supabase token (D2), so signing out is deleting this session's record: the old cookie then
        # works nowhere, also after a restart.
        try:
            state.sessions.destroy(session.get("sid"))
        except sqlite3.Error as error:
            log.error("The sessions store could not end a session (%s)", type(error).__name__)
        session.clear()
        return _no_store(make_response(redirect(url_for("explore"))))

    @app.get("/account")
    def account() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        user = current_user()
        if user is None:
            return redirect(url_for("login", next="/account"))
        _ensure_csrf()
        return _no_store(make_response(render_template("account.html", page="account", user=user)))

    # ---------------------------------------------------------------- deep research (owners only)

    def _deep_research_user(next_path: str) -> tuple[Any, Any]:
        """(user, None) for a verified signed-in user; otherwise (None, response): 404 when accounts
        are not configured, a login redirect when nobody is signed in. Reports are private, so
        there is no anonymous access."""
        if not state.auth_on:
            return None, _auth_disabled_page()
        user = current_user()
        if user is None:
            return None, redirect(url_for("login", next=next_path))
        return user, None

    def render_deep_research(user: Any, status: int = 200, preselect: str | None = None, **context: Any) -> Any:
        rows = with_websites(service.saved_businesses(database("live"), BUSINESS_LIST_LIMIT), "live")
        reports = deep_store.list_for_owner(user.id, state.deep_research_dir)
        # Preselect only a business that is already offered in the list; anything else is ignored.
        if preselect and "form" not in context and any(r.business_id == preselect and not r.is_demo for r in rows):
            context["form"] = {"question": "", "business_id": preselect}
        _ensure_csrf()
        html = render_template("deep_research.html", page="deep_research", businesses=rows, reports=reports, **context)
        return _no_store(make_response(html, status))

    @app.get("/deep-research")
    def deep_research_home() -> Any:
        """The question form. ``?business_id=`` only preselects a saved business; a GET never runs research."""
        wanted = request.args.get("business_id") or ""
        wanted = wanted if _BUSINESS_REF.fullmatch(wanted) else None
        user, response = _deep_research_user(url_for("deep_research_home", business_id=wanted))
        if response is None and state.search_paused:  # launch gate D4: the form is closed while search is paused
            return _no_store(make_response(render_template("search_paused.html", page="discover")))
        return response if response is not None else render_deep_research(user, preselect=wanted)

    @app.post("/deep-research")
    def deep_research_start() -> Any:
        """The only route that starts Deep Research: signed-in owner, same origin, valid CSRF token."""
        _require_same_origin()
        user, response = _deep_research_user("/deep-research")
        if response is not None:
            return response
        if state.search_paused:  # launch gate D4: no paid call or shared write while search is paused
            return _no_store(make_response(render_template("search_paused.html", page="discover")))
        _check_csrf_or_403()
        question = request.form.get("question", "")[:1000]
        business_id = request.form.get("business_id") or None
        mode = request.form.get("mode") or SOURCE_FIRST
        form = {"question": question, "business_id": business_id}
        if not state.deep_research_lock.acquire(blocking=False):
            return render_deep_research(user, 409, form=form, error="Another research run is in progress. Try again in a moment.")
        try:
            result = run_deep_research(
                ResearchRequest(owner_id=user.id, question=question, business_id=business_id, mode=mode),
                conn=database("live"), store_dir=state.deep_research_dir, websites_dir=state.websites_dir,
                discovery_dir=state.discovery_dir, client_factory=state.client_factory,
                fetcher_factory=state.site_fetcher_factory, environ=state.environ,
                # every provider request is recorded in the AI ledger against THIS signed-in account, never a form value
                meter_factory=lambda report_id: RunMeter(
                    ai_ledger(), user.id, pricing=ai_pricing, limits=ai_limits, model=groq.MODEL_ID,
                    report_id=report_id, search_fee_micro=ai_search_fee),
            )
        except ClarificationNeeded as needed:
            return render_deep_research(user, 409, form=form, error=needed.message, candidates=needed.candidates)
        except DeepResearchError as error:
            status = {"invalid_request": 400, "company_not_found": 404, "forbidden": 403, "mode_disabled": 403}.get(error.code, 503)
            return render_deep_research(user, status, form=form, error=error.message)
        except Exception:  # never show a traceback; the full error stays in the server log
            app.logger.exception("deep research failed (business_id=%s, mode=%s)", (business_id or "")[:64], mode[:20])
            return render_deep_research(user, 503, form=form, error=(
                "An unexpected problem stopped the research before a report was saved. Try again later."))
        finally:
            state.deep_research_lock.release()
        return redirect(url_for("deep_research_report", report_id=result.report["report_id"]))

    @app.get("/deep-research/<report_id>")
    def deep_research_report(report_id: str) -> Any:
        user, response = _deep_research_user(f"/deep-research/{report_id}")
        if response is not None:
            return response
        report = deep_store.load_for_owner(report_id, user.id, state.deep_research_dir)
        if report is None:
            abort(404)  # missing and not-yours look the same: a report's existence is not disclosed
        return _no_store(make_response(render_template("deep_research_report.html", page="deep_research", report=report)))

    def show_error(title: str, message: str, status: int) -> tuple[str, int]:
        return render_template("error.html", page="", title=title, message=message), status

    # The financial stores are created on first use, so an app that never sees an upload creates no files.
    lazy: dict[str, Any] = {}
    lazy_lock = threading.Lock()

    def books_service() -> BooksService:
        with lazy_lock:
            if "books" not in lazy:
                lazy["books"] = BooksService(SQLiteBooksRepository(books_db_path))
            return lazy["books"]

    def sales_store() -> SalesStore:
        with lazy_lock:
            if "sales" not in lazy:
                lazy["sales"] = SalesStore(sales_db_path)
            return lazy["sales"]

    state.sales_store = sales_store

    def ai_ledger() -> AiLedger:
        with lazy_lock:
            if "ledger" not in lazy:
                lazy["ledger"] = MeteredLedger(ai_db_path, billing=state.billing) if state.billing is not None else AiLedger(ai_db_path)
            return lazy["ledger"]

    def calendars() -> Calendars | None:
        """None unless this server has the token key (GAMBIT_INTEGRATIONS_KEY); each provider also needs its OAuth client."""
        if integrations.key is None:
            return None
        with lazy_lock:
            if "calendars" not in lazy:
                lazy["calendars"] = Calendars(integrations, lambda: integrations_store(),
                                              lambda: calendar_opener or calendar_default_opener())
            return lazy["calendars"]

    def integrations_store() -> IntegrationsStore:
        with lazy_lock:
            if "integrations" not in lazy:
                lazy["integrations"] = IntegrationsStore(integrations.key)   # integrations.db (GAMBIT_INTEGRATIONS_DB_PATH)
            return lazy["integrations"]

    def workspace_store() -> WorkspaceStore:
        with lazy_lock:
            if "workspace" not in lazy:
                lazy["workspace"] = WorkspaceStore()  # 2026-10-20: workspace.db (GAMBIT_WORKSPACE_DB_PATH)
                if state.billing is not None:  # 2026-11-08: each plan allows a number of unarchived saved plans
                    lazy["workspace"].plan_cap = state.billing.plan_cap
                    lazy["workspace"].plan_saved = lambda owner: state.billing.store.record("first_plan_saved", owner)
            return lazy["workspace"]

    def chat_store() -> ChatStore:
        with lazy_lock:
            if "chat" not in lazy:
                lazy["chat"] = ChatStore(chat_db_path)  # D4/D6: chat.db, the last 20 messages per report
            return lazy["chat"]

    def balance_store() -> BalanceStore:
        with lazy_lock:
            if "balance" not in lazy:
                lazy["balance"] = BalanceStore(balance_db_path)  # BS-2: balance.db, saved balance sheet reports
            return lazy["balance"]

    def documents_store() -> DocumentStore:
        with lazy_lock:
            if "documents" not in lazy:
                lazy["documents"] = DocumentStore(documents_db_path)  # documents.db: saved pipeline and targets reports
            return lazy["documents"]

    def sources_store() -> SourceStore:
        with lazy_lock:
            if "sources" not in lazy:
                lazy["sources"] = SourceStore(sources_db_path)  # sources.db: the cells behind each saved report
            return lazy["sources"]

    state.sources_store = sources_store

    def financial_business(business_id: str) -> service.BusinessRow | None:
        """A saved, real business for the financial pages, or None. The id comes from the client: only the
        saved-id shape is looked up, always in the live database, and a sample business never qualifies."""
        if not isinstance(business_id, str) or not _BUSINESS_REF.fullmatch(business_id):
            return None
        business = service.business_by_id(database("live"), business_id)
        return None if business is None or business.is_demo else business

    def home_for(owner_id: str, limit: int = 20) -> dict[str, Any]:
        """The Home view-model for one owner (their saved reports of every kind and their files waiting to be checked)."""
        reports = list(reversed(books_service().list_reports(owner_id)))[:limit]   # newest first (the store lists oldest first)
        periods: dict[str, str] = {}
        for summary in reports[:8]:   # the reporting period of each recent profit and loss (not the date it was saved)
            try:
                periods[summary.report_id] = pl_period_text(books_service().get_report(owner_id, summary.report_id))
            except Exception as exc:
                log.warning("Home: a report period could not be read (%s)", type(exc).__name__)
        docs = documents_store().list_reports(owner_id)[:limit]
        for d in docs:   # 2026-10-24: the period an aging or cash flow report covers, as its reader saved it
            try:
                saved = documents_store().get(owner_id, d["doc_id"])
                d["period"] = doc_period(d["kind"], saved["report"] if saved else None)
            except Exception as exc:
                log.warning("Home: a document period could not be read (%s)", type(exc).__name__)
        return build_home(reports=reports, sales=sales_store().list_uploads(owner_id)[:limit],
                          balance=balance_store().list_reports(owner_id)[:limit], docs=docs,
                          held=state.held_uploads.pending(owner_id), link=lambda endpoint, **values: url_for(endpoint, **values),
                          seconds_left=state.held_uploads.remaining_seconds, pl_periods=periods)

    def overview_chart(c: Any) -> Any:
        return grouped_bar_chart(c.categories, c.series, title=f"{c.title}, {c.subtitle}",
                                 value_text=lambda v: _money_text(v, c.currency).removesuffix(".00"),
                                 labels=False)   # 2026-10-24: exact values are on hover and in the table, not over every bar

    def dashboard_page(problem: dict[str, Any] | None, status: int) -> Any:
        """The dashboard (M5.2): the upload card, the latest five analyses and what is on the way. With accounts off the
        upload card says why it is not available. ``problem`` is an upload that was refused (nothing was held)."""
        recent: list[Any] = []
        recent_sales: list[Any] = []
        recent_balance: list[Any] = []
        recent_docs: list[Any] = []
        prefill = ""
        home: dict[str, Any] | None = None
        user = g.get("user")
        if state.auth_on and user is not None:
            _ensure_csrf()
            recent = books_service().list_reports(user.id)[:5]
            recent_sales = sales_store().list_uploads(user.id)[:5]
            recent_balance = balance_store().list_reports(user.id)[:5]
            recent_docs = documents_store().list_reports(user.id)[:6]
            prefill = next((r.business_label for r in recent if r.business_label and r.business_label != "Unnamed business"), "")
            home = home_for(user.id)
            if not home["empty"]:   # 2026-10-18: the Overview (one place for the owner's headline figures; the dashboard is Explore)
                data = load_owner_data(user.id, request.args.get("report", ""), request.args.get("sales", ""),
                                       books=books_service, sales_store=sales_store)
                try:   # 2026-10-20 redesign: summary, metrics, findings with evidence, attention, deeper, just added
                    home["page"] = overview_page.build(
                        user.id, data, home, books=books_service, sources=sources_store,
                        held_get=lambda upload_id: state.held_uploads.get(user.id, upload_id),
                        link=lambda endpoint, **values: url_for(endpoint, **values), session=session, chart=overview_chart)
                    home["ov"], home["chart"] = home["page"]["ov"], home["page"]["chart"]
                except Exception as exc:   # the rest of the page still works (type only, never the content)
                    log.warning("Overview could not be built (%s)", type(exc).__name__)
                home["data"] = data
        html = render_template(
            "workspace.html", page="workspace", home=home, recent=recent, recent_sales=recent_sales, recent_balance=recent_balance, recent_docs=recent_docs, prefill=prefill, problem=problem,
            notice=session.pop("dash_notice", None) if state.auth_on else None,
            max_mb=financials.UPLOAD_LIMIT // (1024 * 1024), money=_money_text,
            # 2026-10-24: Sol answers about the reports the Overview shows, not always the newest
            report_arg=(home or {}).get("page", {}).get("ask", {}).get("report_id", "") if home else "",
            sales_arg=(home or {}).get("page", {}).get("ask", {}).get("sales_id", "") if home else "",
        )
        return make_response(html, status)

    balance_flow_obj = balance_flow.BalanceFlow(held=lambda: state.held_uploads, store=balance_store, ensure_csrf=_ensure_csrf)
    state.sales_flow = sales_flow.SalesFlow(
        held=lambda: state.held_uploads, sales_store=sales_store, ledger=ai_ledger,
        client_factory=lambda: state.client_factory, environ=lambda: state.environ, pricing=ai_pricing,
        limits=ai_limits, find_business=financial_business, ensure_csrf=_ensure_csrf, sources_store=sources_store)
    financials.register_financial_routes(
        app, auth_on=lambda: state.auth_on, disabled_page=_auth_disabled_page, ensure_csrf=_ensure_csrf,
        check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin, books=books_service, ledger=ai_ledger,
        client_factory=lambda: state.client_factory, environ=lambda: state.environ, pricing=ai_pricing, limits=ai_limits,
        show_error=show_error, find_business=financial_business, held=lambda: state.held_uploads,
        upload_limit=lambda: state.upload_limit,
        chat_store=chat_store, chat_limit=lambda: state.chat_limit, sales_store=sales_store,
        sales=state.sales_flow,
        balance=balance_flow_obj,
        docs=docs_flow.DocsFlow(held=lambda: state.held_uploads, store=documents_store, ensure_csrf=_ensure_csrf),
        pdf=pdf_flow.PdfFlow(held=lambda: state.held_uploads, ledger=ai_ledger, client_factory=lambda: state.client_factory,
                             environ=lambda: state.environ, pricing=ai_pricing, limits=ai_limits, ensure_csrf=_ensure_csrf,
                             balance=balance_flow_obj),
        dashboard_page=dashboard_page, home_for=home_for, sources_store=sources_store,
        extra_owner_deletes=lambda: [lambda owner: workspace_store().delete_owner(owner),
                                     lambda owner: DraftStore().delete_owner(owner),
                                     *([state.billing.store.forget_user] if state.billing is not None else [])]
        + ([lambda owner: calendars().delete_owner(owner)] if integrations.key else []),
    )

    sales_flow.register_sales_routes(
        app, auth_on=lambda: state.auth_on, disabled_page=_auth_disabled_page, ensure_csrf=_ensure_csrf,
        check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin, sales_store=sales_store,
        find_business=financial_business, sources_store=sources_store,
    )
    register_help_routes(app, auth_on=lambda: state.auth_on, ensure_csrf=_ensure_csrf)

    def sol_search(type_text: str, place_text: str) -> dict[str, Any]:
        """Sol's business search: the same search as Discover, for one typed kind and one typed place."""
        if state.search_paused:
            return {"error": {"code": "paused", "message": "Business search is switched off right now."}}
        return search_by_type_and_location("live", type_text, place_text)

    def sol_tools_enabled() -> bool:
        source = state.environ if state.environ is not None else os.environ
        return str(source.get("GAMBIT_SOL_TOOLS", "1")).strip() != "0"  # set to 0 to fall back to one call with code-built context

    register_sol_routes(
        app, auth_on=lambda: state.auth_on, check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin,
        ledger=ai_ledger, client_factory=lambda: state.client_factory, environ=lambda: state.environ, pricing=ai_pricing,
        limits=ai_limits, books=books_service, sales_store=sales_store, chat_store=chat_store, sol_limit=lambda: state.sol_limit,
        tools_enabled=sol_tools_enabled, search=sol_search)
    register_areas_routes(app, auth_on=lambda: state.auth_on, disabled_page=_auth_disabled_page, ensure_csrf=_ensure_csrf,
                          books=books_service, sales_store=sales_store, documents=documents_store)
    register_report_routes(app, auth_on=lambda: state.auth_on, disabled_page=_auth_disabled_page, books=books_service,
                           sales_store=sales_store, documents=documents_store)
    register_workspace_routes(
        app, auth_on=lambda: state.auth_on, disabled_page=_auth_disabled_page, ensure_csrf=_ensure_csrf,
        check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin, store=workspace_store, books=books_service,
        sales_store=sales_store, ledger=ai_ledger, client_factory=lambda: state.client_factory, environ=lambda: state.environ,
        pricing=ai_pricing, limits=ai_limits, limiter=lambda: state.workspace_limit, calendars=calendars,
        other_reports=lambda owner: len(balance_store().list_reports(owner)) + len(documents_store().list_reports(owner)))
    register_billing_routes(
        app, billing=state.billing, current_user=current_user, ensure_csrf=_ensure_csrf, check_csrf=_check_csrf_or_403,
        same_origin=_require_same_origin, no_store=_no_store, auth_on=lambda: state.auth_on,
        throttle=auth_security.LoginThrottle(max_attempts=5, window_seconds=3600))
    register_brief_routes(
        app, auth_on=lambda: state.auth_on, current_user=current_user, ensure_csrf=_ensure_csrf, check_csrf=_check_csrf_or_403,
        same_origin=_require_same_origin, no_store=_no_store, billing=state.billing, ledger=ai_ledger,
        client_factory=lambda: state.client_factory, environ=lambda: state.environ, pricing=ai_pricing, limits=ai_limits,
        production=state.production, site_fetcher=lambda: state.site_fetcher_factory)
    register_calendar_connection_routes(
        app, auth_on=lambda: state.auth_on, disabled_page=_auth_disabled_page, ensure_csrf=_ensure_csrf,
        check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin, calendars=calendars,
        workspace_store=workspace_store, public_url=lambda: state.public_url)

    def research_for_diagnosis(business_id: str) -> tuple[dict[str, Any] | None, str | None]:
        """This viewer's saved research for a business, or why it cannot be read. Reads one local file; never the network."""
        try:
            return research_store.load_report(business_id, research_dir_for(viewer())), None
        except research_store.ReportError as error:
            return None, str(error)

    register_diagnosis_routes(
        app, auth_on=lambda: state.auth_on, disabled_page=_auth_disabled_page, ensure_csrf=_ensure_csrf, books=books_service,
        find_business=financial_business, load_research=research_for_diagnosis,
    )

    @app.errorhandler(413)
    def too_large(_error: Exception) -> tuple[str, int]:
        return show_error("That upload is too large", "That file is larger than 5 MB. Remove unused rows or split it into "
                          "separate files, then try again.", 413)

    @app.errorhandler(403)
    def forbidden(_error: Exception) -> tuple[str, int]:
        return show_error("This form could not be accepted",
                          "For your security, Solwise only accepts a form sent from its own pages while they are fresh. Nothing "
                          "was saved or sent. Go back, reload the page and try again. If it keeps happening, make sure cookies "
                          "are allowed for this site.", 403)

    @app.errorhandler(404)
    def not_found(_error: Exception) -> tuple[str, int]:
        return show_error("Page not found", "There is nothing at this address.", 404)

    @app.errorhandler(SchemaVersionError)
    def old_database(error: SchemaVersionError) -> tuple[str, int]:
        return show_error(
            "Your Solwise database is from an older version",
            f"{error} Move or delete the database file, then reload this page.",
            500,
        )

    return app


def waitress_options(environ: Any = None) -> dict[str, Any]:
    """Waitress settings. Behind the local tunnel (GAMBIT_TRUST_PROXY on) it believes X-Forwarded-Proto/Host from 127.0.0.1 only; otherwise
    forwarded headers are ignored, as Flask's own server does. Waitress 3 drops them unless told to trust the proxy."""
    options: dict[str, Any] = {"threads": 8, "max_request_body_size": 64 * 1024 * 1024, "ident": "solwise"}
    env = environ if environ is not None else os.environ
    if str(env.get("GAMBIT_TRUST_PROXY", "")).strip() in ("1", "true", "True", "yes", "on"):
        options.update(trusted_proxy="127.0.0.1", trusted_proxy_count=1,
                       trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto", "x-forwarded-host"})
    return options


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python run.py", description="Start Solwise discovery on this computer."
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port (default {DEFAULT_PORT})")
    parser.add_argument("--db", help="database file (default: GAMBIT_DB_PATH or the local app-data folder)")
    args = parser.parse_args(argv)
    try:
        app = create_app(db_path=args.db, search_paused=SEARCH_PAUSED)
    except (UnsafeDatabasePathError, AuthConfigurationError, AiConfigurationError, DeploymentConfigurationError,
            SessionStoreError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    paths = app.extensions["gambit"].paths
    sign_in = "sign-in on (Supabase)" if app.extensions["gambit"].auth_on else "no login"
    print(f"Solwise is running at http://127.0.0.1:{args.port}  (this computer only, {sign_in})")
    print(f"Database: {paths['live']}")
    print("Press Ctrl+C to stop.")
    app.extensions["gambit"].held_uploads.start_sweeper()  # held files deleted at their deadline, even when idle
    server = None
    if os.environ.get("GAMBIT_SERVER", "").strip().casefold() != "dev":
        try:
            from waitress import serve as server
        except ImportError:
            print("warning: Waitress is not installed, so the development server is used (pip install waitress).", file=sys.stderr)
    if server is None:
        app.run(host="127.0.0.1", port=args.port, debug=False)
    else:
        print("Served by Waitress (production server).")
        server(app, host="127.0.0.1", port=args.port, **waitress_options())
    return 0
