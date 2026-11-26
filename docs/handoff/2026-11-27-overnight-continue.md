# Continue the overnight build: Stage 7 (paste the prompt below into a new session)

Written 2026-11-26 (~04:55 Pacific) when the overnight session reached 84% of its 5 hour usage window. Stages 1 to 5
are released on solwise.org and merged to main (PRs aJorge2002/Solwise-V1#9, #11, #12, #13, #14). Stage 6 (the value
evaluation) is written in `docs/evaluations/2026-11-26-product-value.md` and merged through a docs PR. Stage 7 is not
started: nothing is half built, there is no open branch for it.

---

## The prompt

You are continuing the overnight build of Solwise (code name Gambit, a Flask app; `python -m pytest -q` runs the tests).
Read `docs/handoff/2026-11-26-overnight-end-to-end.md` (its working rules, release gate and usage stop still hold, and
so does the owner's standing authorization for these stages), then `docs/evaluations/2026-11-26-product-value.md`.

**Next: Stage 7, "Make the evaluation jump", branch `feat/value-lift` from `main`.**

1. Short design `docs/superpowers/specs/2026-11-27-value-lift-design.md` with `Ruling:` lines. Build, from the
   evaluation's top 10, in this order as time allows:
   - #2 **A first screen that shows money made**: on Today (`/agency`, `agency/index.html`), a results band: leads found
     this month (Outreach prospects with `details.lead`), replies, clients won this month (prospects whose details have
     `client_id`, see `outreach/details.py`), and revenue under management (paid invoices this month from `money`).
     Only recorded values, each with where it came from. Must be visible on the first screen after sign in.
   - #6 **Reply tracking on Leads**: when a sent outreach email's recipient writes back (Gmail thread read on a press
     only; check `01 Architecture Rules.md` for the Gmail scope: today it is `gmail.send` only, so reading replies needs
     the owner's OK and a new scope. If that is the case, write a `Ruling:` to defer and build #5 instead).
   - #5 **One click client setup from Won**: on Won (`work_outreach_won` in `web/outreach_routes.py`) offer an account
     template (`automations/account_templates.py`) to apply in the same press.
2. Plan, TDD, full suite (shard runner), one review on the most capable model, one fix pass, full suite, release
   through the gate (backup, deploy, health check), then rescore the evaluation and add the new scores to it.
3. Update `docs/handoff/2026-11-27-morning-report.md` with Stage 7's result.

Deploy commands, health check script and the gate are in the end-to-end handoff. The health check script used tonight
is `/tmp/health.sh` on the server (it may be gone after a reboot: it ran `docker compose ps`, curled /healthz, /,
/login, /signup, /agency, /app, /work/outreach inside the container and grepped the last 3 minutes of logs).
