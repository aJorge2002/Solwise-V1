# Phase 3d review: Money (billing, Send now, invoice confirm, agency Money) (2026-11-25)

Reviewer: independent senior review, read only. Package: `.superpowers/sdd/2026-11-25-ui-revamp-phase3/phase3d-review.diff`
(base ac16b66, uncommitted, untracked files included), checked against the live worktree `.worktrees/ui-revamp-phase3`,
the plan `docs/superpowers/plans/2026-11-25-ui-revamp-phase3d.md`, spec 8.9, 10, 11, 13, 14, 15 (5a, 5b), 16 (3d), R20
and R22, and the ledger (every `Task 3d*: Ruling:` line weighed). Paths are relative to the worktree. Focused suite:
`test_ui_money`, `test_money_web`, `test_ui_click_paths`, `test_ui_templates`, `test_ui_links`, `test_ui_css`: 163 passed (that
was the whole run). Probes: two throwaway pytest files in the session scratchpad that load `tests/conftest.py` as a plugin
(the real data folder guard on), using the `env` and `world` fixtures of `test_money_web.py`. No app run outside
pytest, no source or test file changed.

Counts: Critical 0, Important 1, Minor 10.

## What holds up (checked, no finding)

- Permission for the new op: `agency_billing` calls `billing.client_billing` (a `_read` with `_require`:
  `billing.manage`, no agents) before it looks at the form, and `create_invoice` runs `_run` (`_require` and
  `crm._client`). Probed: staff POST `op=invoice_send` gets 404; another agency's owner gets 404 on the POST and on the
  invoice GET; no invoice is made in either case.
- CSRF: `pages.guarded` runs `post_guard` (same origin and `check_csrf`) on every POST before the view. Probed:
  `op=invoice_send` without `csrf` gets 403 and makes nothing.
- `?confirm=send` on a GET sends nothing. Probed: GET `?confirm=send` and even `?confirm=send&op=send` leave the
  invoice `draft` and add no outbox row; only the POST `op=send` sends (one `maintenance` row).
- The panel never shows for a paid or void invoice, nor without an address or with a $0 total
  (`money_pages.py:130`, the same four conditions as spec 11). Probed: void and paid with `?confirm=send` show no
  "Yes, send"; the no address draft shows none (also in `test_ui_money.py`).
- `send_now_problem` against `create_invoice`: both run the same `billing._clean_lines` on the same
  `lines_from_form(f)` output, so every line `create_invoice` refuses (no quantity, quantity 0, `abc` or negative
  price, over 100 lines) is refused first with the same words, and the total is computed exactly as `_total` does
  (sum of quantity times unit cents). The address check strips like `create_invoice`; a malformed address passes the
  first check and is then refused by `create_invoice` with "That email does not look right.", caught at
  `money_pages.py:67` and rendered 200 with the typed values (probed: 200, nothing made). `send_in` checks the same
  two facts again at send time. No case found where one accepts and the other refuses.
- `lines_from_form` reads 20 lines against 8 on the page: a crafted `desc_12` is simply accepted (probed: 302, invoice
  made); nothing breaks, and the Change it editor shows `len + 3` rows, so such an invoice stays editable.
- Typed values are autoescaped (`value="{{ typed.get(...) }}"`); probed with a `"><script>` title: the raw tag is not
  in the page. No `|safe`, no inline script or style, no `on*` attribute in the three templates.
- Every old form, field and op is present: billing `op=invoice` (now the Save as draft button value),
  `op=retainer` (`name`, `monthly`), lines `desc_i`, `qty_i`, `unit_i` for 1 to 8; invoice `op=save` (title, to_email,
  due_date, lines 1 to `len + 3` with their saved values), `op=usage` (`month`), `op=send`, `op=paid` with `how` (the
  same four options), `op=void`. Retainer pay links are still built for every render path (GET and refusal) and shown
  only while `pending`. The disabled hidden first button means Enter in a field posts nothing (3b and 3c lesson).
- `notice=draft` is not an open redirect: the target is `url_for("agency_invoice", ...)` from the route's own ints,
  and the request's query is dropped.
