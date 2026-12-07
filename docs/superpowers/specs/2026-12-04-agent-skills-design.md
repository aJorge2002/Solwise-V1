# Agent skills: sort, move the deal, hand over, and keep the conversation going (2026-12-04)

Owner, in this conversation: asked for recommendations on agent "skills", then chose: sort and tag, move the deal and
hand to a person; agents **react to replies**; agents **sort and write back**; a sales approach drawn from the useful
parts of Straight Line selling (market research done, guide below); **honest when asked** about being automated; build
approach **A** (the agent keeps the conversation it started). Everything else marked "Call:" is Claude's, open to the
owner's correction.

Builds on `docs/superpowers/specs/2026-11-24-agents-design.md` (agents are automations with an AI step) and
`src/gambit/automations/agents.py`.

## Why
- Today an agent writes one message at a set moment and never hears the answer. Most home service jobs close through
  follow up, not the first contact (only about a third close on the spot), so the value is in the replies.
- Agencies want the pipeline kept current without anyone doing it by hand: who is interested, who said no, whose deal
  moved.
- Competitors' AI (GoHighLevel Conversation AI) is said to be good at booking but weak at objections, with a hand off to
  people bolted on. Solwise wins with an agent that answers the real worry, knows when to stop, and hands over cleanly.
- "Send by itself" agents only sell if they are safe: they must know when to stop and when a person should take over.

## Goals
1. When a customer replies (text, email or website chat) to a conversation an agent started, the same agent reads the
   reply and, in **one** Claude call: writes back, labels the customer, moves the deal, or hands over to a person.
2. Every choice Claude makes is from a fixed list and is checked by code before it happens.
3. The agent writes in the sales style below: one goal per message, the real worry answered, short, honest.
4. A customer never gets two answers to the same message (agent and Sol never both answer).
5. Everything an agent did is visible: on the conversation, in activity, and on the agent's page.

## Non-goals
- Agents that pick their own tools in a loop; booking or cancelling appointments; payments; voice.
- Marking a deal **Won** (a "sounds good" text is not a signed job, and Won feeds Money).
- Starting other automations from an agent's deal move.
- Agents made or edited from the phone app.
- Changing Sol answers beyond keeping it quiet while an agent holds a conversation.

## Anti-goals (a failure even if it works)
- The customer gets two replies, or the agent keeps writing after a clear no.
- The agent claims to be a person, makes up a deadline, price, discount or promise, or uses guilt or pressure.
- A label or deal move happens that nobody can see or undo.
- Customer words, contact details or message text reach a log, or anything other than the redacted context reaches
  Claude.
- Existing agents change behaviour without anyone switching it on.

## Constraints (from the rules)
- `01 Architecture Rules.md`, AI agents: Claude gets the same redacted context as today, "only to write that one
  message". **This spec widens that to "write the message and choose a label, a deal move and a hand over from fixed
  lists".** The owner approved this on 2026-12-04; it is in `02 Decisions.md` and the rule line.
- Agents never delete, export, manage agents or decide approvals (CRM rule). Nothing here adds any of those.
- Every send goes through the engine's send path (consent, STOP, quiet hours 8 am to 9 pm, readiness), checked when
  queued and when sent.
- No network inside the engine's transaction; Claude is called only by the worker tick (`agents.run_due`).
- Every Claude call through the AI ledger (purpose `ai_agent`) and client usage (`ai_agent`); the 200 a day per client
  cap still applies. Message text is never logged.
- Only while `GAMBIT_AI_AGENTS=on`.

## Approaches considered
- **A. The agent keeps the conversation it started (chosen).** After its message, the agent's run listens for a reply
  for a few days; a reply wakes the same agent with the same instructions. One clear owner per conversation; reuses
  runs, jobs, drafts, approvals and billing. Medium build.
- B. A separate reply agent started by any incoming message. Dropped: a second Sol competing on every text and chat, and
  it would not know which job (quote, lead, no show) the conversation is about.
- C. Give the skills to Sol answers. Dropped: Sol has no email, agencies lose per-agent instructions and billing, and it
  goes against the 2026-11-26 decision that agents are their own thing.

## What gets built

### 1. Listening for replies (the AI step grows two fields)
- AI steps (`ai_text`, `ai_email`) get `replies` (0 to 3) and `listen_days` (1 to 7).
  - **Existing agents keep `replies: 0`** and behave exactly as today (anti-goal: no silent change).
  - **New agents from job cards start with `replies: 3`, `listen_days: 3`.** Call: 3 replies is enough for a question,
    an objection and a close; more and it should be a person. 3 days matches the draft life.
  - The agent form gets one checkbox, "Keep the conversation going (up to 3 replies)", on by default for new agents;
    the builder shows both fields on AI steps.
- After the agent's message is sent (by itself, or a member pressed Send on the draft) and replies are left, the job is
  closed as today and a **listening** job is added for the same run and step (`agent_jobs.status = 'listening'`,
  `listen_until = now + listen_days`, `turn` = replies used so far). The run stays parked on the AI step.
