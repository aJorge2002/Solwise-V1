# Handoff, 11 Dec 2026 (stopped at the 5-hour limit: 100%; weekly 37%)

```mermaid
flowchart LR
  A[PR 123 agent outreach<br/>LIVE 72ec349] --> B[PR 124 text alert<br/>LIVE 48ec02a, db v20]
  B --> C[PR 125 ntfy push alert<br/>LIVE 6c6cd37, db v21]
  C --> D[PR 126 holding-reply fix<br/>merged 90fb48b<br/>release was running]
  D --> E[Delete agent button<br/>branch feat/delete-agent<br/>UNCOMMITTED, tests not run]
  C -.-> F[Simpler agent UI<br/>side session, plan only]
```

## Live now (verified)
- **Agent outreach (PR 123):** on the agent page you click Start outreach, enter the recipient email, review the first email, then press Send & enable replies.
- **Hand-over alerts:**
  - the **email** alert goes to the owner's Solwise address;
  - the **ntfy push** goes to the owner's phone. It is set as agency 1 `alert_push`, and a test push through the worker was sent: outbox 21.
  - The **text** alert is built but switched off: `alert_phone` and `alert_from` are cleared. The Twilio trial has no number, and verifying a phone needs a paid upgrade. The Twilio SID and token are saved, sealed.
- **Deleted agents:** workflows 1 "Answer new leads" (PB Automations), 9 "Adrian J." and 10 "Pedro". They were unused; the owner approved. Workflow 8 "Solwise sales" was kept.

## Check first
1. Did the release of `90fb48b` (PR 126) finish? Run `ssh -i ~/.ssh/lightsail-oregon.pem ubuntu@35.92.67.206 "tail -1 /opt/solwise/DEPLOYED"`. It should say `90fb48b`. If it doesn't, run `python scripts/release.py --commit 90fb48b --yes`.
2. The Delete agent work sits in the worktree `C:/Users/ajorg/Solwise-V4-site`, branch `feat/delete-agent` (from `90fb48b`). It is uncommitted.
   - `agents.delete_agent`: only when the agent is off and has no queued, working, draft or listening jobs. It deletes the agent's jobs, runs and workflow, and logs "Agent deleted: …".
   - Route: `op == "delete"` in `agency_ai_agents` (`messaging_routes.py`).
   - Button: a "Delete this agent" `<details>` block with `data-confirm` in `agency/agent_page.html`.
   - Tests: 3 new tests at the end of `tests/test_agent_outreach.py`. **Not run yet.**

## Next
- Run `python -m pytest -q tests/test_agent_outreach.py`, fix any failure, and then run `python scripts/run_tests.py`.
- Ask the owner before commit, PR, merge and release.
- The side session "Simplify making and editing an agent" (branch `claude/infallible-davinci-ad8bf4`) only planned; it built nothing. Its plan is in the side-session notes, `simple-agent-form-handover.md`.
- On "wrap up": add RELEASED lines to `docs/brain/03 Status.md` (72ec349 #123, 48ec02a #124, 6c6cd37 #125, 90fb48b #126). Add to `02 Decisions.md`: alerts by ntfy push because the Twilio trial needs a paid upgrade; agents can be deleted only when off with nothing open.

## Paste this to continue
> Solwise V4 (`C:\Users\ajorg\Solwise V4`; worktree `C:\Users\ajorg\Solwise-V4-site`), live at solwise.org (Lightsail 35.92.67.206, key `~/.ssh/lightsail-oregon.pem`). Read `docs/handoff/2026-12-11-alerts-delete-agent-handoff.md`. First confirm `/opt/solwise/DEPLOYED` says `90fb48b`. Then, on branch `feat/delete-agent` in the worktree, run `python -m pytest -q tests/test_agent_outreach.py` and fix the Delete agent tests. After that, run the full suite with `python scripts/run_tests.py` and ask me before committing or deploying. Rules: never print secrets, never overlap test runs, end each reply with a short checklist.