- Main choices by R22 (probed with `main_choices`): invoice draft 3, draft with panel 4, sent 3, sent with panel 4,
  paid 0. All within spec 13 (4, and 5 with the panel).
- R20: one test outside the revamp changed, `test_money_web.py::test_invoice_flow_from_page_to_payment`, only its
  words ("Invoices" to "Send an invoice"), with a ledger line (3d.2). Its route, status and data assertions are
  unchanged. The 5b from Today edit (`tr` to `li.ui-row`) is a revamp test. MIGRATED and the legacy-free list only grow.
- Copy: no dashes in the three templates (the one hit is Jinja `i - 1`), USD in the labels, plain words, the spec's
  confirm and void copy word for word.

## Important

### I1. "Not now" can say "Saved as a draft" about an invoice that was already sent; the notice route also reads no invoice
`src/gambit/web/money_pages.py:126-128` (and `invoice.html:19`)

What is wrong: the `notice=draft` branch sets "Saved as a draft. Send it when you are ready." and redirects before it
reads the invoice, so the words do not depend on the invoice's status, nor on whether it exists for this member.

Failure scenario (no hand typed URL needed): the owner presses Send now, then Yes, send. The POST redirects to the
plain invoice URL, but the browser history still holds `...?confirm=send`. The owner presses Back (the page is
no-store, so it is fetched again): the invoice is now `sent`, so the panel shows "Send invoice 1001 again to
ann@x.example?". They press Not now and read "Saved as a draft. Send it when you are ready." under a Sent invoice. A
reasonable reading is that the first send did not happen, so they press Send again later and the customer gets the
invoice twice. Probed: `?notice=draft` on a sent invoice shows the draft notice.

Side effects of the same branch (probed): a staff member, or another agency's owner, gets 302 (not 404) for
`?notice=draft` on any id, and a missing id (`/invoices/99999?notice=draft`) also answers 302 then 404, leaving the
notice in the session, where it shows on the next page they open (seen on the billing page). Nothing leaks, but spec
11's "not allowed is 404" is not met on this one argument.

Suggested fix: read the invoice first (`inv = billing.get_invoice(...)`, which gives 404 for staff, other agencies
and missing ids through `guarded`), then set the notice only when `inv["status"] == "draft"` (for a `sent` invoice
use no notice, or "Not sent again."), then redirect. Add a test: send, then GET `?notice=draft`, and assert the draft
words are absent; and staff `?notice=draft` gives 404.

## Minor

