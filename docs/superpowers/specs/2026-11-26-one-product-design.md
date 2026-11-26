# One product: from lead to client (design, 2026-11-26, overnight; owner asleep, calls are Ruling lines)

## Goal (owner)

"A better UI connecting Solwise to the agency part." Today a user finds leads in Outreach (workspace frame, left sidebar)
and runs clients in the agency part (the `ui.css` frame, top bar). Nothing carries a won lead across: the user retypes
it. The two frames look like two products.

## Brainstorm (answered from the goal and the code)

- Who: an agency owner who sells a service to local businesses (the owner's own case: AI receptionist for trades).
- The journey: find leads (Outreach) > reach out (email, call, text) > win one > make them a client > set them up
  (Set up) > serve them (Answer, Calendar, Customers, Money, Agents).
- What breaks the journey today: the step from "won" to "client" (retyping), and the jump between frames.
- Options: (A) move every workspace page onto `ui.css` tonight (about 40 templates: too large for one night and the
  financial pages are a separate product for business owners); (B) one frame for the agency journey (Today, Leads,
  Clients, Agents, More) with Outreach moved into it, plus the Won step, the finance tools reachable from More in their
  current frame; (C) only add links. Picked B.

## Design

1. **One navigation for the agency journey.** The agency top bar gains **Leads** (Outreach) next to Today (and
   **Agents** in Stage 5). The workspace sidebar's Outreach and Clients items stay, so nobody loses a path.
   - Ruling: the top bar is `Today, Leads, Agents (stage 5), More` without a client, and `Home, Set up, Leads, More`
     with one; at most 5 items, so the phone bottom bar keeps its 48 px targets.
2. **Outreach moves onto the agency frame.** `/work/outreach` and its run pages render inside `agency/_layout.html`
   (top bar, `ui.css` only) for agency members; people with no agency keep the workspace frame.
   - Ruling: same routes, endpoints, forms and permissions; only the frame and the sheets change. The run page already
     uses `ui-` classes (Stage 1); the Outreach start page is restyled onto `ui-` classes.
3. **Won, make them a client.** Every lead card (and every held prospect) on the run page gets a closed disclosure
   "Won, make them a client" with one confirm button "Yes, make the client". It creates, in the user's agency:
   - a client named after the business, with its website, phone and address (the cited ones on the card);
   - a contact for the person (the brief's owner name, else the business name), with the lead's email and phone;
   - a note on that contact holding the research brief: what they do, rating, the cited signals with their sources,
     and where the email came from;
   - the prospect remembers the client (`details["client_id"]`) and the card shows "Client: open" instead of the button.
   - Ruling: the client starts in phase `free_week` (the first working phase), not `prospect`, because they said yes.
   - Ruling: only members who may `client.create` see it; a second press opens the existing client (no duplicates).
   - Ruling: the contact gets no consent recorded (an opt in is never assumed); messaging rules apply as for any contact.
4. **Explore results.** A business found in Explore (`/research/<id>`, the cited website research page) gets the same
   "Make them a client" step with what Solwise knows (name, website, address).
   - Ruling: if the business research page needs more than a template change, it is left for later and named in the
     morning report.

## Not in this stage

- Moving the financial workspace pages (Overview, Reports, Assistant, Plans, Tasks, Calendar) onto `ui.css`.
- Any change to the client phone app or the public pages.

## Tests

- Top bar items with and without a client include Leads; Outreach pages render in the agency frame for members.
- Won: creates the client, contact and note with the card's cited values; the second press redirects to the same
  client; a member without `client.create` gets 404; another owner's prospect is 404; CSRF and same origin.

## Built (2026-11-26) and review

- Ruling: the "Explore results" half of the Won step is left for later: Explore today is the financial Explore tab and
  the business research pages, neither holds a lead with cited contact details; named in the morning report.
- Ruling: Won reuses the agency's client of the same name instead of making a second one, and a shared inbox (office@,
  info@ and the like) gets no person's name; the owner's name stays in the note with its source.
- Ruling: a run still running on Claude shows the lead page (in the agency frame) before its first brief lands.
- Review (one, Opus): 5 Important, 6 Minor. Fixed with failing tests first (`tests/test_one_product.py` review block):
  I1 Won is one transaction and refusals are notices; I2 double press and name reuse, busy form; I3 the client is kept
  in `Details` (`client_id`, `client_agency_id`) so later rewrites keep it; I4 the stored agency must match and a deleted
  client lets Won run again; I5 running Claude runs use the framed lead page; M6 the note cites phone, address, owner and
  where the email came from; M7 role inboxes get no owner name; M8 any frame trouble falls back to the page's own frame;
  M10 Won only for leads; M11 no nested page column. Deferred: M9 a user who is a client login in the selected agency
  and staff in another sees Leads without the agency frame (rare; the agency switcher fixes it).
