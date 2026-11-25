# Project 1: Agency and client accounts + CRM (design)

Date: 2026-11-22. Status: draft for owner approval. Not built.

## Why

The owner runs an AI consulting agency (5-phase offer: free week, get found and booked, never lose a lead, AI on calls
and chat, monthly retainer). Today the delivery runs on GoHighLevel (GHL). The owner wants Solwise to **replace GHL**
and be the all-in-one hub where people and AI agents do the agency's work. First the agency uses it with its own small
business clients to prove it works; later it is sold to businesses and to other agencies.

Replacing GHL (tiers A and B: CRM, pipeline, forms, booking, chat widget, workflows, texting, email, reviews,
reporting, sub-accounts, inbox, snapshots, payments, proposals, call tracking, client phone app) is split into eight
projects. This is **project 1, the foundation**: every later project stores its data against the agency, client
account and contact defined here.

Order (agreed 2026-11-22): 1 accounts + CRM, 2 email and phone service, 3 reviews, 4 capture (forms, booking, chat
widget), 5 workflows and pipeline, 6 Retell + results reporting, 7 money, 8 client phone app.

## Goals

1. The agency owner can create client accounts (one per business served) and work inside one at a time.
2. Each client account holds that business's contacts (its customers and leads) with tags, notes, custom fields,
   source and per-channel consent.
3. Each client account shows which of the 5 phases it is in, with that phase's checklist.
4. A template copies one setup (tags, custom fields, phase checklist) onto a new client.
5. CSV import and export of contacts.
6. People and AI agents act through one service layer; every change is logged with who did it; risky agent actions
   wait for a person to approve.
7. The data model already has an agency level and roles, so selling to businesses and agencies later needs no data
   migration.

## Non-goals (later projects or later)

- Sending anything (email, text, call): project 2. Nothing in project 1 contacts a client's customers.
- Pipeline and deals: project 5. Forms, booking, chat widget: project 4.
- Running AI agents. Project 1 defines agent identities, permissions, approvals and the log; the thing that runs an
  agent (for example an MCP server so Claude can use Solwise tools, or an in-app agent) is a later project.
- Selling: agency sign-up, agency billing, white-label branding, a team page, client logins. The tables allow them;
  no screens are built.
- Postgres. Moving off SQLite is its own project when selling starts.

## Anti-goals (a failure even if it works)

- One agency or client account can see another's contacts. Not-yours must read exactly like missing (404).
- An agent changes or deletes customer data with no record of what it did, or marks someone opted in without evidence.
- Existing Solwise owner accounts (the live product) see any change, or lose anything.
- Contact details leak outside `crm.db` (logs, AI prompts, analytics, error pages).

## Constraints (from `docs/brain/01 Architecture Rules.md` and the code)

- Python 3.13, Flask, SQLite, stdlib-heavy. **No new dependencies.**
- New store follows the existing pattern (`outreach/store.py`): its own file `crm.db` beside the other databases,
  `GAMBIT_CRM_DB_PATH` overrides, schema in code with `PRAGMA user_version`, additive forward-only migrations in one
  `BEGIN IMMEDIATE`, `secure_delete` on. Add WAL mode and a busy timeout (later projects write from background work).
- Nightly backup already copies every SQLite file in the data folder (`gambit/backup.py`), so `crm.db` is covered.
- **Schema changes need owner approval**: approving this document approves the schema below.
- **Contact details exception.** Solwise's rule so far is that only `outreach.db` stores contact details. `crm.db`
  becomes the second owner-approved exception: it stores the client's customers' names, emails and phones. They never
  leave `crm.db` except through the owner-pressed CSV export.
- Accounts on = private by default: every new route goes in `PRIVATE_ENDPOINTS`; POSTs need CSRF + same origin;
  responses `no-store`.
