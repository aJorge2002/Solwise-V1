# Architecture rules (apply when changing anything)

- **Evidence or nothing.** Every claim traces to a source. Quotes must appear word for word on the cited page. Nothing invented, converted, estimated or silently resolved.
- **User-click only.** Groq/network calls start only from an analyst POST. GET, refresh and filters never fetch or call an LLM.
- **Hard budgets in code.** Request, page, character, query and time limits are checked before every Groq request and fetch. No retries, no fallback model or provider.
- **Safe fetching.** Public http/https only, ports 80/443, obey robots.txt, no logins, no private/local addresses. Social, map and directory pages refused as business sites. Page text is untrusted.
- **Pure core, I/O at the edge.** `finance/sec_facts.py` and `finance/workspace.py` have no I/O. Tests inject openers/clients and never touch the network.
- **Verification levels never inflate.** Search-suggested site is never "Verified"; an existing site is never replaced by a search result without explicit Replace.
- **Secrets and state.** Keys from env only. Tokens stay server-side. Research/website state lives outside the repo in `%LOCALAPPDATA%\Gambit\`. Local app binds to 127.0.0.1.
- **Owner-scoped Deep Research.** Every report records `owner_id`; reads take the requester's id, and a missing or not-yours report is the same 404. Routes need a verified user, POSTs need CSRF + same origin, responses are `no-store`.
- **Schema changes need approval** (SmartMatch milestone is pending).
- **books.db migrations are additive, forward-only and transactional** (one `BEGIN IMMEDIATE`, version bump inside it, refuse anything that is not the expected shape). `schema_v1.sql` is frozen; no hidden backups; test on synthetic files only.
- **Accounts on = private by default.** New workspace or paid-call routes go in `PRIVATE_ENDPOINTS` (`web/app.py`); per-user state is keyed by the viewer; bad auth settings must stop startup, never open routes.
- **Paid AI calls go through the ledger.** Reserve the worst case before the call, settle after, one request, no retry; never send an uploaded file, only calculated aggregates the user has consented to send. Financial routes (`/financials*`) are private and owner-scoped.
- **Connected calendars (owner-approved exception, 2026-10-20).** Google Calendar and Calendly are called with the owner's own OAuth sign-in, only for the hosts in `integrations/http.py`, and only when the owner presses Connect (and the provider's redirect back), Refresh, Also add to / Update on / Delete from Google, or Disconnect. Viewing a page never calls out. Tokens are sealed with Fernet (`GAMBIT_INTEGRATIONS_KEY`, `cryptography` pinned); a half-set setting stops startup. Nothing is written to Google without a press; Calendly is read only.
