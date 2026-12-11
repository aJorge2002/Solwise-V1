# Continue Solwise: finish and release AI agents (handoff 2026-11-24)

Copy everything in the box into a new session.

```text
You are continuing work on Solwise (code name Gambit), a Flask app in C:\Users\ajorg\Solwise V4, branch feat/white-label.
Follow the HOW TO WORK section of docs/handoff/2026-11-23-lucrative-solwise-prompt.md (TDD with a failing pytest test
first, ledgers with "Ruling:" lines, tests only in pytest with fakes, plain words and no dashes in page copy, backup before
deploys, end every reply with a short checklist).

READ FIRST: CLAUDE.md; docs/brain/03 Status.md (top); docs/superpowers/specs/2026-11-24-agents-design.md and its ledger
.superpowers/sdd/2026-11-24-agents/progress.md.

STATE:
- Live solwise.org runs 5c20015 (white label + Sol answers; crm.db v12; GAMBIT_AI_REPLIES=on; Cloudflare rule removing
  X-Forwarded-Host active). Server: ssh -i %USERPROFILE%\.ssh\lightsail-oregon.pem ubuntu@35.92.67.206; code
  /opt/solwise; settings /opt/solwise/deploy/.env. Deploy = docs/deploy-lightsail.md part 4 then part 8 (backup inside
  the container first: sudo docker compose exec -T app python -m gambit.backup create --keep 14; checks: /healthz, key
  pages, integrity of every *.db via python in the container, crm.db version, logs). Release branch
  feat/sol-everywhere-dashboard is fast-forwarded to feat/white-label and both are pushed to the `backup` remote.
- UNCOMMITTED on feat/white-label: AI agents (crm.db v13 agent_jobs; automations/agents.py; AI steps ai_text/ai_email;
  six job cards; page /agency/c/<id>/ai-agents; drafts on the conversation page; AI usage rebilled as ai_agent and
  ai_reply). Off unless GAMBIT_AI_AGENTS=on.
- OWNER APPROVED (2026-11-24): "keep going, deploy when green" for this feature.
- NOT DONE, in order: 1) fix every finding of the independent review (see the ledger; if no review section exists, run a
  fresh read-only review on the most capable model first), test first; 2) full suite green
  (python -m pytest -q -p no:cacheprovider, about 9 minutes; last green 6,128 before agents); 3) update docs/brain/03
  Status.md, commit (one commit, never stage deploy/set-agency-stripe.sh), fast-forward feat/sol-everywhere-dashboard,
  push both to backup; 4) deploy with a backup first (crm.db v12 -> v13); 5) ask the owner whether to set
  GAMBIT_AI_AGENTS=on (it extends the dated rule exception in docs/brain/01 Architecture Rules.md from Sol's replies to
  agent messages; add that line to the rules and 02 Decisions.md when approved).
Also pending: first real client (chat on, Sol answers Suggest); live $1 Stripe check; Twilio upgrade and Retell.
```
