# Solwise UI revamp, phase 1: brainstorm (read only)

Date: 2026-11-24. Branch `feat/white-label`. Nothing in `src/` or `tests/` was changed. No spec, plan or code yet: the owner picks a direction first.

Ledger: [progress.md](progress.md). Mockups: [mockups/index.html](mockups/index.html). Screenshots of today: [screens/before/](screens/before/). Screenshots of the mockups: [screens/mockups/](screens/mockups/).

## How the audit was done

- **Sign in.** The local server signs in through Supabase with the owner's password, which this session does not have, and starting it would open (and possibly upgrade) the real `%LOCALAPPDATA%\Gambit\crm.db`. So every page was rendered **in pytest with the repo's own fakes** instead (fake auth, demo messaging, fake Stripe), using `tests/test_agency_web.AgencyEnv` and the `tests/conftest.py` guard that refuses the real data folder. The harness is [capture/test_capture_before.py](capture/test_capture_before.py). It lives outside `tests/`, so it is not part of the suite.
- **Demo data.** Agency "Bright Agency" (owner signed in), clients "Valley Plumbing" and "Sunny Dental", 3 contacts, 2 email conversations, one bookable person with a "Repair" type and one booking, a quote form, chat on, one invoice sent, one resale plan, one job card agent, one API agent, one deal. `GAMBIT_AI_AGENTS=on` and `GAMBIT_AI_REPLIES=on` were set, so every menu link shows. 54 pages were rendered (2 more were redirects). Metrics per page are in [capture/pages.json](capture/pages.json).
- **Screenshots.** I used the Chrome already installed (headless, [capture/shoot.ps1](capture/shoot.ps1)). No dependency was added. Each page has a desktop shot (1280 wide) and a phone shot (390 wide), 108 in all, named `<page>-desktop.png` and `<page>-phone.png`. **Caveat:** headless Chrome will not make a window narrower than about 500 px, so the phone shots show a 500 px layout cropped to 390. That crop is why the right edge is cut off in them. The real phone layout may wrap a little more.
- **Not rendered** (need a state the demo cannot make cheaply): `start.html` (a new user with no agency), `not_available.html` (a suspended agency), `unmatched_email.html` (a stray inbound email). I described them from the templates.

## Counts

- Templates in `src/gambit/web/templates/agency/`: **45** (43 pages and 2 partials, `_layout.html` and `_booking_type_fields.html`). In `templates/app/`: **5** (`_layout`, `home`, `conversation`, `jobs`, `pick`).
- Stylesheets in `src/gambit/web/static/`: **23** (`agency, app, apple, billing, capture, dashboard, files, financials, gambit, guided, home, landing, onboarding, outreach, phone_app, plans_board, plan_builder, product, public, public_theme, sol, workspace, work_map`). Agency pages load `app.css`, `product.css`, `workspace.css` and `agency.css`. The phone app loads `capture.css` and `phone_app.css`. An inline SVG icon set already exists in `_icons.html` and `_icons_app.html`.
- Dashes in page copy: **0 hits** on all 54 rendered pages. The no dashes rule already holds.

## Verified problems

