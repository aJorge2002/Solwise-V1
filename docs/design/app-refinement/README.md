# Signed-in app and CRM refinement (2026-12-09)

Goal: the signed-in app should feel like the same product as solwise.org. The CRM comes first: Customers, a customer record, Deals and Activity.
The work is on branch `ui/app-refinement` (pull request #114). It has not been deployed.

## 1. Research: what the reference products do

This list comes from what is known about how these products work today. No sites were opened or captured for this pass, and nothing was copied from them.

| Pattern | Seen in | What Solwise takes |
|---|---|---|
| The list comes first; adding a record is a small action at its top | Attio, Twenty, Folk, HubSpot | Customers shows the list first. "Add a customer" is a link in the list header that jumps to the form below. |
| Dense rows split by hairlines, not one card per row | Linear, Attio, Close, Pipedrive | Customer rows are 52px high with one hairline between them. There is no box per row. |
| Secondary facts in one muted line, separated by dots | Linear, Raycast | The company, email and phone sit on one muted line on desktop and stack on phones. |
| The board scrolls sideways; a deal card holds title, value and person | Pipedrive, HubSpot, Attio | The existing Deals stages sit side by side from 960px wide. Moving a deal still uses the existing Move form; no drag and drop was added. |
| A record opens with its key facts, then edit, then timeline | Attio, Folk, Close | Each customer page opens with a row of facts (company, email, phone, deals), then a two-column Details form, then dated timelines. |
| The timeline shows who acted | Close, HubSpot, Attio | A label says Person, Agent or Automatic, read from the stored actor. Messages are marked Incoming or Outgoing. |
| Quiet operational headings and short motion | Linear, Vercel, Ramp | The page heading is 24px and card headings are 17px. Hover takes 120ms and menus 180ms, and reduced-motion settings are respected. |
| Search is one field with its button beside it, and filters fold away | Raycast, Linear, Clay | Search is a single row; "More ways to find" stays folded. |

What we avoid: a card inside a card, gradient or neon edges, decorative AI icons, big number tiles with nothing behind them, and charts with no real data.

## 2. Audit of the app before the changes

Screenshots are in `before/`. They were taken with fictional seeded data, a local fake sign-in and scratch databases.

**Customers**
- A five-field Add form filled the first screen; on a phone, the list started two screens down.
- Every person was a bordered card with a 44px circle, which made the list look heavy.

**Deals**
- Each stage was a card holding deal cards, so cards sat inside cards.
- Each deal took about 150px for its Move form, and the stages ran one under another even on wide screens.

**Customer record**
- The edit form was the first thing on the page; there was no summary of who the person is.
- History showed actors as raw ids (`by user:…`).

**Activity**
- Rows showed engine keys such as `billing.manage: Invoice 1002`.
- **Defect:** full time stamps appeared raw (`2026-12-09T21:12:19+00:00`). The `day` filter only understood plain dates, so notes and customer history had the same problem.

**Shell**
- The page heading was 26px and bold, larger than operational pages need.
- At 320px wide, the Search button squeezed the client name until it broke letter by letter.

**Dark theme**
- Used generic slate colours (`#0f172a` and `#1e293b`) rather than the solwise.org palette.

**Already sound, kept as they were**
- The sidebar groups by workflow: Your agency, Your numbers, Plan and act, Help and account.
- Phones get a bottom tab bar.
- Focus outlines are 3px; touch targets are 48px.
- AI status labels come from stored values, such as an agent's `status` and `active`. No vague wording like "thinking" or "magic" was found, so none needed changing.

## 3. Design system (in `static/ui.css`)

### Colour tokens

| Token | Light | Dark (same as solwise.org) |
|---|---|---|
| `--ui-bg` | `#f5f7fb` | `#080e19` (site `--bg`) |
| `--ui-card` | `#ffffff` | `#131d30` (site `--surface`) |
| `--ui-ink` | `#0b1220` | `#f5f7fc` (site `--text`) |
| `--ui-muted` | `#4a5568` | `#a9b5cc` (site `--text-2`) |
| `--ui-brand` | `#1d4ed8` (locked by a test) | `#94b2ff` (site `--cta`) |
| `--ui-line` / `--ui-edge` | `#e3e8f0` / `#6b778c` | `#24314b` / `#7486a8` |
| good / warn / bad | unchanged | `#5fd4a0` / `#f2c46d` / `#ff8f8f` |

Every text pair passes 4.5:1 and every edge or focus pair passes 3:1, in both themes. `test_ui_css` checks this.

### Shape, type and motion
- **Corners:** cards 12px, buttons and fields 10px (were 16px and 12px). Lists and tables use no corner radius.
- **Type:** Inter, the same as the site. Page heading 24px at weight 650 with -0.02em spacing; card heading 17px at 650; body 15px on desktop and 17px on phones; numbers use tabular figures (`.ui-num`).
- **Motion:** easing `--ui-ease: cubic-bezier(.16,1,.3,1)`, the same curve as the site.
  - Hover: `--ui-t-hover` 120ms
  - Folds and menus: `--ui-t-menu` 180ms
  - Search dialog: `--ui-t-dialog` 220ms
  - `prefers-reduced-motion: reduce` turns off every animation and transition in the app, its public pages and the phone app.

### New pieces
- `.ui-list--dense`: hairline rows.
- `.ui-meta`: a muted line of facts separated by dots.
- `.ui-search`: the search field with its button on one row.
- `.ui-kind` with `--person`, `--agent` and `--auto`: who acted, shown with a dot and a word, never by colour alone.
- `.ui-timeline`: a date column, then what happened.
- `.ui-record`, `.ui-fact-k` and `.ui-fact-v`: the facts row at the top of a record.
- `.ui-fields--two`, `.ui-fields--filters` and `.ui-pair`: form layouts.
- `.ui-page--wide`, `.ui-board-cols`, `.ui-stage` and `.ui-deal*`: the Deals board.

### File size
- ui.css stays under its 30 KB limit: 30,693 bytes, against 30,717 before.
- To make room, the file was compacted to one rule per line with comments removed. A script checked that every parsed rule was identical before and after.
- The history those comments held is in git and in this document.

## 4. What changed

| File | Change |
|---|---|
| `src/gambit/web/static/ui.css` | Compacted; new tokens; the refinement block above |
| `src/gambit/web/owner_text.py` | `day_words` now reads stored time stamps; new `action_words` and `actor_kind` |
| `src/gambit/web/app.py` | Registers the two new Jinja filters |
| `templates/agency/contacts.html` | List first, with a header count and an "Add a customer" link; single-row search; dense rows; Add form in two columns after the list. Same forms, fields and ops. |
| `templates/agency/pipeline.html` | Stages become columns on a wide page; deal cards show value and person; the Move label is read by screen readers only. Same ops: add, move and stages. |
| `templates/agency/contact.html` | Facts row; two-column Details; Incoming and Outgoing labels on messages; dated notes timeline; history shows who acted. Same five sections and every form. |
| `templates/agency/activity.html` | One card with filters in a row; actions in words (the filter still sends the stored key); who acted; days instead of time stamps |
| `tests/test_app_refinement.py` | New: 8 tests |
| `tests/test_ui_css.py` | The heading-order test now also allows the wide-page heading rule, which comes last |
| `docs/design/app-refinement/` | This document and the before and after screenshots |

### Kept exactly as they were
- Every route, form action, field name, op value, permission check and database table.
- Agent behaviour and AI calls: there are no new model calls.
- Sign-in and authorization.
- The light-theme brand colour.
- The 48px touch size, the 3px focus outlines and the phone tab bar.

### Not added
- New features, dependencies or schema changes.
- Drag and drop.
- New metrics or charts.

## 5. Validation

### Tests
- Full suite, run with `scripts/run_tests.py`: **7,516 passed, 0 failed, 1 skipped.**
- The first full run had 9 failures, fixed as follows:
  - 7 tests searched the CSS for the old spacing, such as `display: none;`. They now read it through `spaced_css()`, a new helper in `test_ui_css.py`.
  - The Activity test expected only the list inside the Changes card, so the filters moved back above the card as a toolbar.
  - The Customers search test pinned the old class name. It now checks the new class and that search is still a POST.

### Workflows checked with the fake sign-in and fictional data

| Workflow | Result |
|---|---|
| Sign in and open Today, a client home, Customers, a customer record, Deals and Activity | Passed |
| Customers: add, search, filter, bulk edit, export and import links all still present (`test_ui_customers`) | Passed |
| Deals: add, move and change stages (`test_deals_page_keeps_add_move_and_stages` and the new board test) | Passed |
| Customer record: save, note, consent, add a deal, archive and delete (`test_contact_page_has_five_cards_and_every_action`) | Passed |
| Activity filters by client, person and action; the filter still sends the stored key | Passed |
| Real sending, live agents or invoices | Not tried, on purpose: demo messaging mode, no keys, scratch databases |
| Moving a deal or submitting a form by clicking in the browser | Not tried in the browser; the tests post to the same forms |

### Screen sizes and themes
- Checked at 320, 375, 1440 and 1920 wide (the widest board width).
- No page scrolls sideways at 320px; the Deals board scrolls sideways inside its own area, which is expected.
- Light and dark themes were both checked. Screenshots are in `after/`.

### Accessibility (WCAG 2.2 AA)
- **Contrast:** both palettes meet 4.5:1 for text and 3:1 for edges and focus; the tests check this.
- **Forms and headings:** on Customers, Deals, the customer record and Activity, every control has a label, no id repeats, and each page has one h1, first.
- **Target size (2.5.8):** row checkboxes and customer-name links are at least 24px.
- **Status not by colour alone:** who-acted labels pair a word with a dot.
- **Motion:** `prefers-reduced-motion` turns animation off.
- **Search on narrow screens:** the Search button keeps its accessible name when it shows only an icon below 400px.
- **Not checked:** a screen-reader pass with a real reader.

## 6. Performance

Timings are the median of 5 or 7 local fetches of each signed-in page. Before is the baseline; after is with nothing else running.

| Page | HTML before → after | Time before → after |
|---|---|---|
| Customers | 22,659 → 23,085 B | 90 → 37 ms |
| Deals | 25,353 → 25,304 B | 95 → 43 ms |
| Customer record | 21,119 → 21,889 B | 87 → 66 ms |
| Activity | 21,987 → 23,907 B | 67 → 36 ms |
| Client home (unchanged) | 17,022 → 17,022 B | 81 → 57 ms |

- **ui.css** went from 30,717 to 30,693 bytes. **gambit.css** is unchanged at 68,067 bytes.
- Nothing new is requested: no new scripts, fonts or images.
- **Reading the times:** they come from a local development server. The unchanged client home also got faster, so the difference is noise. The result to take from this table is that nothing got slower.
- **Customers page load:** the page was ready in 107 ms before and 129 ms after (finished loading at 111 and 134 ms). The after figure was taken while the test suite was running.

## 7. Limitations and unresolved items
- **Board:** moving a deal is still a select plus a button. Drag and drop would be a new feature and was not added.
- **Who-acted labels:** they say Person, Agent or Automatic. Registered agents are not marked as AI because the stored record does not say whether an agent is AI.
- **History:** a customer's history shows the kind of actor but no names, because the record page has no permission-safe lookup for names. The Activity page shows names, as before.
- **Days in UTC:** stored time stamps show their UTC day, so an evening change in California can show the next day.
- **Pages not touched:** Today, Leads, the inbox, billing and the remaining agency pages only get the shared token, type and motion changes.
- **No saving state on forms:** submit buttons show no "Saving…" while a page posts; adding that needs new script.
- **ui.css budget:** about 60 bytes of headroom are left. The next CSS change should first look for rules to merge.

## 8. Review fixes (PR #114)
- The record's Deals fact now totals open deals only and says "open"; it used to add lost and won deals into one figure.
- The shared type size, card padding and heading rules apply to the signed-in app only (`.ui-agency`), not to the public booking, pay and chat pages.
- On the wide Deals page, notices and alerts widen with the heading.
- The facts row is named through a `section` (a `dl` cannot carry a name).
- The header "Add a customer" link shows only when there are customers; the empty state has its own.
- Not changed: a record's history still shows the kind of actor without names (see Limitations).

## 9. Deployment
Nothing was deployed. Production was not touched.
