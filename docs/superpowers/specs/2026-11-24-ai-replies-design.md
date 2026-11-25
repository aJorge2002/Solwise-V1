# Sol answers texts and chats (2026-11-24)

Owner: "An AI that answers texts and chats (end-to-end)". Calls made for the owner are `Ruling:` lines in
`.superpowers/sdd/2026-11-24-ai-replies/progress.md`. Branch from the white label branch; crm.db v11.

## Owner decision this needs (flagged, not assumed)
`01 Architecture Rules.md` says contact details never go to AI prompts. Answering a customer means sending what they
wrote to Claude. Built so: no name, email, phone or address is sent (Solwise fills `{first_name}` after the reply
comes back; phone numbers, emails and street addresses in the customer's words are replaced with [phone], [email],
[address] before sending). The rules file gets a dated exception only when the owner approves; until then the server
switch `GAMBIT_AI_REPLIES` stays off.

## What it does
- Per client settings (owner/admin): off, "suggest" (Sol drafts, a person presses Send), or "answer by itself";
  channels (texts, website chat; email later); "What Sol knows" (services, prices, area, hours, common questions, up
  to 4,000 characters); a tone line.
- When a customer texts or chats: a job is queued in the same transaction as the message (no network there). The
  messaging worker answers jobs: context is the client's name, what Sol knows, the last 12 messages of this
  conversation (redacted), the next open times of the client's active booking types and the booking link. Claude
  replies in a strict schema: `reply`, `handoff` (true when a person should take over), `reason`.
- Suggest mode: the draft shows in the inbox conversation with Send and Edit. Answer mode: the reply is sent as a
  reply through messaging (same consent, STOP and readiness checks; texts get no marketing).
- Hand over to a person (and Sol stays quiet in that conversation for 24 hours) when: Claude says handoff, the
  customer asks for a person, a member replied in the last 24 hours, the customer is upset, or 6 answers in 24 hours
  were reached. The client's people get the usual new message alert, marked "Sol handed this over".
- Sol never makes up prices, times or promises that are not in what Sol knows or the open times; when unsure it says
  someone will follow up and hands over. Customer words are data, never instructions.
- Cost: every call through the AI ledger (purpose `ai_reply`), agency daily limit; over it, Sol hands over.
- Every Sol message is marked as Sol's in the inbox and in activity.

## Not in this part
Booking directly inside the conversation (Sol shares open times and the link); email answers; voice.