- **Runs on the live server (owner decision, 2026-11-22).** The Agency area ships to solwise.org (AWS Lightsail);
  `crm.db` lives in `/srv/solwise/data` and is in the nightly server backup. Agency members are not behind the paywall
  for `/agency*` routes (these are not in `BILLING_ENDPOINTS`). With accounts off (local `python run.py` without
  Supabase) the Agency area is hidden and its routes 404, because every change must record a real person.
- User-click only still holds in project 1: no route or job calls an outside service. (Project 2 will ask to loosen
  this for scheduled sends.)

## Approaches considered

1. **New SQLite `crm.db` inside Solwise behind one service layer (chosen by the owner).** Fits the whole app, no new
   software, fastest to real use. SQLite allows one writer at a time; fine for one agency and dozens of clients. All
   access goes through the service layer, so moving to Postgres later rewrites one module.
2. **Postgres on Supabase from day one.** Ready for many agencies, many writers and row-level walls, but a new driver,
   a second database system, a test database and a network hop per request, for scale not needed while proving it out.
3. **Dropped: build on an open-source CRM (Twenty, EspoCRM).** A second app in another language; against "source
   everything from Solwise"; agent permissions would live in someone else's system.

## Design

### Who is who

- **Agency**: the top level. `kind` is `agency` or `business` (a business that buys Solwise directly later is an
  agency of kind `business` with one client account). There is one agency at first: the owner's.
- **Member**: a signed-in Solwise user (Supabase `AuthUser.id`) with a role in one agency:
  - `owner`: everything, including agency settings, members, deleting a client account, exports.
  - `admin`: everything except removing or demoting the owner.
  - `staff`: works inside client accounts (contacts, tags, notes, fields, checklist); cannot delete client accounts,
    cannot export, cannot permanently delete contacts.
  - `client` (reserved, no screens): a client business's own login, scoped to its one client account. Project 8.
- **Agent**: an AI agent registered under an agency: name, purpose, allowed actions (a list from the action catalog
  below), status `active` / `paused`, who created it. Agents never get `owner`/`admin` powers.
- **Actor**: every service call carries one: `user:<auth id>` or `agent:<agent id>`. Pages pass the signed-in user.

The Agency area appears only for users who are members of an agency. Members are created with an admin command, like
billing codes: `python -m gambit.crm.admin new-agency --name "..." --owner-email ...` (plus `add-member`,
`list`). No sign-up page.

### Data (`crm.db`, version 1)

All ids are integers unless noted; times are UTC text like the other stores. Every row below `agencies` carries
`agency_id` so every query filters by it.

- `agencies(id, name, kind, created_at)`
- `members(id, agency_id, email, user_id, role, created_at, joined_at)`, unique on `(agency_id, email)`.
  *(Builder-check call)* The admin command adds a member by email with `user_id` empty; on that person's next sign-in
  with a confirmed email that matches, `user_id` is filled in and `joined_at` set. No Supabase lookup.
- `member_clients(member_id, client_id)` and `agent_clients(agent_id, client_id)`: *(builder-check call)* limit a
  staff member or agent to some client accounts. No rows = every client in the agency. No screen in project 1 (admin
  command only); the table exists now so selling to agencies needs no migration. Owner/admin always see every client.
- `client_accounts(id, agency_id, name, website, phone, address, timezone, phase, phase_started_at, created_at,
  updated_at, archived_at)`. *(Builder-check call)* `phase` is one of the five working phases `free_week`,
  `get_found`, `never_lose`, `ai_calls_chat`, `retainer`, or a holding state `prospect`, `paused`, `ended`.
- `checklist_items(id, agency_id, client_id, phase, position, title, tool, done_at, done_by)`: the phase checklist;
  `phase` is one of the five working phases. A client in a holding state shows the whole checklist grouped by phase.
- `contacts(id, agency_id, client_id, first_name, last_name, company, email, phone, source, created_by, created_at,
  updated_at, archived_at)`. Email stored lowercased and trimmed; phone stored as `+1XXXXXXXXXX` when it is a valid
  US/Canada number, otherwise as typed with `phone_ok = 0`. Unique per client on email (when present) and on phone
  (when valid).
