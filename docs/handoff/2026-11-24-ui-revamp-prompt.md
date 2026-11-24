# Solwise UI revamp: simple enough for a five year old (prompt, 2026-11-24)

Copy everything in the box into a new session.

```text
You are redesigning the interface of Solwise (code name Gambit), a Flask app in C:\Users\ajorg\Solwise V4 (branch
feat/white-label, live on solwise.org). Goal from the owner: "a revamp in UI. Make it simpler and much easier to
maneuver. A 5 year old should be able to use it without removing the value of the product."

Follow the HOW TO WORK section of docs/handoff/2026-11-23-lucrative-solwise-prompt.md (brainstorming first, then
writing-plans, then TDD with a failing pytest test first for every change, ledgers with "Ruling:" lines, tests only in
pytest with fakes, plain words and no dashes in page copy, an independent review at the end of each phase, backup before
deploys, end every reply with a short checklist). Never commit, push or deploy without the owner's OK in that session.

READ FIRST: CLAUDE.md; docs/brain/00 Overview.md, 01 Architecture Rules.md (security rules: CSP, no inline script,
no service workers or notification prompts, public pages, paywall), 02 Decisions.md (top), 03 Status.md (top).
Then look at the real pages before proposing anything: run the owner's local server (python run.py) or the preview
tools, sign in as an agency owner with demo messaging, and walk every page in src/gambit/web/templates/agency/, the
phone app (templates/app/, /app), the public pages (booking /b, forms /f, chat /w, pay /pay, join /join) and the
home and sign in pages. Take screenshots. Count the clicks for the tasks below today.

WHAT IS WRONG TODAY (verify, do not assume):
- The client menu (templates/agency/_layout.html) has about 20 links per client: Contacts, Import, Tags and fields,
  Inbox, Calls, Results, Billing, Pipeline, Automations, Email a list, Account templates, Appointments, Booking, Forms,
  Chat, Messaging, Usage, AI agents, Sol answers, All clients. 45 agency templates and 23 stylesheets grew one feature
  at a time. Setup pages (Messaging, Booking, Forms, Chat, Sol answers) sit next to daily pages (Inbox, Calendar).
- Pages explain with paragraphs; buttons are many and similar; the next step is rarely obvious.

THE BAR ("a five year old can use it"): one clear thing to do on every screen, big buttons with a word and an icon,
pictures and counts instead of paragraphs, at most 5 choices at a time, nothing hidden that a person needs daily,
every action undoable or confirmed in plain words, works with one thumb on a phone. The value stays: every feature
that exists today stays reachable (nothing deleted); power settings move behind "More" or a setup checklist, not away.

THE TASKS THAT MUST BECOME OBVIOUS (measure clicks before and after; target 3 or fewer from home):
1. See who needs an answer today and answer them (inbox, Sol's suggestions, agent drafts).
2. See today's and tomorrow's appointments; book one for a customer.
3. Add a customer; find a customer.
4. Make an AI agent from a job card; turn it on or off.
5. Send an invoice and see who paid.
6. Set up a new client (checklist: phone, email, booking, chat, Sol, agents, brand) and see what is left.
7. See this month's results for a client (leads, booked, paid, reviews).
8. For the business owner in the phone app: see new messages, approve Sol's and agents' drafts, see today's jobs.

IDEAS TO WEIGH IN BRAINSTORMING (recommend, let the owner pick): a home screen per client with 4 big tiles (Answer,
Calendar, Customers, Money) plus a "Needs you" list; one "Set up" checklist that replaces the setup links; a "More"
drawer for the rest; one shared design system (tokens, one stylesheet layer, one set of components: tile, list row,
big button, empty state, setup step) replacing the 23 stylesheets step by step; icons from one inline SVG set (no new
CDN); the phone app and the agency pages sharing the same components; the agency's white label brand still applied.

CONSTRAINTS: keep every route, endpoint name and permission (tests and links depend on them; add new pages, redirect old
ones only with tests); keep CSP and the no inline script rule; keep server rendered pages that work without JavaScript;
keep accessibility (labels, focus, contrast 4.5:1, keyboard); keep the agency brand (white label) on customer facing
and phone app pages; no new dependencies without asking; plain words, no dashes in copy; US English; USD.

PROCESS: 1) brainstorming with the visual companion: show mockups of the home screen, the menu, the inbox and the
phone app side by side with today's screens; get the owner's pick. 2) Write the spec
(docs/superpowers/specs/<date>-ui-revamp-design.md) with the click counts before and after. 3) Plan in small phases
that each ship alone (design system and home screen first, then navigation and setup checklist, then each area, then
the phone app, then public pages), each with page tests (text, links, no dashes, permissions) and an independent
review. 4) Before each deploy: full suite green, backup, the checks in docs/deploy-lightsail.md part 8.

DONE WHEN: every task above takes 3 or fewer clicks from home on desktop and phone, no screen offers more than 5 main
choices, every existing feature is still reachable, the full suite is green, and the owner has seen it live.
```
