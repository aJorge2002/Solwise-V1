"""Production entry point for a WSGI server: ``gambit.web.wsgi:app`` (launch gate D3).

Importing it builds the app in production mode: the session cookie is always Secure, HttpOnly and SameSite=Lax, and
the app refuses to start with accounts off. Settings come from the environment (see the hosting checklist). Run
exactly one process: sign-in throttles, held uploads and rate counts live in memory. No WSGI server is bundled;
``python run.py`` stays the local, 127.0.0.1-only way to start Solwise.
"""

from __future__ import annotations

from gambit.web.app import SEARCH_PAUSED, create_app

app = create_app(search_paused=SEARCH_PAUSED, production=True)
app.extensions["gambit"].held_uploads.start_sweeper()  # held files deleted at their deadline, even when idle
