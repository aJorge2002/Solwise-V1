# Continue Solwise: finish white label and "Sol answers texts and chats", then release (handoff 2026-11-24)

Copy everything in the box into a new session.

```text
You are continuing work on Solwise (code name Gambit), a Flask app in C:\Users\ajorg\Solwise V4. Follow the HOW TO WORK
section of docs/handoff/2026-11-23-lucrative-solwise-prompt.md (TDD with a failing pytest test first, ledgers with
"Ruling:" lines, tests only in pytest with fakes, plain words and no dashes in page copy, backup before deploys, end
every reply with a short checklist). Never commit, push or deploy without the owner's OK in this session.

READ FIRST: CLAUDE.md; docs/brain/03 Status.md (top entries); docs/brain/02 Decisions.md (top);
docs/superpowers/specs/2026-11-24-white-label-design.md and its ledger .superpowers/sdd/2026-11-24-white-label/progress.md;
docs/superpowers/specs/2026-11-24-ai-replies-design.md and its ledger .superpowers/sdd/2026-11-24-ai-replies/progress.md.

STATE:
- Live solwise.org runs dc36cc9 (easier automations + account templates; crm.db v9). Server: ssh -i
  %USERPROFILE%\.ssh\lightsail-oregon.pem ubuntu@16.148.95.73; code /opt/solwise; settings /opt/solwise/deploy/.env.
  Deploy = docs/deploy-lightsail.md part 8 (backup inside the container first; checks: /healthz, key pages, integrity
  of every *.db via python in the container (no sqlite3 on the host), crm.db version, logs).
- Branch feat/white-label (not pushed, not deployed):
  201b6fb white label part 1 (agency brand, custom domains, crm.db v10)
  89840b8 white label part 2 (markup billing, plans with paid sign up /join/..., crm.db v11)
- Full suite on 89840b8: 6,051 passed, 1 skipped.
- NOT DONE, in this order:
  1. Independent read-only review of white label (dc36cc9..89840b8) on the most capable model: host header trust,
     logo upload, join flow and Stripe webhook (either event order, replay, refunds), money math, whether /signup is
     reachable for a new business owner through the access gate and paywall, migrations v9 to v11 (slug backfill).
     Fix every finding test first; full suite.
  2. Build "Sol answers texts and chats" per its spec (designed only; nothing built yet): crm.db v12, server switch
     GAMBIT_AI_REPLIES off by default, redaction before Claude, suggest and auto modes, handoff rules, worker time
     budget, AI ledger. Then the same independent review and fixes; full suite.
  A previous attempt at both stalled with no output; keep each helper's scope small.
- Ignore deploy/set-agency-stripe.sh showing as modified (line endings only); never stage it.

OWNER DECISIONS TO ASK (one message, with a recommendation each):
1. AI replies send what customers write to Claude (names, emails, phones, addresses removed first). The CRM rule says
   contact details never go to AI prompts: approve a dated exception before GAMBIT_AI_REPLIES=on? (Recommend: yes,
   suggest mode first.)
2. Release white label (and AI replies with the switch off) to solwise.org? crm.db goes v9 to v12; older builds
   cannot open it; rollback = restore the backup. Check GAMBIT_PUBLIC_URL is set in the live .env first.
3. Custom domains need the owner's Cloudflare step per agency (custom hostname, certificate), then
   python -m gambit.crm.admin connect-domain <host>.
Also pending from earlier: the live $1 Stripe check; Twilio upgrade and Retell; test Sol's automation builder live
signed in; the first real client's free week.
```
