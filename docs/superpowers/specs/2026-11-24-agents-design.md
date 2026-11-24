# Agents: make an AI agent in a few clicks (2026-11-24)

Owner: "I want the ability for the client to make their own agents with a few clicks of a button and a small prompt all
from solwise" and "whatever you recommend for the most lucrative and efficient option. scan the market. see how solwise
can win the industry here. Go end-to-end and build it." Every call below is Claude's; each is a `Ruling:` line in
`.superpowers/sdd/2026-11-24-agents/progress.md`.

## Market (2026-11-24 scan)
- GoHighLevel: Conversation AI and Voice AI per agency plan ($50 or $97 a month flat AI Employee plans); Agent Studio is a
  separate visual builder (knowledge bases, API calls, decision logic), billed per use at token rates. Powerful, but a
  technical builder with unpredictable cost.
- Local service tools (Signpost, Numa, OpenPhone): missed call text back, AI reception, follow up; about $99 to $250 a
  month. Small businesses buy outcomes ("never lose a lead", "fill the calendar"), not agent builders.
- n8n, Relevance, Lindy: general agent builders; nothing tied to a small business's own CRM, consent rules and money.

## How Solwise wins
Agents by job, not by flowchart: pick a job card, say in a sentence or two how the business wants it done, choose
"I approve each message" or "send by itself", done. Each agent runs on Solwise's own events with every consent, STOP and
quiet hours rule, shows what it did, and its AI cost is rebilled by the agency at its AI markup (Rebilling page). That is
the lucrative part: the agency sells agents in its plans and earns on every message.

## Approaches
1. **Agents are automations with an AI step (chosen).** A new step kind writes the message with Claude from the agent's
   prompt, then sends it or waits for a member's OK. Agent cards make a ready automation (trigger, AI step, stops) in one
   press. Reuses triggers, runs, consent, quiet hours, stop steps, pages and the worker. Smallest build, safest.
2. A free agent that picks its own tools in a loop (Claude decides to tag, move, text, book). Most flexible, but costly,
   hard to make safe with customers' details, and slow to build. Later, if owners ask.
3. A voice agent builder (Retell). Highest price point, but Retell and Twilio are not live yet. Later.

## What gets built
- Step kinds `ai_text` and `ai_email` (`workflows.STEPS`): fields `prompt` (the agent's instructions, up to 800
  characters) and `approve` (true: a member approves each message; false: sends by itself). Offered in the builder and
  Sol's builder schema only while `GAMBIT_AI_AGENTS=on`; refused when saved while off (like Send to another app).
- When a run reaches an AI step, the engine parks the run (status waiting, no due time) and adds an `agent_jobs` row in
  the same transaction. No network inside the engine's transaction.
- A worker TICK job (`automations/agents.py: run_due`) takes up to 5 jobs and 20 seconds per tick: builds context
  (business name, what Sol knows from `ai_reply_settings.knows`, the agent's prompt, the trigger (form answers,
  appointment type and time, deal stage), the last 6 messages with this contact, redacted with `ai_replies.redact`,
  booking and review links) and asks Claude (strict schema `{message, subject, skip, reason}`). Reply checks are
  `ai_replies._check_reply` rules (only `{first_name}` placeholder, no foreign links or bare web addresses, no marks,
  600 characters for texts, 2,000 for emails). Texts get "Reply STOP to opt out." added when missing.
- Send by itself: the message goes out through the engine's own send path (consent, STOP, quiet hours, readiness), the run
  moves on. Approve each: the draft waits on the agent's page and the conversation ("Agent draft") with Send (editable)
  and Skip; Send sends and moves the run on, Skip moves on without sending. A draft not decided in 3 days is skipped.
- `skip: true` from Claude, a failed check, a Claude error or the AI budget used up: the step is skipped with the reason
  on the run (the run goes on), never a send.
- Cost: AI ledger purpose `ai_agent`, owner `agency:<id>`; the settled cost is also added to the client's usage as kind
  `ai_agent` (and Sol answers' as `ai_reply`), so the Rebilling AI markup bills it. Daily cap 200 AI messages per client.
- crm.db v13: `agent_jobs` (id, agency_id, client_id, run_id, workflow_id, step_index, contact_id, channel, approve,
  status queued/working/draft/sent/skipped/failed, subject, body, reason, created_at, updated_at, decided_by).
- Pages: an **Agents** page per client (`/agency/c/<id>/agents`, owner and admin to make; drafts visible to anyone who may
  send messages): 6 job cards, each one press to open a short form (name, "How should it sound and what should it say",
  text or email, approve or by itself) and Create. Lists the client's agents (on/off, drafts waiting, sent this month,
  replies this month) and the drafts waiting. Agents also appear on the Automations page (they are automations).
- Job cards (existing triggers only): Answer new leads (form), Missed call follow up (missed_call), Quote follow up
  (stage, after 2 days, stop if replied), Win back past customers (list), Review after the job (completed), Rebook no
  shows (no_show).
- New agents start on when they approve each message; agents that send by themselves start off until a member turns
  them on (Ruling).

## Not in this part
Agents that choose their own tools; voice agents; agents made by client logins in the phone app (agency builds,
the business owner sees results); editing an agent's draft in the phone app.

## Owner decisions this needs
`GAMBIT_AI_AGENTS=on` extends the 2026-11-24 rule exception (customer words, redacted, to Claude) from replies to
agent messages. Off until the owner says so.