| Suspected problem | Verdict | Evidence |
|---|---|---|
| The client menu has about 20 links | **Confirmed: 21** for an owner or admin with messaging, booking and money on: Overview, Contacts, Import, Tags and fields, Inbox, Calls, Results, Billing, Pipeline, Automations, Email a list, Account templates, Appointments, Booking, Forms, Chat, Messaging, AI agents, Sol answers, Usage, All clients. Staff see 10. | `agency/_layout.html`; `menu_links` = 21 on every client page in `pages.json` |
| There is a second menu too | **Confirmed (new finding).** The workspace sidebar adds 12 more links (Overview, Explore, Reports, Clients, Assistant, Plans, Tasks, Calendar, Outreach, Help, Account and the brand link) and a client picker. A client page shows **33 links before any page content**. The agency level menu has 12 links (Clients, Templates, Activity, Account templates, Brand, Approvals, Agents, Usage, Health, Money, Plans, Rebilling). | `base.html`; `sidebar_links` = 12 |
| Setup pages sit next to daily pages | **Confirmed.** Booking, Forms, Chat, Messaging, Sol answers, AI agents and Account templates share one row with Inbox, Appointments and Contacts, and no visual group separates them. | `agency_client-desktop.png` |
| Pages explain with paragraphs | **Partly confirmed.** Setup and agency pages do: AI agents has 111 words in paragraphs, Rebilling 96, Account templates 79, Brand 71, Plans 69, Automation 68, Automations 65, Messaging 63. The daily pages do not: Inbox, Contacts, Appointments and Calls have 0. | `paragraph_words` in `pages.json` |
| Many similar buttons | **Confirmed on key pages.** The client Overview has 8 buttons in 8 forms (Move, Add, Save, Apply, Save, Archive client, Give access, Delete), with two that say Save. Automations has 17 buttons. Booking setup has 65 fields. The new invoice form has 29 fields. | `page_buttons`, `fields` |
| The next step is rarely obvious | **Confirmed.** After sign in a member lands on `/workspace` ("See what your numbers are telling you"), the analyst product, not agency work. The client Overview shows a sales phase checklist (Free week, Get found and booked...) and a details form. It has no unread count, no today's appointments, no money owed and no setup status. | `workspace_home-desktop.png`, `agency_client-desktop.png` |
| Hard to use with one thumb | **Confirmed.** On a phone the 21 client links wrap into 6 rows above the content, the client picker runs off the screen, and the left menu sits behind a menu button. | `agency_inbox-phone.png` |
| Phone app can approve drafts | **Refuted: the feature is missing.** The phone app has 2 tabs (Inbox, Jobs). Sol's suggestions and agent drafts appear only on the agency conversation and AI agents pages, which a client login cannot open. | `app/*.html`, `test_client_app.py` |
| No place shows what setup is left | **Confirmed.** Setup state is spread over Messaging (6 numbered steps), Booking, Forms, Chat, Sol answers, AI agents and the agency's Brand page. | templates |
| Who needs an answer across clients | **Confirmed missing.** The only cross client signal is one dot on the sidebar's Clients link. The clients list shows open checklist items, not unread messages. | `index.html`, `base.html` |

## Inventory

Counts come from the rendered demo pages. "Menu" is the number of links in the agency menu; the 12 sidebar links come on top. "Page choices" is links plus buttons inside the page body. "Who" comes from the menu rules in `_layout.html` and the role table in `crm/access.py` (owner, admin, staff, client); the service layer is the real check. Kind: **daily** (used most days), **weekly**, **setup** (done once per client), **rare**.

### Agency pages (`templates/agency/`, 45 files)

