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
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from flask import Flask, abort, g, got_request_exception, make_response, redirect, render_template, request, session, url_for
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
from gambit.insights.metering import tool_fee_micro_from_env

from gambit.db.connection import (
    SchemaVersionError,
    UnsafeDatabasePathError,
    connect,
    init_db,
    resolve_db_path,
)
from gambit.discovery import business_types, geocoding, overpass, service, suggestions
from gambit.web.help_flow import register_help_routes
from gambit.web import owner_text, sol_limits
from gambit.web.sol_routes import register_sol_routes
from gambit.web.home_page import build_home, doc_period
from gambit.web import home_glance
from gambit.insights.patterns import notable_patterns
from gambit.insights.viewmodel import build_dashboard
from gambit.web import apple_story, financials, onboarding
from gambit.sales_store import SalesStore
from gambit.web import balance_flow, docs_flow, pdf_flow, sales_flow
from gambit.web.held_uploads import HeldUploads
from gambit.web.auto_save import auto_on
from gambit.web.public_routes import _contact as public_contact
from gambit.web.public_routes import register_public_routes
from gambit.web import seo
from gambit.web.seo import register_seo
from gambit.web.upload_limits import UploadRateLimit
from gambit.web.chat_limits import ChatRateLimit
from gambit.web.waitlist import Waitlist, clean_email
from gambit.web.areas_page import load_owner_data, register_areas_routes
from gambit.web.charts import grouped_bar_chart
from gambit.web import overview_page
from gambit.insights.patterns import money_text as _money_text
from gambit.insights.owner_overview import pl_period_text
from gambit.web.sales_report import register_report_routes
from gambit.research import service as research_service
from gambit.research import store as research_store
from gambit.research import discovery as site_discovery
from gambit.research import websites
from gambit.research.safe_fetch import SiteFetcher
from gambit.research.deep_research import store as deep_store

log = logging.getLogger(__name__)

READ_AHEAD = 20   # 2026-12-21: different businesses' websites one Leads search reads at once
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
from gambit.web.report_routes import register_client_report_routes
from gambit.outreach import runs as outreach_runs
from gambit.outreach import sources as outreach_sources
from gambit.outreach.config import OutreachConfig, OutreachConfigError
from gambit.outreach.store import OutreachStore
from gambit.web.outreach_routes import ENDPOINTS as OUTREACH_ENDPOINTS, delete_preview_owner, register_outreach_routes
from gambit.web.discover_routes import ENDPOINTS as DISCOVER_ENDPOINTS, catalog_opener, register_discover_routes
from gambit.web.agency_routes import ENDPOINTS as AGENCY_ENDPOINTS, register_agency_routes
from gambit.web.hooks_routes import register_hook_routes
from gambit.web.messaging_routes import ENDPOINTS as MESSAGING_PAGE_ENDPOINTS, register_messaging_routes
from gambit.web.error_alerts import ErrorAlerts
from gambit.web.capture_pages import ENDPOINTS as CAPTURE_PAGE_ENDPOINTS, register_capture_pages
from gambit.web.capture_routes import register_capture_routes
from gambit.web.automation_pages import ENDPOINTS as AUTOMATION_PAGE_ENDPOINTS, register_automation_pages
from gambit.web.account_template_pages import ENDPOINTS as ACCOUNT_TEMPLATE_ENDPOINTS, register_account_template_pages
from gambit.web.results_pages import ENDPOINTS as RESULTS_PAGE_ENDPOINTS, register_results_pages
from gambit.web.money_pages import ENDPOINTS as MONEY_PAGE_ENDPOINTS, register_money_pages
from gambit.web.resale_pages import ENDPOINTS as RESALE_PAGE_ENDPOINTS, register_resale_pages
from gambit.web.agency_tier_pages import ENDPOINTS as AGENCY_TIER_ENDPOINTS, register_agency_tier_pages
from gambit.web.client_app import ENDPOINTS as CLIENT_APP_ENDPOINTS, register_client_app
from gambit.web.brand_pages import ENDPOINTS as BRAND_PAGE_ENDPOINTS, register_brand_pages
from gambit.capture.booking import Capture
from gambit.capture.google import FakeGoogle, GoogleCalendars
from gambit.messaging.secrets import Sealer
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore

