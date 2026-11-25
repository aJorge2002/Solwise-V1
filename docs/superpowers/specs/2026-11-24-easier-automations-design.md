# Easier automations (2026-11-24, overnight build)

Owner (2026-11-23 night): "design and set EVERYTHING up. one go... do not stop to ask questions." Asked earlier: can
automations be made easier; Solwise should be report checker + GHL + Explee/HeyCatch + N8N in one. Every call below
was made by Claude for the owner; each is a `Ruling:` line in `.superpowers/sdd/2026-11-24-easier-automations/progress.md`.

## What is there today
`automations/workflows.py` (8 triggers, 9 step types, 7 ready-made automations), `automations/engine.py` (runs steps,
sends through messaging with consent and quiet hours), pages `/agency/c/<id>/automations` and `/automations/<wf>`.
The owner can only add a ready-made automation and edit its message text: no building from scratch, no reordering,
no changing waits, tags or stages, no ready-made automation for a missed call.

## What gets built (in this order; each part ships on its own with its tests)

### A. A real builder (no new tables)
- "Build your own": name and trigger (with the form or stage it watches) create an automation that starts **off**.
- On the automation page every step can be changed (all fields), moved up or down, removed (never the last one), and a
  step of any kind can be added at the end with a sensible starting text. The trigger can be changed too.
- Automations made from scratch or by Sol start off; ready-made ones keep starting on (as today).

### B. "Describe it and Sol builds it"
- One box on the Automations page: "Tell Sol what should happen". Claude turns the sentence into a name, a trigger and
  steps, using only the trigger and step kinds Solwise has (strict JSON schema). The result goes through the same
  `_clean_steps` checks, is saved **off**, and opens on its page with "Sol built this. Check it, then turn it on."
- Tags named by Sol that the client does not have are created; stages and forms must already exist (else a plain
  message says which). Uses `ANTHROPIC_API_KEY` and `GAMBIT_AUTOMATION_CLAUDE_MODEL` (default: the Outreach Claude model).
  Not set up: the box says Sol is not set up on this server. 20 builds per agency per day.
- The sentence is data, never instructions; the reply text is never shown or logged.

### C. More ready-made automations, grouped
Missed call text back; welcome a new lead (email, then text if quiet); thank you after the job; referral ask after a
won deal; win back old customers (list); no show rebook by email; checkup recall (6 months); seasonal tune up
(6 months). Grouped "Any business", "Home services", "Health and beauty", "Restaurants and shops".

### D. Simple conditions (branching made of stops)
New steps: "Go on only if they have a tag", "Stop if they have a tag", "Stop if they booked" (an appointment made
since the run started). Real if/else branches are left for later: they turn the list into a tree.

### E. Connect other apps (the N8N part)
- Trigger "Another app sends it" (webhook): each such automation has a secret address
  `/hooks/automation/<token>`; a POST with JSON or form fields (email or phone required, names optional) finds or
  makes the contact and starts the run. Token shown once per reset, stored as a hash. Rate limited.
- Step "Send to another app": an https address (no private or local addresses); Solwise POSTs the contact and
  automation as JSON, signed with an HMAC header, from the messaging worker with 3 tries. Queued in a table, never sent
  inside the run's transaction.
- crm.db v8: `workflow_hooks`, `webhook_deliveries`.

### F. Email a list (campaigns)
A "Send an email to a list" page per client: subject, message, tag; it creates a "list" automation with one email step
and starts it for the tag (same consent, unsubscribe and quiet-hour rules). Shows past sends with counts.

### Not tonight (needs the owner or is too large to do safely unattended)
Deploy to solwise.org; Twilio, Retell, the live $1 Stripe check; Outreach follow-up emails (needs Gmail read access
to see replies: a new Google scope); funnels and landing pages; white label and rebilling; true if/else branches.