| Template | Route | Endpoint | Who | Menu | Page choices (links + buttons) | Fields | Words in paragraphs | Kind |
|---|---|---|---|---|---|---|---|---|
| index.html | /agency | agency | staff and up | 12 | 4 + 0 | 0 | 2 | daily |
| start.html | /agency (no agency yet) + POST /agency/start | agency, agency_start | signed in, no agency, sign up open | none | not rendered (1 form) | 1 | n/a | once |
| client_new.html | /agency/clients/new | agency_client_new | owner, admin | 12 | 0 + 1 | 8 | 13 | rare |
| client.html | /agency/c/&lt;id&gt; (+ POST phase, checklist, archive, delete) | agency_client (+ agency_client_phase, agency_checklist_item, agency_checklist_add, agency_client_archive, agency_client_delete) | staff and up; archive and delete owner, admin | 21 | 0 + 8 | 13 | 41 | daily entry |
| contacts.html | /agency/c/&lt;id&gt;/contacts (+ POST contacts/new, export) | agency_contacts (+ agency_contact_new, agency_export) | staff and up; export owner, admin | 21 | 3 + 4 | 15 | 0 | daily |
| contact.html | /agency/c/&lt;id&gt;/contacts/&lt;id&gt; (+ note, consent, archive, delete) | agency_contact (+ agency_contact_note, agency_contact_consent, agency_contact_archive, agency_contact_delete) | staff and up; delete owner, admin | 21 | 2 + 6 | 13 | 6 | daily |
| import.html | /agency/c/&lt;id&gt;/import (+ import/confirm) | agency_import (+ agency_import_confirm) | staff and up | 21 | 0 + 1 | 1 | 10 | rare |
| settings.html | /agency/c/&lt;id&gt;/settings | agency_settings | staff and up | 21 | 0 + 3 | 4 | 0 | setup |
| inbox.html | /agency/c/&lt;id&gt;/inbox | agency_inbox | staff and up, messaging on | 21 | 2 + 1 | 2 | 0 | daily |
| conversation.html | /agency/c/&lt;id&gt;/inbox/&lt;conv&gt; (+ media, sol/&lt;job&gt;) | agency_conversation (+ agency_message_media, agency_sol_suggestion) | staff and up | 21 | 1 + 1 (+2 per Sol or agent draft) | 2 | 15 | daily |
| calls.html | /agency/c/&lt;id&gt;/calls (+ recording) | agency_calls (+ agency_call_recording) | staff and up, messaging on | 21 | 0 + 1 | 1 | 0 | daily |
| report.html | /agency/c/&lt;id&gt;/report | agency_report | staff and up; settings owner, admin | 21 | 3 + 3 | 5 | 5 | weekly |
| billing.html | /agency/c/&lt;id&gt;/billing | agency_billing | owner, admin, money on | 21 | 1 + 2 | 29 | 0 | weekly |
| invoice.html | /agency/c/&lt;id&gt;/billing/invoices/&lt;id&gt; | agency_invoice | owner, admin | 21 | 0 + 3 | 1 | 9 | weekly |
| pipeline.html | /agency/c/&lt;id&gt;/pipeline | agency_pipeline | staff and up | 21 | 1 + 3 | 5 | 0 | weekly |
| automations.html | /agency/c/&lt;id&gt;/automations | agency_automations | owner, admin | 21 | 2 + 17 | 6 | 65 | setup |
| automation.html | /agency/c/&lt;id&gt;/automations/&lt;id&gt; | agency_automation | owner, admin (manage) | 21 | 0 + 5 | 7 | 68 | setup |
| email_list.html | /agency/c/&lt;id&gt;/email-list | agency_email_list | owner, admin | 21 | 0 + 1 | 3 | 25 | rare |
| account_template.html | /agency/c/&lt;id&gt;/account-template | agency_client_account_template | owner, admin | 21 | 1 + 2 | 3 | 48 | rare |
| appointments.html | /agency/c/&lt;id&gt;/appointments | agency_appointments | staff and up, booking on | 21 | 3 + 0 | 0 | 0 | daily |
| appointment.html | /agency/c/&lt;id&gt;/appointments/&lt;id&gt; | agency_appointment | staff and up | 21 | 2 + 3 | 0 | 13 | daily |
| booking.html + _booking_type_fields.html | /agency/c/&lt;id&gt;/booking | agency_booking | owner, admin (capture.setup) | 21 | 3 + 5 | 65 | 42 | setup |
| forms.html | /agency/c/&lt;id&gt;/forms | agency_forms | owner, admin | 21 | 2 + 2 | 15 | 14 | setup |
| chat.html | /agency/c/&lt;id&gt;/chat | agency_chat | owner, admin, messaging on | 21 | 0 + 1 | 2 | 33 | setup |
| messaging.html | /agency/c/&lt;id&gt;/messaging | agency_messaging | owner, admin (messaging.setup) | 21 | 0 + 2 | 14 | 63 | setup |
| ai_agents.html | /agency/c/&lt;id&gt;/ai-agents | agency_ai_agents | owner, admin | 21 | 7 + 0 (card form adds 2) | 0 | 111 | setup, and daily for drafts |
| sol_replies.html | /agency/c/&lt;id&gt;/sol-replies | agency_sol_replies | owner, admin | 21 | 0 + 1 | 7 | 36 | setup |
| usage.html (client) | /agency/c/&lt;id&gt;/usage | agency_client_usage | owner, admin | 21 | 0 + 0 | 0 | 12 | rare |
| usage.html (agency) | /agency/usage | agency_usage | owner, admin | 12 | 0 + 0 | 0 | 12 | monthly |
| templates.html | /agency/templates | agency_templates | staff and up (create owner, admin) | 12 | 1 + 1 | 1 | 24 | rare |
| template_edit.html | /agency/templates/&lt;id&gt; | agency_template_edit | owner, admin (template.create) | 12 | 1 + 1 | 8 | 43 | rare |
| activity.html | /agency/activity | agency_activity | staff and up (activity.read) | 12 | 0 + 1 | 3 | 0 | rare |
| approvals.html | /agency/approvals | agency_approvals | owner, admin | 12 | 0 + 0 (rows add 2 each) | 0 | 10 | weekly |
| agents.html | /agency/agents | agency_agents | owner, admin (agent.manage) | 12 | 2 + 2 | 32 | 28 | rare |
| agent_edit.html | /agency/agents/&lt;id&gt; | agency_agent_edit | owner, admin | 12 | 1 + 1 | 30 | 24 | rare |
| account_templates.html | /agency/account-templates | agency_account_templates | owner, admin | 12 | 0 + 5 | 1 | 79 | rare |
| brand.html | /agency/brand | agency_brand | owner, admin (brand.manage) | 12 | 0 + 3 | 7 | 71 | setup |
| health.html | /agency/health | agency_health | owner, admin, messaging on | 12 | 0 + 0 | 0 | 46 | rare |
| unmatched_email.html | /agency/health/unmatched/&lt;id&gt; | agency_unmatched_email | owner, admin | 12 | not rendered | n/a | n/a | rare |
| money.html | /agency/money | agency_money | owner, admin, money on | 12 | 1 + 0 | 0 | 0 | weekly |
| plans.html | /agency/plans | agency_plans | owner, admin | 12 | 0 + 2 | 10 | 69 | rare |
| rebilling.html | /agency/rebilling | agency_rebilling | owner, admin | 12 | 0 + 3 | 10 | 96 | monthly |
| report_abuse.html | /report-abuse | report_abuse | public | none | 1 form | 4 | n/a | rare |
| not_available.html | any /b, /f, /w, /pay, /join page of a suspended agency | (before_request hook) | public | none | not rendered | 0 | n/a | rare |
| _layout.html | (menu and client picker on every agency page) | n/a | n/a | 21 or 12 | picker + Open | n/a | n/a | n/a |

