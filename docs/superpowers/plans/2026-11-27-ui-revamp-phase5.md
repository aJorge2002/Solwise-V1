# UI revamp phase 5: public pages (plan)

Spec: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` sections 8.14, 6.5 (phase 5 row) and 16 (phase 5 row).
Branch `ui/phase5-public` from main `dcbcc56`. Owner said "do whatever you can without me, end to end" (2026-11-26).

## Scope
- `capture/_page.html` and every capture page (booking, booking list, manage, form, chat, connect, pay, pay retainer,
  join) move to `ui.css`; `capture.css` deleted; `capture_chat.js` uses `ui-` classes.
- `agency/not_available.html`: inline `<style>` removed, loads `ui.css`.
- `agency/report_abuse.html` was already moved to `ui.css` in 3f (no change).
- Same routes, forms, fields, tokens, honeypots, limits, framing headers and brand rules.

## Decisions
- Public pages always render light (`<html data-theme="light">`): they are framed inside clients' own sites, and the
  brand accent is only checked for 4.5:1 on white (spec 6.4). `capture.css` already forced `color-scheme: light`.
- Brand accent sets `--ui-brand` and `--ui-brand-ink` (via `ui_ink_for`, as the phone app does).
- Copy (spec 8.14): booking headings "Pick a day", "Pick a time", "Your details", button "Book it"; pay button
  "Pay $249.00 by card"; join button "Join Starter for $99 a month". Everything else keeps today's words.
- R20: `test_money_web` "Pay by card" becomes "Pay $1,500.00 by card"; `test_white_label` "--cp-primary: #1d4ed8"
  becomes "--ui-brand: #1d4ed8". Each with a ledger comment.

## Tasks (test first)
1. `tests/test_ui_public_pages.py`: no `cp-` class or `capture.css` in public templates and the chat script;
   `capture.css` gone; shell loads `ui.css`, light theme, brand variables; booking, pay and join copy; one `<details>`
   per day; not available page has no inline style; `ui.css` has the public rules; budget kept.
2. Shell and pages, then the CSS (small, inside the 30 KB budget).
3. Targeted tests, full suite, one review, one fix pass, full suite, release.

## Ledger
- Build: full suite 7005 passed, 0 failed, 1 skipped.
- Review (one fresh reviewer): 0 Critical, 1 Important, 8 Minor.
- Ruling: I1 fixed. A wide logo is capped (`.ui-logo`, 32 px high, 160 px wide), on the public pages and the phone app.
- Ruling: M1 fixed. Booking list rows show the name, minutes and description on their own lines, with no underline.
- Ruling: M2 fixed. Join shows one price format ("$99 a month"); R20 in `test_white_label_earn` ("$49.00 a month" to
  "$49 a month").
- Ruling: M3 fixed. The move form opens the first day (a required time inside a closed day blocked the submit silently).
- Ruling: M5 fixed. A primary link button on a public page keeps its ink.
- Ruling: M8 partly fixed. Tests now render the booking list, guard the hidden chat parts, check that every time sits
  inside a day, and cover a plan with cents. Connect and retainer pages are covered by their existing tests.
- Ruling: M4 (small footer links) and M6 (chat height in a very short frame) deferred; both were the same before.
- Ruling: spec 8.14 says the `cp-day` pattern; the same pattern is now `ui-day`.
- Screenshots (test data) showed "Nov 2733 times": the day summary now has a gap and the shared disclosure chevron.
