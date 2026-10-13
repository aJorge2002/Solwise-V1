# Checkpoint A: sessions and cookie (2026-10-12)

- New: `src/gambit/auth/session_db.py` (sessions.db: sha256 of the id, account id, email, times; no Supabase token), `src/gambit/web/wsgi.py`, tests `test_session_db.py`, `test_sessions_persist.py`, `test_production_settings.py`.
- Changed: `auth/sessions.py` (12 h idle, 7 days max), `web/app.py` (stored sessions, production mode, SESSION_REFRESH_EACH_REQUEST=False), `check_gone.html` ("upload the file again"), `tests/conftest.py`.
- Rewritten tests: 3 in test_auth.py (D2), test_security_access.py identity test -> ended-session test, hostile-filename assertion narrowed to the injected cookie.
- Full suite 3,338 passed + 1 skipped; Node 10. Mutations M1, M1b, M2, M3, refresh: all caught.