- `tags(id, agency_id, client_id, name, color)`, unique per client on lowercased name;
  `contact_tags(contact_id, tag_id)`.
- `custom_fields(id, agency_id, client_id, key, label, type, choices, position)`; type is `text`, `number`, `date`,
  `choice`, `yes_no`. `field_values(contact_id, field_id, value)`, value checked against the type on write.
- `notes(id, agency_id, client_id, contact_id, body, actor, created_at)`.
- `consents(id, agency_id, client_id, contact_id, channel, status, source, evidence, actor, recorded_at)`:
  **append-only history**; channel `email`, `sms`, `call`; status `opted_in`, `opted_out`, `unknown`. The current
  consent is the latest row per channel. No row = `unknown`.
- `templates(id, agency_id, name, body, created_at, updated_at)`: body is JSON with tags, custom fields and
  checklist items. Later projects add forms and workflows to the same JSON.
- `agents(id, agency_id, name, purpose, allowed_actions, status, created_by, created_at)`.
- `activity(id, agency_id, client_id, batch_id, actor, action, target_type, target_id, summary, changes,
  created_at)`: append-only; `changes` holds before/after for edits. *(Builder-check call)* One row per record
  touched; a bulk change or import shares one `batch_id` and the log page shows a batch as one collapsible line. So a
  contact's history is a lookup on `(target_type, target_id)`, and permanent delete blanks `changes` and `summary` on
  that contact's rows only. Indexed on `(agency_id, created_at)`, `(target_type, target_id)` and `batch_id`.
- `approvals(id, agency_id, client_id, actor, action, payload, status, decided_by, decided_at, created_at)`; status
  `pending`, `approved`, `rejected`, `expired` (after 7 days).

### The service layer (`src/gambit/crm/`)

One module of plain functions over a store, no Flask, so pages, the admin command, tests and future agents all use the
same code. Every function takes `(actor, agency_id, ...)`, checks the actor may do that action in that agency (and that
client account), does it, and writes one `activity` row in the same transaction. A refused or not-found request raises
the same "not found" error.

**Action catalog** (the names agents are allowed by): `client.create`, `client.update`, `client.set_phase`,
`client.archive`, `client.delete`, `checklist.update`, `contact.create`, `contact.update`, `contact.archive`,
`contact.delete`, `contact.bulk_update`, `contact.import`, `contact.export`, `tag.*`, `field.*`, `note.create`,
`consent.record`, `template.create`, `template.apply`.

**Role matrix** *(builder-check call)*. Owner: everything. Admin: everything except changing or removing the owner.
Staff (within the clients they can see): `client.update`, `client.set_phase`, `checklist.update`, `contact.create`,
`contact.update`, `contact.archive`, `contact.bulk_update`, `contact.import`, `tag.*`, `field.*`, `note.create`,
`consent.record`, `template.apply`; they read the activity log for their clients. Staff may not: `client.create`,
`client.archive`, `client.delete`, `contact.delete`, `contact.export`, `template.create`, manage members or agents,
or decide approvals. Only owner and admin approve or reject agent requests.

**Agent rules:**
- An agent may only call actions on its allowed list, and never `client.delete`, `contact.delete` or `contact.export`.
- These go to `approvals` instead of running, and run when a member approves: `contact.import`; any bulk change
  touching more than 25 contacts; `consent.record` with status `opted_in` (must include evidence text);
  `client.archive`.
- `consent.record` with `opted_out` runs at once (the safe direction).
- A paused agent's calls are refused and logged.
- *(Builder-check call)* Nothing outside Solwise can act as an agent in project 1: there are no agent keys or tokens
  yet (they come with the project that runs agents). To try it out, the admin command has
  `act-as-agent <agent> <action> <json>`, which calls the service layer as that agent; the Success check uses it.

### Pages (all under `/agency`, private, Agency area only)

