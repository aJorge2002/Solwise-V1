"""Small public operational and trust pages kept out of the application factory."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable, Mapping
from typing import Any

from flask import Flask, make_response, render_template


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
        return render_template("about.html", page="about", contact=_contact(environ))

    @app.get("/files")
    def accepted_files() -> str:
        return render_template("accepted_files.html", page="files")

    @app.get("/terms")
    def terms() -> str:
        return render_template("terms.html", page="terms", contact=_contact(environ))

    @app.get("/privacy")
    def privacy() -> str:
        return render_template("privacy.html", page="privacy", contact=_contact(environ))