- `listen_until` passes with no reply: the listening job closes as `done` ("no reply") and the run moves on to the next
  step, as an AI step does today.
- Job cards whose steps come after the AI step (none today) still work: the run moves on when listening ends.

### 2. Waking on a reply
- One function, `agents.on_inbound(conn, client_id, contact_id, channel, now)`, called in the same transaction right
  after a customer's message is stored: texts (`messaging/sms.py`), emails (wherever inbound email is stored through
  `MessagingService.record_inbound`) and website chat (`capture/chat.py`). No network.
- If the contact has a listening job for this client: it becomes `queued` with `turn + 1`, `channel_in` = the channel
  they wrote on. Several replies before the worker gets to it are one job (the worker reads the latest 6 messages).
- **One agent per contact at a time.** Call (builder check): when an agent starts listening to a contact, any older
  listening job for that contact and client closes as `done` ("another agent took over") and its run moves on. So a
  reply wakes at most one agent, the newest, and the customer never gets two answers.
- **Website chat does not wake agents.** Call (builder check): Sol keeps answering in chat as today, so a visitor in the
  chat widget is never left waiting days; agents listen to texts and emails only. `on_inbound` is called from the text
  and email paths only.
- If a draft from this agent is still waiting for a member when the customer writes again, that draft is skipped ("they
  wrote again") and a new reply job is queued, so nobody approves an answer to an old message.
- If the incoming text is a STOP word, the existing consent handling runs; the agent's job closes and the run stops
  ("they opted out"). Builder: check `sms.STOP_WORDS` covers the FCC's plain words including "opt out" with a space,
  since `_word` may not join it into OPTOUT.
- If a member wrote to this contact in the last 24 hours, the agent does not answer: it hands over ("a person is
  talking with them"), the same rule Sol answers uses.

### 3. One Claude call per reply, with actions
- The answer schema grows from `{message, subject, skip, reason}` to:
  `{message, subject, skip, reason, label, deal, hand_over, hand_over_reason, no_contact}` with
  - `label`: one of `""`, `"Interested"`, `"Not interested"`, `"Has a question"`, `"Wants a call"`;
  - `deal`: one of `""`, `"next"` (the next open stage after the deal's current one), `"lost"`;
  - `hand_over`: true when a person should take over, with a short reason;
  - `no_contact`: true when the customer clearly asked not to be contacted (in any words).
- Context sent to Claude: today's redacted context, plus "this is reply 2 of 3", the allowed labels, the deal's current
  stage and the name of the next open stage. Nothing new about the customer.
- The first message (turn 0) uses the same schema, so a first message can also label (for example from the form's
  answers) but in practice mostly writes.

### 4. Code checks each action
- **Label:** must be one of the four. The tag is found by name for this client (case does not matter) or created on
  first use. The four agent labels are exclusive: adding one removes the other three from this contact. Call: one
  current state is easier to branch on than a pile of tags.
- **Deal:** uses the run's deal, else the contact's latest open deal in the client's default pipeline (same lookup as
  the `move_stage` step). `next` moves to the next stage by position whose kind is `open`; at the last open stage it does
  nothing. `lost` moves to the pipeline's lost stage. Never Won. No deal: ignored with a note on the run. Like the
  automation's own move step, it starts no other automation.
- **Hand over:** the agent does not write (any message is dropped); the conversation is marked unread, Sol keeps quiet
  there for 24 hours (`ai_reply_quiet`), the listening ends, the run stops ("handed over: reason"), and an activity row
  says "Agent handed this over: reason". Hand over never waits for approval: it is the safe direction.
- **No contact:** the contact is opted out of **both text and email** (consent set to opted out on each, as `sms.py`
  does for STOP words), no message, run stops, activity row. Owner, 2026-12-04: "Yes, as recommended". Why: the FCC
  lets people opt out in any reasonable words, and "stop contacting me" plainly means every channel.
  Recorded with source "agent" on both channels, not "stop" (owner, 2026-12-05: "Yes, team can undo"), so a member
  can opt them back in with evidence if the agent misread them; only a customer's own STOP text needs their START.
- **Not interested:** after this message (a short, kind close is allowed) the run stops listening and ends. The agent
  never writes again after a clear no.
- **Message:** today's checks (`_check`): only `{first_name}`, no removed-detail marks, no links but booking and review,
  length. Plus: texts 1 to 3 sentences is guidance, the 600 character limit is the check.
- **Turn limit:** a reply job at turn 4 (the customer wrote again after the agent's 3rd reply) does not call Claude: it
  hands over ("the agent wrote 3 replies").
- Any action that fails its check is dropped with a note; the rest still happen. A failed message check skips the
  message as today.

### 5. Approve each vs send by itself
- **Send by itself:** message, label and deal move happen together when the job finishes.
- **Approve each:** the draft shows the message and, under it, what the agent will also do ("Label: Not interested ·
  Move deal to Lost"). Send applies all of it; Skip applies none. Call: one decision per draft is clearer than two.
  Hand over and no contact happen at once in both modes (no draft).
- **Skip on a reply draft hands over.** Call (builder check): a member who turns down the agent's answer owns the
  conversation from there; the agent stops listening and the run stops ("a member skipped the agent's reply"). Skip on a
  turn 0 draft (the first message) moves the run on as today.

### 6. Which channel the agent answers on
- On the channel the customer wrote on (text or email) when sending there is allowed; otherwise on the agent's own
  channel; if neither may send, hand over ("could not answer on any channel").

### 7. Sol stays quiet
- `ai_replies.queue_job` adds no Sol **text** job for a conversation whose contact has a listening, queued, working or
  draft agent job. Sol's chat answers are not affected. When listening ends (no reply, hand over, run done), Sol is back
  for texts.

### 8. The sales guide (added to the agent's system prompt, in Solwise's own words)
Written from research (speed and follow up data from ServiceTitan and others, Gong's email and objection data, and the
useful core of Straight Line selling). No text from any book or course is copied.

1. Every message has one goal: the next step for this job (book, reply with a question, approve the quote).
2. Answer what they asked first, in their own words.
3. When they push back, the stated reason is often not the whole reason: name the likely worry and ask one short
   question to find the real one ("Is it the total, or the timing?"). Ask before explaining.
4. People say yes when they are sure of three things: that the service fits what they need, that the business can be
   trusted, and that the people are easy to work with. Build whichever is missing, using only facts the business gave
   (warranty, licence, reviews, how the work is done). Never invent any.
5. After answering, offer the one next step again, gently, once.
6. Short: a text 1 to 3 sentences; an email 50 to 100 words with a subject of 1 to 4 plain words.
7. A clear no is respected: thank them, leave the door open in one line, label Not interested, and stop.
8. Hand over when there is a complaint, a refund, anger, anything legal or about safety, a request for a person,
   bargaining on price beyond what the business said, or anything you are unsure of.
9. Never: made-up deadlines, discounts, prices or promises; guilt or pressure; repeating a pitch they already declined.
10. Never claim to be a person. If asked whether this is a bot or a real person, say plainly it is the business's
    automated assistant and offer a person.

### 9. Honest about being automated
- Prompt rule 10 above. If the website chat widget does not already say replies may be automated, it gets a short
  "Replies may come from an automated assistant" note. (California Bus. & Prof. Code 17941: a bot may not mislead about
  being a bot to make a sale; a clear disclosure is the safe harbor.)

### 10. Where it shows
- Conversation: agent messages as today; labels and deal moves as activity lines ("Agent labelled Not interested",
  "Agent moved the deal to Lost"); hand overs as today's Sol hand over line.
- Agent page list: adds "handed over this month" next to sent and replies.
- Every action writes an activity row with the agent as actor; a member can undo a label or move by hand as today.

### 11. Data (crm.db v17)
- `agent_jobs`: add `turn INTEGER NOT NULL DEFAULT 0`, `listen_until TEXT NOT NULL DEFAULT ''`,
  `channel_in TEXT NOT NULL DEFAULT ''`, `actions TEXT NOT NULL DEFAULT '{}'` (the checked label, deal and hand over,
  shown on drafts and applied on Send); status adds `listening` and `done`.
- No new table. `OPEN` (the statuses that hold a run) gains `listening`, so the sweep and `close_open` treat a listening
  job like an open one.

## Owner decisions (given 2026-12-04, "Yes, as recommended")
1. The AI agents rule is widened to allow choosing a label, a deal move (next open stage or Lost, never Won) and a hand
   over from fixed lists. Recorded in `02 Decisions.md`; `01 Architecture Rules.md` updated.
2. `no_contact`: when a customer asks in their own words not to be contacted, the agent records an opt out from text
   and email.

## Left to the builder
- Exact names of functions and test files; where the inbound email path stores messages.
- How the draft card shows the actions, within the existing draft UI.
- Prompt wording beyond the guide's points, kept within today's token limit.
- Tests: pytest only with the existing fakes (no real Claude, no real data folder): old agents unchanged; listen and
  wake on text, email and chat; draft superseded by a new reply; each action's check; Not interested ends the run;
  hand over keeps Sol quiet; turn limit; STOP and no contact; no Won ever; no triggers fired by a move.

## Sources (research, 2026-12-04)
ServiceTitan speed to lead and Follow-Ups 101; PipelineOn contractor lead study; ProRemodeler response time study; Gong
sales email statistics and objection handling; summaries of Way of the Wolf (Investor's Podcast, Stormy AI); reviews of
GoHighLevel Conversation AI (AutogenCRM, OneExpand); BCLP and DLA Piper on TCPA opt outs; California Bus. & Prof. Code
17941 and Perkins Coie on it; Fenwick on the FTC and AI chatbots.