PRIVATE_ENDPOINTS = frozenset({
    "workspace",
    "financials", "financials_template", "financials_upload", "financial_report", "financial_explain", "financial_delete",
    "source_change", "source_check",
    "financial_chat", "financial_chat_clear",
    "financial_check", "financial_check_download", "financial_check_answers", "financial_check_analyse", "financial_check_cancel",
    "financial_check_kind", "financial_check_columns", "financial_check_ai_suggest", "financial_check_sheet",
    "financial_balance_report", "financial_balance_delete", "financial_check_help", "financial_check_pdf_read", "financial_check_review", "financial_check_review_decide", "financial_batch", "financial_batch_review", "financial_document_report", "financial_document_delete",
    "sales_overview", "sales_download", "sales_report", "sales_products_csv", "account_delete_data", "sales_delete", "sales_delete_names", "areas", "dashboard", "areas_retention", "areas_pricing",
    "sol_panel", "sol_ask", "sol_consent", "sol_clear", "upload_summary_dismiss",
    *WORKSPACE_ENDPOINTS,   # 2026-10-20: the Workspace (chat, plans, calendar), all private and owner-scoped
    *CALENDAR_ENDPOINTS,    # 2026-10-20: connected calendars (Google Calendar, Calendly)
    *BILLING_ENDPOINTS,     # 2026-11-08: billing, checkout return and access codes (signed in, never behind the paywall)
    *BRIEF_ENDPOINTS,       # 2026-11-08: the first paid task after the free brief
    *OUTREACH_ENDPOINTS,    # 2026-11-21: the Outreach tab (drafts reviewed by the owner, sent from their own Gmail)
    *DISCOVER_ENDPOINTS,    # 2026-12-23: Discover (research and science opportunities, matching choices, saved ones)
    *AGENCY_ENDPOINTS,      # 2026-11-22: the Agency area (agency members only; agency-scoped; never behind the paywall)
    *MESSAGING_PAGE_ENDPOINTS,   # 2026-11-22 (project 2): inbox, calls, messaging setup, usage, health (Agency area)
    *CAPTURE_PAGE_ENDPOINTS,     # 2026-11-23 (project 4): booking, appointments, forms, chat setup (Agency area)
    *AUTOMATION_PAGE_ENDPOINTS,  # 2026-11-23 (project 5): pipeline board and automations (Agency area)
    *ACCOUNT_TEMPLATE_ENDPOINTS,  # 2026-11-24: account templates, a client's setup saved and applied (Agency area)
    *RESULTS_PAGE_ENDPOINTS,     # 2026-11-23 (project 6): results report (Agency area)
    *MONEY_PAGE_ENDPOINTS,       # 2026-11-23 (project 7): billing, invoices, money (Agency area)
    *RESALE_PAGE_ENDPOINTS,      # 2026-11-24 (white label part 2): plans and rebilling (Agency area)
    *AGENCY_TIER_ENDPOINTS,      # 2026-11-27: the agency's own plan page and buying a tier (Agency area)
    *CLIENT_APP_ENDPOINTS,       # 2026-11-23 (project 8): the business owner's phone app (/app)
    *BRAND_PAGE_ENDPOINTS,       # 2026-11-24 (white label): the agency's brand and custom domain (Agency area)
})
# 2026-10-20 (owner): with the beta access code on, these need an account that has entered the code (or is older than the gate).
ACCESS_GATED_ENDPOINTS = PRIVATE_ENDPOINTS
# A POST-only route returns to its page after sign-in.
_RETURN_AFTER_LOGIN = {
    "source_change": "/workspace", "source_check": "/workspace", "account_delete_data": "/account",
    "financials_upload": "/workspace", "financial_explain": "/financials", "financial_delete": "/financials",
    "financial_chat": "/financials", "financial_chat_clear": "/financials", "financial_balance_delete": "/workspace", "financial_check_help": "/workspace", "financial_check_pdf_read": "/workspace", "financial_check_review": "/workspace", "financial_check_review_decide": "/workspace", "financial_batch_review": "/workspace", "financial_document_delete": "/workspace",
    "financial_check_answers": "/workspace", "financial_check_analyse": "/workspace", "financial_check_cancel": "/workspace",
    "financial_check_kind": "/workspace", "financial_check_sheet": "/workspace", "financial_check_columns": "/workspace", "financial_check_ai_suggest": "/workspace",
    "sales_delete": "/workspace", "sales_delete_names": "/workspace",
    "sol_ask": "/workspace", "sol_consent": "/workspace", "sol_clear": "/workspace", "upload_summary_dismiss": "/workspace",
    **{endpoint: "/work/chat" for endpoint in WORKSPACE_ENDPOINTS},   # a Workspace POST returns to the Workspace after sign-in
    **{endpoint: "/work/connections" for endpoint in CALENDAR_ENDPOINTS},
    **{endpoint: "/work/outreach" for endpoint in OUTREACH_ENDPOINTS},
    **{endpoint: "/work/discover" for endpoint in DISCOVER_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in AGENCY_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in MESSAGING_PAGE_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in CAPTURE_PAGE_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in AUTOMATION_PAGE_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in ACCOUNT_TEMPLATE_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in RESULTS_PAGE_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in MONEY_PAGE_ENDPOINTS},
    **{endpoint: "/agency" for endpoint in RESALE_PAGE_ENDPOINTS},
    **{endpoint: "/agency/tiers" for endpoint in AGENCY_TIER_ENDPOINTS},
    **{endpoint: "/app" for endpoint in CLIENT_APP_ENDPOINTS},
    **{endpoint: "/agency/brand" for endpoint in BRAND_PAGE_ENDPOINTS},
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
    outreach_runner: Any = None,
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
    try:   # 2026-11-21: the Outreach tab; a half-set OpenAI setting stops startup (fail closed)
        outreach_config = OutreachConfig.from_env(deploy_env)
    except OutreachConfigError as error:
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

    app.jinja_env.filters["plain"] = owner_text.plain   # 2026-11-17: dates in words, no engine tags (visible text only)
    app.jinja_env.filters["day"] = owner_text.day_words
    app.jinja_env.filters["permission_words"] = lambda key: owner_text.AGENT_PERMISSIONS.get(key, key)
    app.jinja_env.filters["action_words"] = owner_text.action_words   # 2026-12-09: activity in plain words
    app.jinja_env.filters["actor_kind"] = owner_text.actor_kind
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

    from gambit.web import ui_trail
    ui_trail.register(app)   # 2026-12-20: breadcrumbs on signed-in pages (_breadcrumbs.html)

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
            # 2026-11-23: likewise Connect Gmail and Connect Google/Calendly calendar redirect to the provider's sign-in page.
            "object-src 'none'", "base-uri 'self'",
            "form-action 'self' https://checkout.stripe.com https://billing.stripe.com https://accounts.google.com "
            "https://auth.calendly.com",
            # 2026-11-23: booking pages, forms and the chat window are made to sit inside clients' own websites
            "frame-ancestors *" if g.get("embeddable") else "frame-ancestors 'none'",
        )))
        if not g.get("embeddable"):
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


    # ---- home, analyst entry and the guided business-owner flow -----------------------------------
    # The flow keeps its state in the page address (name, place, chosen business, chosen goals), so
    # nothing is stored, a refresh repeats only a read, and nothing here starts research by itself.


    waitlist = Waitlist(state.paths["live"].with_name("waitlist.db"))

    def _funnel(name: str, subject: str) -> None:
        """2026-11-10: one funnel row (once per visitor, no content); a lost row never breaks the page."""
        try:
            state.billing.store.record(name, subject)
        except Exception as error:  # noqa: BLE001
            log.warning("Funnel step not recorded (%s)", type(error).__name__)

    def _report_choices() -> dict[str, Any]:
        from gambit.leadreport import form as report_form
        return {"report_offers": report_form.OFFERS, "report_kinds": report_form.KINDS}

    @app.get("/")
    def home() -> str:
        """The public home page: the free business brief first (2026-11-08). 2026-11-12: the older landing page is gone,
        so a build without billing shows the same page with paid plans "opening soon"."""
        _ensure_csrf()   # 2026-11-28: the free client report form posts from here
        if state.billing is None:
            return render_template("opening.html", page="home", sales_open=False, seo=seo, **_report_choices())
        _funnel("home_viewed", "v:" + hashlib.sha256((request.remote_addr or "").encode()).hexdigest()[:12])
        cfg = state.billing.config
        return render_template("opening.html", page="home", sales_open=state.billing.sales_open, seo=seo,
                               tiers_open=cfg is not None and bool(cfg.tier_prices), **_report_choices())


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

    register_public_routes(app, database=database, environ=state.environ)
    register_seo(app, production=lambda: state.production, public_url=lambda: state.public_url)   # 2026-12-08

    # ---------------------------------------------------------------- public companies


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
                "last_business_name": (lambda: last_business_name(stored.user_id)) if user is not None else (lambda: ""),
                # 2026-12-09: the support address (GAMBIT_PRIVACY_CONTACT) on every page's footer and on Help
                "support_contact": public_contact(state.environ)}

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

    def _landing_for(user: Any) -> str:
        """Where sign in lands when no page was asked for (UI revamp 2.11, spec 8.10): the phone app on an agency's
        connected domain; else the agency area's answer (Today, or the one client's Home, or /app for client only
        logins); else Home. A failed lookup never stops a sign in."""
        if g.get("host_agency") is not None:
            return "/app"
        hook = app.extensions.get("agency_landing")
        if hook is not None:
            try:
                found = hook(user)
                if found:
                    return found
            except Exception:   # noqa: BLE001 - sign in must still succeed
                log.exception("Sign in landing lookup failed")
        return "/workspace"

    @app.get("/login")
    def login() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _ensure_csrf()
        asked = request.args.get("next") or session.get("after_signup") or ""
        # 2026-11-25 (UI revamp 2.11): the form carries a next only when one was asked for, so sign in can work out
        # the landing; on a connected domain it stays /app
        nxt = (auth_security.safe_redirect(asked, default="") if asked
               else ("/app" if g.get("host_agency") is not None else ""))
        return _no_store(make_response(render_template("login.html", page="account", error=None, email="", next=nxt,
                                                       notice=session.pop("login_notice", None))))

    @app.post("/login")
    def login_submit() -> Any:
        if not state.auth_on:
            return _auth_disabled_page()
        _require_same_origin()
        email = (request.form.get("email") or "").strip()[:auth_security.MAX_EMAIL_LEN]
        password = request.form.get("password") or ""
        explicit = request.form.get("next") or ""
        nxt = auth_security.safe_redirect(explicit, default="") if explicit else ""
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
        nxt = nxt or _landing_for(user)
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
        return _no_store(make_response(redirect(url_for("home"))))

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

    def crm_service() -> CrmService:
        with lazy_lock:
            if "crm" not in lazy:
                lazy["crm"] = CrmService(CrmStore((state.environ or {}).get("GAMBIT_CRM_DB_PATH") or None))   # 2026-11-22: crm.db
            return lazy["crm"]

    covered: set[Any] = set()

    def same_business(owner: str) -> tuple[str, ...]:
        """Who else sends for this person's agency. The first time a set of people is seen, what each of them recorded is kept for the
        agency as well, so it still holds when one of them leaves (2026-12-23)."""
        service, store = crm_service(), lazy["outreach"]
        if "every agency" not in covered:
            covered.add("every agency")
            for agency, people in service.agencies_and_people():
                store.cover(people, (agency,))
                covered.add((agency, frozenset(people)))
        found = service.same_business(owner)
        agencies, people = tuple(s for s in found if s.startswith("agency:")), (owner, *(s for s in found if not s.startswith("agency:")))
        if agencies and (agencies, frozenset(people)) not in covered:
            covered.add((agencies, frozenset(people)))
            store.cover(people, agencies)
        return found

    def outreach_store() -> OutreachStore:
        with lazy_lock:
            if "outreach" not in lazy:
                lazy["outreach"] = OutreachStore()   # 2026-11-21: outreach.db (GAMBIT_OUTREACH_DB_PATH)
                lazy["outreach"].same_business = same_business   # an opt out covers the whole agency
                outreach_runs.recover(lazy["outreach"])   # a run cut off by a restart is marked interrupted
            return lazy["outreach"]

    def discover_store() -> Any:
        """2026-12-23: what each person saved and chose on Discover (discover.db, beside outreach.db)."""
        from gambit.opportunities import own
        path = outreach_store().path.with_name(own.FILENAME)
        with lazy_lock:
            if "discover" not in lazy:
                lazy["discover"] = own.DiscoverStore(path)
            return lazy["discover"]

    def research_cache() -> Any:
        """2026-12-08: shared research cache, beside outreach.db (``GAMBIT_OUTREACH_CACHE=off`` turns it off)."""
        from gambit.outreach.cache import DB_FILENAME as CACHE_DB, ResearchCache
        path = outreach_store().path.with_name(CACHE_DB)   # outside the lock: outreach_store takes it too
        with lazy_lock:
            if "research_cache" not in lazy:
                env = state.environ if state.environ is not None else os.environ
                try:
                    lazy["research_cache"] = ResearchCache.from_env(env, path)
                except Exception as error:   # no cache only means every brief and search is paid for
                    log.warning("Research cache unavailable (%s)", type(error).__name__)
                    lazy["research_cache"] = None
            return lazy["research_cache"]

    def page_cache() -> Any:
        """2026-12-21: public pages read for Leads this week, beside outreach.db (``GAMBIT_PAGE_CACHE=off``: none)."""
        from gambit.outreach.page_cache import DB_FILENAME as PAGES_DB, PageCache
        path = outreach_store().path.with_name(PAGES_DB)
        with lazy_lock:
            if "page_cache" not in lazy:
                lazy["page_cache"] = PageCache.from_env(state.environ if state.environ is not None else os.environ, path)
            return lazy["page_cache"]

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

    def leads_waiting_now() -> list[dict[str, Any]]:
        """2026-12-22 (product experience): what waits in Leads, for Home of someone with no agency; a member's Today says it
        in Needs you. Leads trouble never breaks Home."""
        waiting, frame = app.extensions.get("leads_waiting"), app.extensions.get("agency_frame")
        if not state.auth_on or g.get("user") is None or waiting is None or (frame is not None and frame() is not None):
            return []
        try:
            return waiting(g.user.id)["work"]
        except Exception as exc:   # noqa: BLE001 - type only, never the content
            log.warning("Home could not read Leads (%s)", type(exc).__name__)
            return []

    def discover_now() -> dict[str, Any] | None:
        """2026-12-23: what is new in the searches this person keeps on Discover and what they saved that closes soon, for Home of
        someone with no agency; a member's Today says it in Needs you. Discover trouble never breaks Home."""
        waiting, frame = app.extensions.get("discover_waiting"), app.extensions.get("agency_frame")
        if not state.auth_on or g.get("user") is None or waiting is None or (frame is not None and frame() is not None):
            return None
        try:
            return waiting(g.user.id)
        except Exception as exc:   # noqa: BLE001 - type only, never the content
            log.warning("Home could not read Discover (%s)", type(exc).__name__)
            return None

    def leads_new_now() -> bool:
        """Whether this person, with no agency, has never searched for buyers (Home then says where that starts)."""
        found, frame = app.config.get("OUTREACH_STORE"), app.extensions.get("agency_frame")
        if not state.auth_on or g.get("user") is None or found is None or (frame is not None and frame() is not None):
            return False
        try:
            return not found().runs(g.user.id)
        except Exception as exc:   # noqa: BLE001 - type only, never the content
            log.warning("Home could not read Leads (%s)", type(exc).__name__)
            return False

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
            max_mb=financials.UPLOAD_LIMIT // (1024 * 1024), money=_money_text, leads_waiting=leads_waiting_now(), discover_waiting=discover_now(), leads_new=leads_new_now(),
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
                                     lambda owner: app.extensions["report_store"]().delete_owner(owner),
                                     lambda owner: outreach_store().delete_owner(owner),
                                     lambda owner: delete_preview_owner(outreach_store(), owner),   # 2026-12-17
                                     lambda owner: discover_store().delete_owner(owner),   # 2026-12-23: saved opportunities, matching choices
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

    def report_sources() -> tuple[Any, Any] | None:
        """The free client report's sources (2026-11-28): the Leads map source and safe fetcher, fixtures in demo mode;
        None when this server has no map search (the report says so instead of finding nothing)."""
        cfg = outreach_config
        if cfg.demo:
            return (lambda inputs: outreach_sources.fixture_candidates(cfg.fixtures_dir, inputs),
                    outreach_sources.fixture_fetcher(cfg.fixtures_dir))
        if state.geocoder is None or not state.geocoder.enabled:
            return None
        from gambit.discovery import overpass
        return (lambda inputs: outreach_sources.osm_candidates(
                    inputs, geocoder=state.geocoder, endpoints=(overpass.MIRROR_ENDPOINT, overpass.ENDPOINT)),
                outreach_sources.live_fetcher())

    register_client_report_routes(
        app, auth_on=lambda: state.auth_on, current_user=current_user, ensure_csrf=_ensure_csrf,
        csrf_ok=lambda: auth_security.csrf_ok(session.get("csrf"), request.form.get("csrf")),
        same_origin=_require_same_origin, no_store=_no_store, production=state.production, environ=lambda: state.environ,
        sources=report_sources, inline=lambda: app.testing or outreach_config.demo,
        sales_open=lambda: state.billing is not None and state.billing.sales_open, funnel=_funnel)

    from gambit.discovery import business_list, website_index

    def outreach_deps(owner: str) -> outreach_runs.RunDeps:
        """What one outreach run uses: fixtures in demo mode; OpenStreetMap, the safe fetcher and (when set up) OpenAI live."""
        cfg = outreach_config
        openai: Any = None
        detailer: Any = None
        if cfg.openai is not None and cfg.openai.provider == "claude":   # 2026-11-23: Outreach on Claude
            from gambit.outreach.claude_client import ClaudeClient
            openai = detailer = ClaudeClient(cfg.openai)
        elif cfg.openai is not None:
            from gambit.outreach.openai_client import OpenAIClient
            openai = OpenAIClient(cfg.openai)
        if cfg.demo:
            businesses = None
            candidates = lambda inputs: outreach_sources.fixture_candidates(cfg.fixtures_dir, inputs)  # noqa: E731
            fetcher = outreach_sources.fixture_fetcher(cfg.fixtures_dir)
            more_candidates = None
        else:
            radius = (outreach_sources.PRO_RADIUS_MILES if cfg.openai is not None and cfg.openai.provider == "claude"
                      else outreach_sources.ZIP_RADIUS_MILES)   # review I6: classic runs keep 5 miles
            businesses = business_list.configured_path(state.environ if state.environ is not None else os.environ)
            candidates = lambda inputs: outreach_sources.listed_candidates(  # noqa: E731
                inputs, geocoder=state.geocoder, businesses=businesses, radius=radius)
            more_candidates = lambda inputs, page, only: outreach_sources.listed_candidates(  # noqa: E731
                inputs, geocoder=state.geocoder, businesses=businesses, radius=radius, page=page, only=only)
            fetcher = outreach_sources.live_fetcher()
        # 2026-11-26 (Outreach Pro): live Claude runs research each lead, measure 25 miles, and (with the owner's key)
        # read Google listings first
        researcher = detailer if (detailer is not None and not cfg.demo) else None
        area_factory = None
        if not cfg.demo and state.geocoder.enabled:
            from gambit.outreach.area import RunArea
            area_factory = lambda inputs: RunArea(inputs, state.geocoder)  # noqa: E731
        places = None
        if not cfg.demo:
            from gambit.outreach.places import PlacesClient
            places = PlacesClient.from_env(state.environ if state.environ is not None else os.environ, outreach_store())
        return outreach_runs.RunDeps(config=cfg, ledger=ai_ledger(), limits=ai_limits, candidates=candidates,
                                     fetcher_factory=fetcher, writer=openai, searcher=openai if not cfg.demo else None,
                                     researcher=researcher, area_factory=area_factory, places=places,
                                     more_candidates=more_candidates, read_ahead=0 if cfg.demo else READ_AHEAD,
                                     pages=None if cfg.demo else page_cache(),
                                     assessor=openai, detailer=detailer, fit_min=outreach_fit_min(),
                                     source_label="demo businesses" if cfg.demo else "Solwise's business list" if business_list.ready(businesses)
                                     else "OpenStreetMap",
                                     cache=None if cfg.demo else research_cache(),
                                     sites_db=website_index.configured_path(
                                         state.environ if state.environ is not None else os.environ),
                                     empty_message=None if cfg.demo or openai is not None or state.geocoder.enabled else
                                     "Live search isn't set up on this server yet. Turn on map search "
                                     "(GAMBIT_ENABLE_GEOCODING) or AI web search, then run again.")

    def outreach_fit_min() -> int:
        raw = str((state.environ if state.environ is not None else os.environ).get("GAMBIT_OUTREACH_FIT_MIN", "") or "").strip()
        return max(1, min(10, int(raw))) if raw.isdigit() else outreach_runs.DEFAULT_FIT_MIN

    def outreach_onboarding(owner: str) -> dict[str, Any]:
        draft = DraftStore().for_owner(owner)
        return dict(draft.answers) if draft is not None and isinstance(draft.answers, dict) else {}

    def outreach_start(owner: str, run_id: int, store: OutreachStore, deps: outreach_runs.RunDeps) -> Any:
        return outreach_runs.start_background(owner, run_id, store=store, deps=deps)

    outreach_secret = lambda: outreach_config.optout_secret or str(app.secret_key)  # noqa: E731
    app.config["OUTREACH_STORE"] = outreach_store
    app.config["OUTREACH_DEPS_FOR"] = outreach_deps
    app.config["OUTREACH_OPTOUT_SECRET"] = outreach_secret
    app.config["OUTREACH_OPTOUT_PREVIOUS"] = lambda: outreach_config.optout_previous
    register_outreach_routes(
        app, auth_on=lambda: state.auth_on, ensure_csrf=_ensure_csrf, check_csrf=_check_csrf_or_403,
        require_same_origin=_require_same_origin, store=outreach_store, config=outreach_config, deps_for=outreach_deps,
        runner=outreach_runner or outreach_start, calendars=calendars, public_url=lambda: state.public_url,
        secret=outreach_secret, onboarding=outreach_onboarding)
    # 2026-12-23: Discover reads a catalogue file built by ``python -m gambit.opportunities.sync``. Without the file the menu does
    # not offer it. The file is looked for on each request, so building one needs no restart.
    from gambit.opportunities.catalog import configured_path as opportunities_path
    opportunities = catalog_opener(lambda: opportunities_path(state.environ if state.environ is not None else os.environ, outreach_store().path))

    def discover_ready() -> bool:
        try:   # every page's menu asks: a damaged leads file must not take them all down
            where = opportunities_path(state.environ if state.environ is not None else os.environ, outreach_store().path)
            return where is not None and where.is_file()
        except (sqlite3.Error, OSError):
            return False

    def saved_resume_text(owner: str) -> str:
        from gambit.outreach.resume_reader import RESUME_DB_FILENAME, ResumeStore
        path = outreach_store().path.with_name(RESUME_DB_FILENAME)
        saved = ResumeStore(path).get(owner) if path.exists() else None
        return str(saved["text"]) if saved else ""

    def add_resume(owner: str, text: str) -> bool:
        from gambit.outreach.resume_reader import RESUME_DB_FILENAME, ResumeStore
        return ResumeStore(outreach_store().path.with_name(RESUME_DB_FILENAME)).add(owner, text)

    def business_side(owner: str) -> dict[str, Any]:
        """What Discover's Business side shows: this person's leads with their next step, requests found, and what they sell. Read only."""
        from gambit.outreach.business_profile import DB_FILENAME as PROFILE_DB, BusinessProfileStore
        from gambit.outreach.proposal_sources import FOUND_DB_FILENAME, FoundStore
        folder, rows = outreach_store().path, app.extensions.get("lead_rows")
        found, sells = folder.with_name(FOUND_DB_FILENAME), folder.with_name(PROFILE_DB)
        services = [x["name"] for x in BusinessProfileStore(sells).services(owner) if x.get("status") == "active"] if sells.exists() else []
        service = ((outreach_store().sender(owner) or {}).get("profile") or {}).get("service")
        leads = rows(owner) if rows is not None else []
        searched = [x for x in dict.fromkeys(str((r["p"].get("inputs") or {}).get("service") or "") for r in leads) if x]
        return {"leads": leads, "requests": FoundStore(found).saved(owner) if found.exists() else [], "services": services or ([service] if service else searched)}

    app.config["DISCOVER_READY"] = discover_ready
    app.jinja_env.globals["discover_ready"] = discover_ready
    app.extensions["discover_store"] = discover_store
    register_discover_routes(app, auth_on=lambda: state.auth_on, ensure_csrf=_ensure_csrf, check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin,
                             catalog=opportunities, store=discover_store, resume_text=saved_resume_text, add_resume=add_resume, business=business_side)

    def brand_link(agency_id: int | None) -> str:
        """Links sent from the worker (no request): the agency's connected domain, else GAMBIT_PUBLIC_URL (2026-11-24)."""
        from gambit.crm import brand as crm_brand
        if agency_id is not None and state.auth_on:
            try:
                host = crm_brand.connected_host(crm_service(), agency_id)
            except Exception:   # noqa: BLE001 - the link falls back to the main address
                logging.getLogger(__name__).exception("Connected domain lookup failed")
                host = None
            if host:
                return f"https://{host}"
        return state.public_url or "http://localhost"

    agency_pages = register_agency_routes(
        app, auth_on=lambda: state.auth_on, ensure_csrf=_ensure_csrf, check_csrf=_check_csrf_or_403,
        require_same_origin=_require_same_origin, service=crm_service, current_user=current_user,
        signup_open=lambda: str(deploy_env.get("GAMBIT_AGENCY_SIGNUP", "") or "").strip().lower() == "open")

    # 2026-11-22 (project 2): messaging is off unless GAMBIT_MESSAGING_MODE is demo or live; live settings missing stop
    # startup. The worker runs in live mode (GAMBIT_MESSAGING_WORKER=off stops it) and in demo only when asked (=on).
    messaging_config = MessagingConfig.from_env(deploy_env)
    runtime = None
    if messaging_config.on and state.auth_on:
        worker_flag = str(deploy_env.get("GAMBIT_MESSAGING_WORKER", "") or "").strip().lower()
        start = worker_flag != "off" if messaging_config.live else worker_flag == "on"
        if messaging_config.live and not start:
            logging.getLogger(__name__).warning(
                "Live messaging with GAMBIT_MESSAGING_WORKER=off: nothing is sent from this process, and /healthz "
                "reports unavailable unless another process runs the worker.")
        runtime = MessagingRuntime(messaging_config, crm_service(), start_worker=start, environ=deploy_env)
    app.config["MESSAGING_RUNTIME"] = runtime
    register_hook_routes(app, deps=lambda: runtime.hook_deps() if runtime is not None else None)
    register_messaging_routes(app, pages=agency_pages, runtime=lambda: runtime, service=crm_service)
    # 2026-11-24 (white label part 1): the agency's brand, its logo, connected custom domains and trusted link bases
    register_brand_pages(app, pages=agency_pages, service=crm_service, auth_on=lambda: state.auth_on)

    # 2026-11-23 (project 4): booking on the one calendar, forms and website chat. Needs accounts (the Agency area).
    # A person's Google Calendar uses the calendar connection's OAuth client; demo messaging uses a fake Google.
    capture = None
    if state.auth_on:
        google_client = integrations.clients.get("google")
        if google_client is not None and integrations.key:
            cap_google: Any = GoogleCalendars(calendar_opener or calendar_default_opener(), google_client.client_id,
                                              google_client.client_secret)
        else:
            cap_google = FakeGoogle() if messaging_config.on and not messaging_config.live else None
        cap_key = integrations.key or messaging_config.key
        capture = Capture(crm_service(), google=cap_google, msg=runtime.msg if runtime is not None else None,
                          sealer=Sealer(cap_key) if cap_key else None,
                          url=lambda path, agency_id=None: brand_link(agency_id) + path)
    app.config["CAPTURE"] = capture
    app.config["PUBLIC_URL_FOR_LINKS"] = state.public_url or ""
    if runtime is not None:   # 2026-11-24: Sol answers texts and chats (the worker's Claude client, AI ledger and limits)
        from gambit.messaging import ai_replies
        ai_replies.configure(runtime.msg, client=app.config.setdefault("AI_REPLIER", ai_replies.client_from_env(deploy_env)),
                             ledger=ai_ledger, limits=ai_limits, capture=capture)
        from gambit.automations import agents as ai_agents   # 2026-11-24: agents made from job cards
        ai_agents.configure(runtime.msg, client=app.config.setdefault("AI_AGENT_WRITER", ai_agents.client_from_env(deploy_env)),
                            ledger=ai_ledger, limits=ai_limits)
    register_capture_routes(app, capture=lambda: capture, secret=lambda: str(app.secret_key))
    register_capture_pages(app, pages=agency_pages, capture=lambda: capture)
    import gambit.automations.engine  # noqa: F401  (project 5: registers the automations' triggers)
    from gambit.automations import describe as automation_describe
    # 2026-11-24: "Tell Sol what should happen" (None when ANTHROPIC_API_KEY or a Claude model is not set; tests put a fake)
    app.config.setdefault("AUTOMATION_BUILDER", automation_describe.client_from_env(deploy_env))
    from gambit.automations import hooks as automation_hooks
    # 2026-11-24 (connect other apps): the root of each automation's signing key, shown on its page (None: not set up)
    app.config.setdefault("AUTOMATION_SIGNING_ROOT", automation_hooks.server_secret(deploy_env))
    register_automation_pages(app, pages=agency_pages, service=crm_service, ledger=ai_ledger, limits=ai_limits)
    register_account_template_pages(app, pages=agency_pages, service=crm_service)   # 2026-11-24: account templates
    results_sealer = Sealer(integrations.key or messaging_config.key) if (integrations.key or messaging_config.key) else None
    register_results_pages(app, pages=agency_pages, service=crm_service,
                           sealer=lambda: results_sealer if state.auth_on else None,
                           public_url=lambda: state.public_url)   # Stage 7: the client's app link in a sent report
    # 2026-11-23 (project 7): invoices and retainers paid through each agency's own Stripe account (fake in demo)
    from gambit.money.stripe import AgencyStripe, FakeAgencyStripe
    money = None
    if state.auth_on and results_sealer is not None:
        demo_stripe = messaging_config.on and not messaging_config.live   # demo messaging also fakes the agency's Stripe
        money = {"crm": crm_service(), "sealer": results_sealer, "stripe": FakeAgencyStripe() if demo_stripe else AgencyStripe()}
    app.config["MONEY"] = money
    register_money_pages(app, pages=agency_pages, money=lambda: money)
    # 2026-11-24 (white label part 2): plans with public sign up pages, and rebilling usage at a markup
    register_resale_pages(app, pages=agency_pages, money=lambda: money, ensure_csrf=_ensure_csrf,
                          check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin)
    # 2026-11-27: agency tiers (bought by the agency's owner; the gate asks the same billing store)
    register_agency_tier_pages(app, pages=agency_pages, billing=lambda: state.billing, environ=deploy_env,
                               service=crm_service)
    register_client_app(app, auth_on=lambda: state.auth_on, memberships=agency_pages.memberships, service=crm_service,
                        check_csrf=_check_csrf_or_403, require_same_origin=_require_same_origin)

    # 2026-11-23: error pages email the owners of GAMBIT_ERROR_ALERTS_AGENCY (at most once an hour) through that agency's
    # sending address in live messaging; otherwise the alert is only logged. Off when the setting is unset.
    alert_agency = str(deploy_env.get("GAMBIT_ERROR_ALERTS_AGENCY", "") or "").strip()
    error_alerts = None
    if alert_agency.isdigit():
        def _send_error_alert(reasons: list[str]) -> None:
            if runtime is not None and runtime.config.live:
                runtime.notify_agency(int(alert_agency), reasons)
            else:
                logging.getLogger(__name__).warning("Error page alert (not emailed, messaging is not live): %s",
                                                    " ".join(reasons))
        error_alerts = ErrorAlerts(send=_send_error_alert)

        def _on_error(_sender: Any, exception: BaseException, **_extra: Any) -> None:
            error_alerts.record(request.endpoint or "unknown page", type(exception).__name__)
        got_request_exception.connect(_on_error, app, weak=False)
    app.config["ERROR_ALERTS"] = error_alerts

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


def configure_logging(environ: Mapping[str, str] | None = None) -> None:
    """2026-12-07 audit: the server had no logging setup, so INFO lines (failed lookups, deleted clients) were dropped and
    warnings reached the container log with no time or source. Timestamped lines with the logger name, level from
    ``GAMBIT_LOG_LEVEL`` (default INFO). Does nothing when logging is already set up (tests, an embedding host)."""
    import logging
    root = logging.getLogger()
    if root.handlers:
        return
    env = environ if environ is not None else os.environ
    level = str(env.get("GAMBIT_LOG_LEVEL") or "INFO").strip().upper()
    logging.basicConfig(level=level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO",
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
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
