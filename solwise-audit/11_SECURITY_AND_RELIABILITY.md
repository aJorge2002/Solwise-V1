# 11 — Security and reliability (cost, data exposure, operational failure)

No secrets or customer records are reproduced. Earlier findings F1–F17 come from the 2026-12-07 backend audit
(`docs/audit/2026-12-07/AUDIT_REPORT.md`); F1–F7 were fixed and deployed on 2026-12-08 (PR #94, commit `3f153da`).
New findings in this audit are numbered S1+.

## 1. Findings

| ID | Severity | Finding | Evidence | Business impact | Remediation | Difficulty | Financial impact | Label |
|---|---|---|---|---|---|---|---|---|
| S1 | **High** | **AWS spend/credit visibility is missing**: no budget or alert could be confirmed, credentials for the audit tool had expired, and the credit's type/expiry is unknown | `04` §1 | Cash charges or credit expiry go unnoticed | Create 2 free AWS Budgets + Cost Anomaly Detection; read Billing → Credits | Low | Protects $10k credits | V (access) / U (state) |
| S2 | Medium | **Unused live secret**: `OPENAI_API_KEY` and OpenAI model/prices are set in production though OpenAI has not been used since Nov | live env names; ledger | Extra key to leak; a config slip (`GAMBIT_OUTREACH_AI=openai`) silently switches provider | Remove from `.env`; revoke the key in OpenAI | Low | Removes exposure | V |
| S3 | Medium | **Groq prices understated ~2×** in the ledger defaults ($0.075/$0.30 vs $0.17/$0.36; 120b $0.15/$0.60 vs $0.33/$0.71) | `ledger.py:46-47`; Groq docs | Caps protect less than they appear to | Set `GAMBIT_AI_PRICE_*` env to current prices | Low | Accuracy only (cents today) | V |
| S4 | Medium | **Plan prices don't bound outreach usage**: a $49 Leads customer running 12 Pro runs/month costs ≈ $47 in AI | `06` §4 | Negative margin per heavy customer | Per-plan monthly run/brief quotas using the ledger | Medium | Up to ~$45/heavy customer/month | E |
| S5 | Medium | **App-wide AI cap $50/month** (live) will block all paid AI after ≈ 16–40 runs in a month with no warning to the founder | live env; `ledger.py` | Outage of the paid feature once customers arrive | Raise with revenue; alert at 80 % | Low | n/a | V |
| F17 | Medium | Claude SDK `max_retries=1`: a timed-out call can be billed twice, recorded once | `claude_client.py:86` | Under-recorded cost | Owner decision: set 0 or record retries | Low | ≤ 2× on timeouts (U frequency) | V |
| F11 | Medium | Agent daily cap counts only written messages | `agents.py:730-733` | Runaway paid calls bounded only by $ caps | Count every paid call | Low | Bounded by ledger | V |
| S6 | Low | **Unattended paid AI**: AI replies and agents spend Claude money from inbound webhooks with no user present | `ai_replies.py`, `agents.py` | Spam inbound could burn budget | Already capped (6/conv/24 h, 200/client/day, $ caps); add per-agency daily $ cap | Low | Bounded | V |
| S7 | Low | **Anonymous paid endpoint**: onboarding brief calls Groq for non-signed-in visitors | `brief/ai.py`; 300/day/server, 12/IP/h | Abuse costs ≤ 300 × $0.0006 ≈ $0.18/day | None needed | — | negligible | V |
| S8 | Low | **Prompt injection surface**: lead websites (briefs) and inbound customer messages (agents/replies) flow into prompts | `safe_fetch.py`, `ai_replies.py` | Manipulated brief text or reply; no tools to abuse; drafts need human approval; replies may auto-send | Keep agents tool-free; require approval for first replies per conversation (option) | Medium | Low | I |
| F8 | Low | SES/SNS hooks pick the agency from the message body | `hooks_routes.py:109` | Cross-agency message spoofing by another registered agency | Route by subscription ARN | Medium | — | V |
| F15 | Low | No HSTS header from the app (also not added at Cloudflare per earlier check) | headers | Downgrade risk on first visit | Enable HSTS at Cloudflare | Low | — | V |
| F16 | Low | `/healthz` blind to failing tick jobs and dead run threads | `public_routes.py` | Silent partial outage | Add job error counters; external uptime probe | Low | — | V |
| S9 | Low | **No CI**: tests (7,418) run only by hand; full serial run 20+ min | no `.github/` | Regressions reach production | GitHub Actions with sharded pytest (free minutes for public/limited private) | Low | — | V |
| S10 | Low | **No restore drill recorded** from S3 onto a fresh host | `VERIFICATION_AND_OPERATIONS.md` §6 | Backups may not be restorable when needed | Quarterly restore drill | Low | — | V |
| F9, F10, F12, F13, F14 | Low | Email recovery blind; webhook double-run; billing usage failure fails open; unbounded reads; no WAL on two DBs | earlier audit | Reliability edge cases | As in earlier report | Low–Med | — | V |

## 2. Checklist from the brief

| Item | Status | Label |
|---|---|---|
| Exposed credentials in repo | None found in tracked files by the earlier audit; secrets live in host `.env` | V (earlier scan) |
| Missing authentication / admin endpoints | Agency and admin pages require sign-in (302 to login verified live); admin CLI is server-side only | V |
| Missing rate limits | Present on onboarding, reports, chat, Sol, describe, webhooks, resale checkout | V |
| Publicly accessible paid endpoints | Only S7 (Groq, capped) | V |
| Excessive IAM | UNKNOWN (account not readable). Server's S3 credential scope not inspected | U |
| Customer data isolation | Owner/agency ids on every store query; not re-tested here | I |
| Unrestricted scraping | Fetches limited (3 pages/site, 1 MB, robots.txt, public-IP pinning) | V |
| Request size limits | Upload and body caps exist (not re-measured) | I |
| Dependency vulnerabilities | 6 pinned packages; no scanner run in this audit | U |
| Logging of sensitive data | Logger calls reviewed earlier: no PII; keys never logged | V |
| Duplicate subscription/payment events | Stripe events de-duplicated by `events.event_id` primary key | V |
| Spending controls | Ledger + run cap + Places caps (good); see S4/S5 | V |