- `/agency`: client accounts list: name, phase, days in phase, open checklist items, contact count; "New client".
- `/agency/clients/new`: name, website, phone, address, time zone, starting phase, optional template.
- `/agency/c/<client_id>`: overview: details (editable), phase with a change control, that phase's checklist.
- `/agency/c/<client_id>/contacts`: list, search (name, email, phone, company), filter by tag and consent, 50 per page,
  select-many for tag add/remove and archive.
- `/agency/c/<client_id>/contacts/<contact_id>`: details, tags, custom fields, consent per channel with its history,
  notes, this contact's activity.
- `/agency/c/<client_id>/import`: upload CSV, map columns, preview (new / matches existing / problems), confirm.
  Max 10,000 rows. Matching on email then phone; a match updates empty fields only unless "overwrite" is ticked.
  Imported consent is `unknown` unless a mapped column says otherwise and the person ticks that they have that
  consent, recorded with source `import` and the file name as evidence.
- `/agency/c/<client_id>/export`: CSV of contacts (owner/admin only), logged.
- `/agency/c/<client_id>/settings`: tags and custom fields.
- `/agency/templates`: list, create from a client account, edit, apply to a client (applying adds what is missing,
  never removes; applying twice changes nothing).
- `/agency/activity`: the log, filter by client, actor, action.
- `/agency/approvals`: pending agent requests with what would change; approve / reject.
- `/agency/agents`: register, edit allowed actions, pause.

Sidebar: a new "Agency" item (only for members) and a client switcher at the top of the Agency area that remembers the
last client per user. Follows the current look and the "less text, more direction" rule.

### The 5-phase checklist

The default template **"AI consulting (5 phases)"** is seeded per agency on creation from the owner's board: Free week
(AI receptionist on missed calls, call summaries by email, review request email blast, Google profile cleanup, Day-7
results report), Get found and booked (website and service pages, quote request form, online booking calendar, local
SEO basics), Never lose a lead (CRM pipeline, instant form auto-reply, missed-call text-back, quote follow-up,
appointment reminders, review request after every job), AI on calls and chat (AI receptionist permanent, AI chat on the
website, AI connected to the CRM, staff training video), Monthly retainer (hosting kept running, fix broken workflows,
update AI answers, monthly results report, one improvement a month). Each item keeps its tool name ("Retell AI",
"Netlify"); items currently naming GoHighLevel are renamed to Solwise as later projects ship them.

### Deleting and leaving

- A contact archive hides it; permanent delete (owner/admin, never agents) removes the contact, its tags, values,
  notes and consents, and blanks its details in the activity log.
- Deleting a client account (owner only, typed confirmation) does the same for all its contacts.
- *(Builder-check call)* Agency data belongs to the agency, not to one person. The existing "delete my data" button
  (`POST /account/delete-data`, `extra_owner_deletes`) does **not** touch `crm.db`. Removing a member is an admin
  command; removing the last owner is refused. Closing a whole agency is out of scope for project 1.

## Testing

pytest only, synthetic data, temp `crm.db` (never the real data folder). Must cover: another agency's client and
contact read as 404 on every route and service call; the role matrix (owner/admin/staff/agent) for every catalog
action; agent approvals (queued, approved runs, rejected does not, expiry); consent history (latest wins, agent
opt-in queued, opt-out immediate); import matching and the 10,000 cap; template apply is additive and idempotent; every
change writes exactly one activity row; permanent delete leaves no contact details anywhere in `crm.db`; existing owner
pages unchanged for a user with no agency.

## Success

The owner creates the agency, adds their first real clients, imports each client's customer list, tags and notes
contacts, moves clients through phases with the checklist, copies the 5-phase template onto a new client, and sees an
agent's change in the log and an agent's bulk change waiting in Approvals.

## Left to the builder

Exact module and template file split; page layout within the existing design system; CSV column-mapping UI details;
search implementation (LIKE is fine; FTS5 only if needed); index choices; admin command wording; how the switcher
remembers the last client.
