# Agents are their own thing (design, 2026-11-26, overnight; owner asleep, calls are Ruling lines)

## Goal (owner)

"Better functionality with the agents (agents need to be their own thing)." Today an AI agent lives inside one client's
Set up (`/agency/c/<id>/ai-agents`, six job cards, `agent_jobs` in crm.db v13). An agency owner with ten clients has to
open ten pages to see what their agents did.

## Brainstorm (answered from the goal and the code)

- An agent is an automation with an AI step (`workflows.steps`, type `ai_text` or `ai_email`) for one client. Its work is
  `agent_jobs` rows (draft, sent, skipped), its drafts wait for a person when its step approves each, and its cost goes
  through the AI ledger (purpose `ai_agent`) and the client's usage (`ai_agent`), rebilled at the AI markup.
- Options: (A) a new "agent" table shared across clients (a schema change, two sources of truth); (B) a hub that reads
  every client's agent automations and acts through the existing per client functions; (C) only a link list. Picked B:
  no migration, every existing rule stays exactly where it is.

## Design

1. **Agents in the main navigation.** The agency top bar (no client chosen) gains **Agents** (`/agency/agents-hub`,
   endpoint `agency_agents_hub`), shown while `GAMBIT_AI_AGENTS` is on and the member may read messages.
   - Ruling: with a client chosen the top bar stays Home, Set up, Leads, More (at most 5 items on phones); the client's
     own AI agents page stays under Set up. Agents sits beside Today and Leads.
   - Ruling: the old "Agents" page (`/agency/agents`, outside agents with allowed actions) keeps its route and becomes
     "Outside agents" in More, so the two meanings stop sharing a word.
2. **The hub page** (every client the member can see):
   - A row per agent: its name, its business, on or off, approve each or sends by itself, this week's drafts waiting,
     sent and skipped; Turn off (existing `agents.turn_off`, with its count notice) or Turn on (existing op).
   - **Okay to send?**: every waiting agent draft across clients, newest first, each with Send and Skip (existing
     `send_draft` and `skip_draft`, so consent, STOP and quiet hours all apply). At most 10 shown, then "See all" per
     business.
   - **This week's cost** per business: the client usage rows for `ai_agent` (what Solwise recorded, no estimate).
     - Ruling: cost is per business, not per agent, because usage is recorded per business (evidence or nothing: no
       split by guess).
   - **Make an agent**: pick a job (the six cards are the templates), its words, text or email, approve each (default on),
     and tick one or more businesses; one press makes one agent per ticked business (existing `make_agent`).
     - Ruling: approve each is ticked by default; an agent that sends by itself starts off (existing rule).
   - **Templates**: the six job cards, plus the Outreach research agent shown as a card that opens Leads (it is not an
     automation; it works on the agency's own leads, never on a client's customers).
3. **The agent page** (`/agency/agents-hub/<client_id>/<workflow_id>`): what it does (its job card), its prompt, its rules
   (channel, approve each, trigger, quiet hours line), its last 20 runs with their status, its drafts waiting, Turn off or
   Turn on, and a link to change it in the client's automation page.

## Rules kept (none weakened)

Approve each by default; `turn_off` stops runs and cancels waiting messages; every call through the AI ledger and
client usage (rebilled); `GAMBIT_AI_AGENTS` gates every page and op; sends only through `send_draft` (no new sending
path); a member sees only the clients they may see; staff without `workflow.manage` see rows and drafts but no Make or
Turn off (the existing permission checks decide).

## Tests

Hub lists agents of two clients and not a hidden client's; Turn off from the hub stops runs; drafts from two clients
show and Send works through `send_draft`; Make an agent for two ticked clients makes two automations; staff see no
Make; the page is 404 while `GAMBIT_AI_AGENTS` is off; the top bar shows Agents only when on; the agent page shows its
prompt and runs; at most 5 main choices.

## Built (2026-11-26) and review

- Ruling: the old outside agents page already reads "Agents for other apps" in More, so no rename was needed.
- Ruling: cost is this month's (usage is recorded by month), shown only to members who may see usage (`messaging.setup`).
- Ruling: the Agents item shows only while messaging and AI agents are both on.
- Review (one, Opus): 0 Critical, 1 Important, 9 Minor. Fixed with tests: I1 staff see no cost and cannot Make;
  M3 a double press makes one agent; M4 a refusal names the business; M6 Turn off on the agent page returns there;
  M8 the hub back link only while agents are on. Deferred (named for the owner): M2 the hub reads each business
  separately (fine for tens of businesses, slow for hundreds); M5 the agent page lists no drafts itself; M7 the
  template description is matched by name; M9 many primary Send buttons when many drafts wait; M10 more staff tests.
