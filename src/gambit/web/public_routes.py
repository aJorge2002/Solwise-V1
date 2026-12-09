"""Small public operational and trust pages kept out of the application factory."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable, Mapping
from typing import Any

from flask import Flask, make_response, render_template

from gambit.web import seo


def _contact(environ: Mapping[str, Any] | None) -> str:
    value = str((environ if environ is not None else os.environ).get("GAMBIT_PRIVACY_CONTACT") or "").strip()
    return value if re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[a-z]{2,}", value) else ""


def register_public_routes(
    app: Flask,
    *,
    database: Callable[[str], sqlite3.Connection],
    environ: Mapping[str, Any] | None,
) -> None:
    @app.get("/healthz")
    def healthz() -> Any:
        """Return no-detail readiness for the main database and live messaging worker."""
        try:
            database("live").execute("SELECT 1").fetchone()
            body, status = "ok\n", 200
            messaging = app.config.get("MESSAGING_RUNTIME")
            if messaging is not None and messaging.config.live and messaging.heartbeat_stale():
                body, status = "unavailable\n", 503
        except (sqlite3.Error, OSError, RuntimeError):
            body, status = "unavailable\n", 503
        response = make_response(body, status)
        response.mimetype = "text/plain"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/about")
    def about() -> str:
        """2026-12-08 (owner brief): what Solwise is, whom it serves and who builds it. The data page moved to /your-data."""
        return render_template("company_about.html", page="about", contact=_contact(environ), seo=seo)

    @app.get("/about/adrian-jorge", endpoint="founder")
    def founder() -> str:
        return render_template("founder.html", page="founder", contact=_contact(environ), seo=seo)

    @app.get("/your-data", endpoint="your_data")
    def your_data() -> str:
        """What happens to uploaded files (was /about until 2026-12-08)."""
        return render_template("your_data.html", page="your_data", contact=_contact(environ))

    @app.get("/files")
    def accepted_files() -> str:
        return render_template("accepted_files.html", page="files")

    @app.get("/terms")
    def terms() -> str:
        return render_template("terms.html", page="terms", contact=_contact(environ))

    @app.get("/privacy")
    def privacy() -> str:
        return render_template("privacy.html", page="privacy", contact=_contact(environ))