### Phone app (`templates/app/`, 5 files)

| Template | Route | Endpoint | Who | Tabs | Page choices | Kind |
|---|---|---|---|---|---|---|
| _layout.html | every /app page; also /app/manifest.webmanifest | (client_app_manifest) | client login | 2 (Inbox, Jobs) | n/a | n/a |
| pick.html | /app (with 2 or more businesses; with one it redirects to its home) | client_app | client login | 0 | 2 links | rare |
| home.html | /app/c/&lt;id&gt; | client_app_home | client login, own business only | 2 | next 3 jobs + inbox rows | daily |
| conversation.html | /app/c/&lt;id&gt;/inbox/&lt;conv&gt; | client_app_conversation | client login | 2 | Back, Call, a reply form per channel | daily |
| jobs.html | /app/c/&lt;id&gt;/jobs | client_app_jobs | client login | 2 | per job: Call, Confirm, Done, No show | daily |

### Public pages and sign in

| Page | Route | Endpoint | Notes from the render |
|---|---|---|---|
| Home | / | home | Headline "Upload your reports. See where your money goes..." is the analyst product, not the agency product. |
| Sign in / Sign up | /login, /signup | login, signup | One form each. Sign in lands on /workspace (or /app on an agency's own domain). |
| Booking | /b/&lt;slug&gt; then /b/&lt;slug&gt;/&lt;type&gt; | cap_booking, cap_booking_type | With one type, /b redirects to it. Every free time is a radio button. The demo person works 24 hours, so the page had 599 fields; real hours give fewer, but there is still no day picker. |
| Form | /f/&lt;slug&gt;/&lt;form&gt; | cap_form | 3 fields, 1 button. Simple already. |
| Chat | /w/&lt;slug&gt; | cap_chat | 2 forms (send, details). |
| Pay | /pay/&lt;token&gt;, /pay/r/&lt;token&gt; | pay_invoice, pay_retainer | 1 "Pay by card" button; 31 words. |
| Join | /join/&lt;agency&gt;/&lt;plan&gt; | join_plan | 6 fields, 1 button, 43 words. |

## Clicks today, from home

Rules: one click is one press of a link, button, tab or menu button. Typing is free. Home is **/workspace**, where sign in lands. Paths are for an owner with one client open. On a phone, add one press to open the left menu (the client menu links stay visible but wrap into 6 rows).

| # | Task | Exact path today (desktop) | Desktop | Phone |
|---|---|---|---|---|
| 1 | See who needs an answer and answer | Clients (sidebar) › client name › Inbox › person › Send (your own words, or Send under "Sol suggests" or the agent draft). **Repeat for every client**; nothing lists waiting people across clients. Agent drafts are also listed on AI agents. | 5 per client (3 just to see who waits) | 6 |
| 2a | See today's and tomorrow's appointments | Calendar (sidebar, every client) = 1, or Clients › client › Appointments (Coming up) = 3 | 1 to 3 | 2 to 4 |
| 2b | Book one for a customer | Clients › client › Booking (owner, admin only) › the booking page link (new tab) › a time › Book. Staff have no way to book for a customer. | 6 | 7 |
| 3a | Add a customer | Clients › client › Contacts › Add (form at the top) | 4 | 5 |
| 3b | Find a customer | Clients › client › Contacts › Search › name | 5 | 6 |
| 4a | Make an AI agent from a job card | Clients › client › AI agents › Use this › Create | 5 | 6 |
| 4b | Turn it on or off | Clients › client › AI agents › agent name (opens the automation) › Turn off | 5 | 6 |
| 5a | Send an invoice | Clients › client › Billing › New invoice (opens the hidden form) › Create (opens the invoice) › Send | 6 | 7 |
| 5b | See who paid | Clients › client › Billing (Status column) = 3 per client. Clients › Money = 2 shows only what is owed and the monthly total, not who paid. | 3 per client | 4 |
| 6a | Set up a new client | Clients › New client › Add client | 3 | 4 |
| 6b | See what is left | No single list. Messaging › Booking › Forms › Chat › Sol answers › AI agents › All clients › Brand, from the client page. The Overview checklist tracks sales phases instead. | about 11 | about 12 |
| 7 | This month's results | Clients › client › Results (This month by default) = 3. "Paid" is not on the report (Billing, +1). "Reviews" shows review requests sent, not reviews. | 3, plus 1 for paid | 4, plus 1 |
| 8a | Phone app: see new messages | Open the app (/app goes straight to the business home) | 0 | 0 |
| 8b | Approve Sol's and agents' drafts | **Not possible in the app** | n/a | n/a |
| 8c | See today's jobs | The next 3 jobs show on the home; Jobs tab for all | 0 to 1 | 0 to 1 |

Tasks 1, 2b, 3b, 4, 5a and 6b break the 3 click target. Task 8b is missing.

## Directions

Every direction keeps every route, endpoint name and permission, stays server rendered and works without JavaScript, uses no inline script, keeps the agency brand on the phone app and the public pages, and adds no dependency. All three use one design layer: tokens, one shared stylesheet, components (tile, list row, big button, empty state, setup step) and the existing inline SVG icon set. The 23 stylesheets get replaced step by step.

### A. A home for each client: 4 tiles, Needs you, This month, Set up, More (recommended)

[Mockup](mockups/A-tiles-home.html) · [shot](screens/mockups/A-tiles-home-desktop.png)

- **Top bar** (4 choices): client picker, Home, Set up (with "3 left"), More. The workspace sidebar folds into More for agency members.
- **Client home** at the existing `/agency/c/<id>` (`agency_client`): 4 tiles (Answer, Calendar, Customers, Money), each with a count. A **Needs you** list holds at most 5 rows (Sol's replies, agent drafts, missed calls, late invoices), each row with one big button. A **This month** band shows Leads, Booked, Paid and Reviews. A **Set up** meter ends in one "Next" button. Today's Overview content (details, phase, templates, archive, delete, phone app invite) moves to More › This client.
- **Set up**: one checklist page with 7 steps (phone, email, booking, chat, Sol, agents, brand). Each step shows done or left and links to the existing setup page.
- **More**: one drawer in plain groups, holding every other page.
- Pros: the shortest move from today, since routes stay and the home replaces Overview in place; works the same on a computer and a phone; one screen answers "what do I do now".
- Cons: the home needs new summary queries (counts per tile); the More drawer is still long for power users.

### B. One tab bar everywhere

[Mockup](mockups/B-tab-bar.html) · [shot](screens/mockups/B-tab-bar-desktop.png)

- Five tabs on every screen (Today, Inbox, Calendar, Customers, More): a left rail on a computer, a bottom bar on a phone, and the same in the phone app. A "New" button holds New customer, Book a time and New invoice.
- Pros: familiar on phones; the most consistent across agency and app.
- Cons: Money and Set up sit inside More (one level deeper); a rail on a wide screen wastes space; agency level pages (Brand, Plans) feel bolted on.

### C. A "Needs you" feed is home

[Mockup](mockups/C-needs-you-feed.html) · [shot](screens/mockups/C-needs-you-feed-desktop.png)

- Home is one feed across all clients: each card is one thing to do with one big button (Send Sol's reply, Check an agent draft, Remind a late invoice, Finish setup, Confirm a booking). A search box finds or adds customers. The top bar has 3 choices: Needs you, Clients, More.
- Pros: the fewest presses for the most common job, across every client at once.
- Cons: browsing a calendar or money needs Clients › client first; building it means a new aggregator over messages, agents, money, booking and setup; a long feed can bury things.

### Projected clicks from home

| # | Task | Today (desktop / phone) | A | B | C |
|---|---|---|---|---|---|
| 1 | Answer (incl. Sol and agent drafts) | 5 / 6 per client | 2 (Needs you row › Send) | 2 (Today card › Send) | 1 (Send on the card) |
| 2a | Today and tomorrow | 1 to 3 / 2 to 4 | 1 (Calendar tile) | 1 (Calendar tab) | 3 (Clients › client › Calendar) |
| 2b | Book for a customer | 6 / 7 | 3 (Calendar › Book a time › Book) | 3 (New › Book a time › Book) | 3 (Add › Book a time › Book) |
| 3a | Add a customer | 4 / 5 | 3 (Customers › Add › Save) | 3 | 2 (Add › Save) |
| 3b | Find a customer | 5 / 6 | 3 (Customers › Search › name) | 3 | 2 (Search › name) |
| 4a | Agent from a job card | 5 / 6 | 3 (More › AI agents › Start on a card) | 3 | 3 (needs the last client open; else 4) |
| 4b | Agent on or off | 5 / 6 | 3 (More › AI agents › switch on the row) | 3 | 3 (else 4) |
| 5a | Send an invoice | 6 / 7 | 3 (Money › New invoice › Send) | 3 (New › New invoice › Send) | 3 (Add › New invoice › Send) |
| 5b | Who paid | 3 / 4 per client | 1 (Money tile) | 2 (More › Money) | 3 |
| 6a | New client | 3 / 4 | 2 (picker › New client › lands on Set up after Add) | 2 | 3 |
| 6b | What is left | about 11 / 12 | 0 to 1 (Home meter, Set up) | 2 (More › Set up) | 0 to 1 (feed card) |
| 7 | This month | 3 / 4, plus 1 | 0 to 1 (This month band) | 0 to 1 | 2 to 3 |
| 8a | App: new messages | 0 | 0 | 0 | 0 |
| 8b | App: approve drafts | not possible | 1 (Okay to send? › Send) | 1 | 1 |
| 8c | App: today's jobs | 0 to 1 | 0 | 0 | 0 |
| | Most main choices on a screen | 33 links + picker | 4 | 5 | 3 |

Phone counts equal desktop counts in A, B and C, because nothing sits behind a hidden sidebar.

### Where every existing page goes in A (nothing is deleted)

| Today | In A |
|---|---|
| Overview (agency_client) | Becomes Home. Details, sales phase checklist, templates, archive, delete and the phone app invite move to More › This client. |
| Inbox, conversation, Calls | Answer tile (Calls inside Answer as a filter; also More › Messages) |
| Appointments, appointment, Calendar | Calendar tile |
| Contacts, contact, Import, Tags and fields, Pipeline, Email a list | Customers tile (Add and Search on top); Import, Tags and fields, Deals and Email a list in More › Customers |
| Billing, invoice, agency Money | Money tile; agency Money and Plans and Rebilling in More › Agency |
| Results | This month band on Home and More › Reports |
| Messaging, Booking, Forms, Chat, Sol answers, AI agents, Brand | Set up checklist steps (and More) |
| Automations, automation, Account templates, Usage | More |
| Templates, Activity, Approvals, Agents, Usage, Health, Account templates, Brand, Plans, Rebilling | More › Agency (Approvals also shows in Needs you when something waits) |
| Workspace sidebar (Explore, Reports, Assistant, Plans, Tasks, Calendar, Outreach, Help, Account) | More › Workspace (pending the owner's answer to question 3) |

## Recommendation

**Direction A.** It meets every target (3 or fewer clicks, at most 5 main choices, the same on a phone). It changes the fewest routes, because `/agency/c/<id>` simply becomes the home, and it can ship in the phases the owner asked for: design layer and home first, then the Set up checklist and More, then each area, then the phone app, then the public pages. It also takes C's best idea: the Needs you list sits on the home, and an agency level "Today" can show the same list across all clients.

## Open questions for the owner

Each question comes with my recommendation.

1. **Which direction: A, B or C?** I recommend A.
2. **Where should an agency member land after sign in?** Today it is /workspace (the analyst product). I recommend `/agency` showing Today (Needs you across clients, plus the client list), or the client home when the agency has one client.
3. **The workspace sidebar for agency members** (Explore, Reports, Assistant, Plans, Tasks, Outreach): I recommend moving it into More rather than showing it beside the agency menu.
4. **One press agents:** may a job card's Start button make the agent right away with the card's example prompt, set to approve each message, and editable later? I recommend yes.
5. **Send an invoice in one press:** may New invoice have a "Send now" button that asks in plain words first ("Send $249 to ann@x.example?")? I recommend yes.
6. **Drafts in the phone app:** may a business owner Send or Skip Sol's replies and agent drafts for their own business in the app? This changes what a client login can do, so it needs your OK and its own tests. I recommend yes, approve each drafts only.
7. **Booking for a customer from inside Solwise:** today it only works through the public page. I recommend a new member page that uses the same booking rules (a new route, no change to the old ones).
8. **Undo:** sends go to a queue. I recommend a plain confirm before risky actions (delete, archive, send to a list) and an "Undo" only where the queue can still stop a message, to be decided in the spec.
9. **What staff see:** I recommend hiding any tile or step they cannot use (for example Money and Set up), so no button leads to a 404.

## Checklist

- [x] Read CLAUDE.md, brain notes 00 to 03, HOW TO WORK, deploy part 8
- [x] Rendered all 54 reachable pages with fakes; 108 screenshots
- [x] Inventory: 45 agency and 5 app templates, 23 stylesheets
- [x] Problems confirmed or refuted
- [x] Click paths today for all 8 tasks
- [x] Three directions, mockups, projected clicks, recommendation
- [ ] Owner picks a direction (then spec, plan, TDD)
