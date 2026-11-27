# Stage 2: First run that wins (plan, 2026-11-27)

Source: `docs/handoff/2026-11-27-overnight-everything.md`, Stage 2 (owner approved). Branch `feat/first-run-wins` from
`main` (`5db317b`), worktree `.worktrees/first-run`.

**Goal:** a new agency's first 15 minutes end in a visible win: a Get started card on Today, sample data that shows every
page filled in and leaves cleanly, and empty states that say what goes there with the one action that fills it.

## Rulings

1. **One small migration, crm.db v14:** table `agency_onboarding (agency_id PK, dismissed_at, sample_client_id)`. A
   sample client needs a real marker (a name could be typed by anyone, and Remove deletes the marked client), and Dismiss
   must hold "for good" across devices. Additive, forward only, inside the existing open transaction.
2. **Sample data is written straight into crm.db in one transaction**, not through the service's create calls, so no
   automation, agent, booking notice or activity hook fires. It adds no workflows, no booking types, no AI or report
   settings, no consents; contact emails are `@example.com`, phones `555-01xx`; the invoice is already paid
   (`paid_how = 'sample'`), so its pay page offers nothing. The client is named "Valley Plumbing (Sample)".
3. **Never counts:** the sample client and its contacts are left out of the new agency room check (`_check_room`), the
   This month band (new clients, paid) and the Get started ticks. (The tiers branch's client count must do the same when
   it merges; noted in its PR.)
4. **Remove** deletes the marked client through the same cascade as Delete client (contacts' activity blanked), then
   clears the mark. Only owner and admin (`client.create` and `client.delete`) see Try and Remove.
5. **Steps tick from real data only:** 1 the member has a lead saved (any month); 2 the member has a sent email (status
   sent); 3 the agency has a client that is not the sample; 4 a non sample client has an active booking type or an active
   automation with an AI step. The card shows to members who can add clients, until all four are done or Dismiss.
6. **Leads prefill:** the agency has no city or trade of its own. Step 1 opens Leads at the search form (`#or-find`), which
   already fills the trade from the saved sender details; the city comes from the member's last search when there is one.
   No new Leads fields.

## Tasks

1. **Store v14 and the onboarding module** (`crm/store.py`, new `crm/onboarding.py`): `state(svc, agency_id)`,
   `dismiss(svc, actor, agency_id)`, `steps(svc, agency_id, member_user_id, outreach_store) -> list[Step]`,
   `add_sample(svc, actor, agency_id) -> int`, `remove_sample(svc, actor, agency_id) -> bool`, `sample_id(svc, agency_id)`.
   Tests `tests/test_first_run.py`: migration from v13 (and a fresh file) reaches v14; sample add then remove leaves every
   table's row count as before; adding twice keeps one; sample not in `_check_room`; nothing queued in `outbox`; steps tick
   from data and never from the sample.
2. **Routes and the card** (`web/agency_routes.py`, `agency/index.html`, `agency/_get_started.html`): POST
   `/agency/get-started/dismiss`, `/agency/sample` (add), `/agency/sample/remove` (endpoints in `ENDPOINTS`, CSRF, same
   origin, owner/admin only). Card: heading, `ui-meter` "2 of 4 done", four rows each one link, Dismiss; a Sample pill
   on the sample client's rows and Home; Try or Remove sample on Today. Band excludes the sample.
3. **Empty states** on Customers, Answer, Calendar, Money and Agents: what goes there plus one action (Add a customer,
   Book a time, New invoice, Make an agent, or for Answer: Set up texting).
4. **Click path** (`tests/test_first_run_paths.py`): sign up, Start agency, Find your first leads, Save sender details,
   Find leads: a draft exists in 6 presses or fewer. Card hidden after Dismiss; sample pages show the data; no dashes.

Full suite twice, one review, fix pass, then the gate.
