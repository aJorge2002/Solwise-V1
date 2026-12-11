# Handoff: live test of agent skills by email (2026-12-07)

## STATE AT END (2026-12-08 ~05:30 UTC) — read this first
- **Live = `origin/main` `25c2829`, crm.db v18.** Shipped today: #90 reply turns no longer cancelled as "appointment
  cancelled"; #91 agents see `{first_name}`, not `[name]`; #92 email replies thread ("Re:" + In-Reply-To/References,
  14 days, v18 `messages.email_ref`/`email_refs`); #93 holding reply + team alert on hand over, real send status on
  the contact page. Each: backup first, healthy, 0 errors.
- Live test done: first email, reply answered, hand over, alert all seen. Not seen live: the holding reply (client
  3's history has an unanswered "send the link to the site", so a restarted agent hands over at once). **Test agent
  (automation 8) is OFF.** Client 3, test.solwise.org DNS and SES identity are still there (ask before removing).
- **This folder is NOT main:** it is on `feat/shared-sending-domain` at `a3ceff5` (4 merges behind live) with the
  shared sending domain uncommitted (spec/plan in `docs/superpowers/`, ledger `.superpowers/sdd/2026-12-07-shared-sending-domain/`).
  Its schema step is v18 and **must be renumbered to v19** (main took v18). Also uncommitted: `03 Status.md` release lines.
  Audit from a fresh worktree of `origin/main`, and do not discard this folder's changes.
- Full suite fast: `python ".agents/tasks/solwise-ui-revamp/run_shards.py" <out_dir> 6` (~6-9 min).

**Goal:** the owner wants to try a real agent conversation on solwise.org. The owner plays the customer, a
keep-going agent emails them, the owner replies, and we check that the agent answers and picks its label and
deal move. Texts are out for now: no client has a Twilio number or A2P approval (that costs money and takes days).

## Done so far (live solwise.org, agency 1)
- Agent skills are live: PR #82, then the minors in PR #87 (merge `9db2efb`). crm.db is v17.
- Created the test client **"Lyre Test (agent test)"**, client id **3**. It was set up from "Any business" (tags,
  pipeline, 6 automations, all OFF). Its phone is the owner's test number.
- Added the email domain **test.solwise.org** (from "Lyre Test", hello@) in SES via the client's Phone and email
  page (`/agency/c/3/messaging`). Status: **Waiting for DNS**.
- The browser pane has a Cloudflare sign-in tab open. The owner must sign in (Claude never types passwords).
  Claude in Chrome does not connect, because the owner's Chrome uses a different account.

## Next steps
1. In Cloudflare, zone solwise.org, add these 6 records (DNS only, not proxied):
   - CNAME `oqhug4cdtn36zq77mz6odyvimdyghk5v._domainkey.test` -> `oqhug4cdtn36zq77mz6odyvimdyghk5v.dkim.amazonses.com`
   - CNAME `4hhkfvs7zolnmschpflxrz4xgbik537r._domainkey.test` -> `4hhkfvs7zolnmschpflxrz4xgbik537r.dkim.amazonses.com`
   - CNAME `lm3iod76bda5q546p3cd4zqndcr5nrq3._domainkey.test` -> `lm3iod76bda5q546p3cd4zqndcr5nrq3.dkim.amazonses.com`
   - MX `mail.test` -> `feedback-smtp.us-west-2.amazonses.com`, priority 10
   - TXT `mail.test` -> `v=spf1 include:amazonses.com ~all`
   - TXT `_dmarc.test` -> `v=DMARC1; p=none;`

   These touch only test.solwise.org; nothing on solwise.org itself changes.
2. Back on `/agency/c/3/messaging`, press **Check** until the email domain shows verified. This can take minutes to hours.
3. Add the client's postal address on its Overview/Details page; every email must show it. Use the one the owner
   gives. The other test client uses 45 Stenner St, San Luis Obispo, CA 93405; confirm with the owner first.
4. Add the owner as a contact on client 3 (name, test email, test phone). Record email consent "opted in" with
   evidence "Owner asked for a live agent test in chat (2026-12-07)".
5. Make an agent that sends by itself with "Keep the conversation going" on (replies 3, listen 3 days), by email.
   The simplest route is an automation with a list trigger and one AI email step (approve off). Turn it on, then
   start it for the owner's contact.
6. The owner receives the email and replies. Check it on `/agency/c/3/ai-agents`, in the conversation and in
   Activity:
   - the reply turn ran (agent_jobs turn 1);
   - the answer was sent;
   - the label and deal move (`agent.label`), or hand over (`agent.handover`).

   Try "not interested" or "please stop contacting me" too.
7. Clean up: turn the test agent off. Archive client 3 only if the owner says so. Remove the DNS records and the
   SES identity only if the owner says so.

## Server facts
- `ssh -i ~/.ssh/lightsail-oregon.pem ubuntu@35.92.67.206`. Code is in `/opt/solwise`; compose is in
  `/opt/solwise/deploy`. The app listens on 127.0.0.1:5000. Data is in `/data/Gambit/crm.db` inside the container.
- Messaging mode is live.
- Rules:
  - Back up before any deploy: `sudo docker compose exec -T app python -m gambit.backup create --keep 14`.
  - Never commit, push or deploy without the owner's OK.
  - Stop at 95% of the 5-hour usage window.
