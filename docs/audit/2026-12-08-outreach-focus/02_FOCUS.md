# 02 — Focus decision (provisional)

## Recommendation

**Customer:** a freelancer or 1–5 person agency that sells a digital service (websites, local SEO, answering/booking,
review management) to local service businesses (trades, dental and medical offices, salons, gyms) in the western US.

**Core job:** *"Give me 10 local businesses I can contact today that need what I sell, show me the proof, and hand me a
message I'd actually send."*

**Desired outcome (what "done" means for the customer):** a run that finishes within its budget and time, returning
the number of leads asked for (or an honest explanation why not), where every lead has (a) a reason quoted from a
source the user can open, (b) a working way to reach them (published email or phone), and (c) an email, call opener and
text that use only those sourced facts — all for well under $1 of AI cost per lead.

## Why this job and not another

| Candidate | Pain / frequency | Evidence of demand | Maturity | Cost to make excellent | Competition | Verdict |
|---|---|---|---|---|---|---|
| **Find qualified local clients (Outreach Pro + free report)** | Weekly, directly tied to revenue | Weak but best available: paid tiers built around it, home page leads with it, the only workflow with real AI spend (95% of it), 7 free reports | Code complete; **never completed a run in production** | Medium: grounding, cost, reliability fixes | High on rows (LeadSwift, D7, Scrap.io), low on cited reasons | **Deepen now** |
| Financial analytics for owners | Monthly | 4 workspaces, 3 reports, mostly October; 0 paid | Complete, cheap (Groq) | Low | Very high (QuickBooks, Fathom, Xero reports, ChatGPT) | Freeze |
| Agency CRM + messaging + agents | Daily | 1 agency (founder's), 8 messages | Built, flag-gated | High (deliverability, compliance) | Extreme (GoHighLevel etc.) | Freeze |
| Workspace advisor / quiz | Rare | 64 quiz starts, 1 completed | Complete | Low | ChatGPT | Maintain (low cost) |

Evidence vs assumption: there is **no customer evidence** for any segment (0 paying customers, no feedback data). The
recommendation rests on (1) where the product and pricing already point, (2) where usage and AI spend actually happened,
and (3) a competitive gap that is suspected, not proven (see `03_COMPETITORS.md`). The easiest thing to polish would
be financial analytics; it is not the most valuable job.

**Smallest validation step:** give 5 target freelancers/agencies one finished run each for their own market and offer,
and ask two questions after they read it: "Would you contact at least 3 of these this week?" and "Would you pay $49 a
month for this every week?" Count yeses; record which leads they rejected and why. No feature work is needed for this.

## Capability classification

| Capability | Class |
|---|---|
| Outreach Pro run: search, site reads, brief, fit, draft (email, call opener, text), approve, Gmail send, follow-ups | **Deepen now** |
| Free client report (lead magnet into the core job) | **Deepen now** (accuracy and honest claims only) |
| Shared research cache, per-job model routing | Maintain (cost support for the core job) |
| Google Places listings, OpenStreetMap local DB | Maintain (sources for the core job) |
| Billing / agency tiers, sign-up | Maintain |
| Financial analytics, Sol helper, workspace chat, onboarding quiz | Freeze |
| Agency CRM, inbox, messaging, automations, AI agents, AI replies, booking, forms, chat widget, invoices, results reports, white label | Freeze (keep running for the one agency; no new work) |
| Dormant Groq website research / discovery / deep research modules | Candidate to retire (no route uses them) |
| OpenAI outreach provider (configured, unused since Nov) | Candidate to retire (remove the production key) |
| Anywhere runs (added 2026-12-08) | Freeze as experimental: low fit scores in the live test; not part of the core customer |