### M1. Double click on Send now makes two invoices (two numbers used)
`src/gambit/web/money_pages.py:59-70`. Two quick presses post twice; each passes `send_now_problem` and calls
`create_invoice`. Probed: two drafts for the same address. Nothing is sent twice (the panel still asks, on the second
one), and the old Save as draft had exactly the same exposure, so this is not a regression; but the owner sees an
extra "Draft, not sent yet" row and a skipped number on the next invoice. Fix if wanted: the 3b booking pattern (a
short repeat guard on client, address and total within a few seconds, redirecting to the existing draft's confirm), or
leave it and record it as a known cost.

### M2. Repeated Yes, send (or Back then Yes) queues one email per distinct second
`billing.send_in` (unchanged) keys the notice `invoice:{id}:{now to the second}`, so presses within one second are
deduped (probed: three sends, one outbox row with the fake clock), but presses a second or more apart each queue an
email. Pre-existing for the old Send button; I1's Back path makes it a little more reachable. Spec 10 says no Undo and
Void stays, so no change is required; if wanted, refuse a resend within 60 seconds of the last one.

### M3. A refusal keeps lines 2 to 8, but hides them in a closed More lines
`billing.html:34-37`. After a refusal the `<details class="ui-more">` renders closed even when `desc_2..8` hold typed
values. When the refusal is about one of those lines ("Type amounts in dollars, like 1,500 or 49.50." for line 3),
the owner sees the message but not the field. Fix: `<details class="ui-more"{% if typed and (range(2, 9)|select(...)) %}
open{% endif %}>`, or simpler, open it whenever `problem` is set and any `desc_2..desc_8` is typed.

### M4. "Add an amount." when the price is typed but What is empty
`lines_from_form` drops a line with no description, so What empty, How many 1, Price 249 gives "Add an amount."
(probed). The owner did add an amount. Fix: in `send_now_problem`, when no line has a description but a `unit_i`
is non-empty, say "Add what the invoice is for." (or reuse `_clean_lines`' "Each line needs a description...").

### M5. Voided invoices vanish from the billing page
`billing.html:18-19`. Waiting is draft or sent and Paid is paid, as spec 8.9 says, so a void invoice is listed nowhere
(the old table listed all four statuses). The owner can no longer find a voided invoice (for a customer asking "what
was 1003?") except by URL. Spec gap rather than a code fault; suggest a closed `<details>` "Voided" under Paid, or a
"Void" row sub in Paid, with an owner ruling.

### M6. The billing page counts 6 main choices by `main_choices` (spec 13 says 5), and no test checks it
`billing.html:26`. The hidden disabled default button is a `<button>`, so R22 clause 2 counts it: hidden button,
Send now, Save as draft, Waiting list, Paid list, Monthly retainers = 6 (probed with invoices in both lists). To the
eye it is 5. No 3d test asserts the billing count, so this passed silently. Fix: either assert
`main_choices(html) <= 6` with a ledger ruling that the Enter guard is not a choice, or teach `main_choices` to skip
`button[hidden][disabled]` (a revamp helper, with its unit test per R22), then assert `<= 5`. Check 3b's Book a time
and 3c's forms for the same.

### M7. Click path 5a from Today is missing
`tests/test_ui_click_paths.py:203`. Spec 15 asks for each task from Home and from Today; 5a has only Home (the Today
row is "row shortcut Money > Send now > Yes, send", 3). Precedent: 2b and 4a are also Home only, so this is a known gap,
but 3d is the phase that ships 5a. Also in the 5a test: `assert walk.presses == 3 and walk.presses <= 3` is redundant,
and `"?confirm=send" in walk.url or "Yes, send" in walk.html` would pass on a page that merely contains the words;
assert the URL ends with `?confirm=send` instead (the follow lands there).

### M8. "paid card" on the invoice page; "Paid by other" in Payments
`invoice.html:28` keeps the old "paid {{ inv.paid_how }}" (reads "paid card", "paid bank transfer"); `billing.html:73`
writes "Paid by other". Fix: "paid by card"; and for `other`, "Paid another way".

### M9. Agency Money card title "This month" sits over "Owed to you" and "Monthly recurring"
`money.html:9`. Only "Paid this month" is about this month; "Owed to you" is everything open. The page h1 is already "Money",
so title the card "Totals" rather than "This month".

### M10. Change it can silently drop lines past 20 (pre-existing)
`invoice.html:58` offers `len + 3` rows, but `lines_from_form` stops at 20. An invoice with 18 lines plus usage lines
(add_usage appends one per kind) can exceed 20; pressing Save in Change it then replaces all lines with the first 20.
Not introduced by 3d (the old editor had the same range and reader), recorded so it is not lost. Fix: read up to
`max(20, posted count)` or 100 (the `_clean_lines` cap).

## Declined to judge

- Visual fidelity of `.ui-card--ask` and the new rows against the mocks (no screens looked at in this review).
- Whether the confirm copy note "The email goes out within a minute. You can still void it after." is the owner's
  preferred wording (it is not in spec 8.9; it matches spec 10's reasoning).
- Whether the inline alert (role="alert") rather than the frame notice for the two refusals matches the owner's intent;
  spec 8.9 says "notice", spec 11 is satisfied either way (words shown, nothing made, typed values kept).
- The full suite (another run is in progress in this worktree, as instructed).

## Verdict

Ready after one fix: I1 (read the invoice before the `notice=draft` notice, and only say "Saved as a draft" for a
draft). The permission, CSRF, GET safety, refusal parity with `create_invoice`, escaping and old-op coverage all hold.
The Minors can be deferred to the ledger; M3, M4 and M6 are cheap enough to fold into the same fix pass.
