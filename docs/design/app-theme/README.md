# Signed-in app: the home page's theme (2026-12-09)

Owner: "I want the home page and CRM to be the same exact theme. Sleek and professional." Reference images the owner
liked: a dark analytics dashboard (glassy cards, bold figures, glowing chart marks) and a list of CRM UX goals (simple
navigation, organised data, quick decisions, phone layout).

## What changed
- **Dark, like the home page.** The two signed-in frames (`base.html` for the workspace pages, `agency/_layout.html` for
  the agency and CRM pages) now open with `data-theme="dark" data-theme-lock`, the same switch the home page uses. The
  client's branded phone app (`app/_layout.html`) and the client-facing booking, pay and chat pages keep their own look.
- **One palette.** `static/theme.css` sets the colour names every older stylesheet reads (`--bg`, `--surface`, `--text`,
  `--primary`, `--accent`, the chart and sidebar names) to the home page palette from `flagship.css`: page `#080E19`,
  cards `#131D30`, text `#F5F7FC` / `#A9B5CC`, action blue `#94B2FF` with dark ink, green `#5FD4A0`, amber `#F2C46D`.
  Before, three stylesheets carried three slightly different dark palettes (one still green from the old brand).
- **The home page's finish.** Inter with the home page's type settings; a translucent blurred top bar; a sidebar one
  shade off the page with a soft blue current place; pill buttons; hairline blue-tinted card edges.
- **Dashboard finish** (from the reference, kept in Solwise blue): cards with a soft top light and shadow, the main
  takeaway with a blue glow, larger tabular headline figures, glowing chart bars, quiet table headers. No new widgets
  or charts were added.
- **Fixes found on the way:** white text on the light action blue (calendar "today", plan steps, checklist ticks, Sol's
  send button) now uses dark ink (it failed contrast); the plan and sample-data banners and the workspace footer had no
  side padding, so their text touched the window edge.

## Course correction: simple to use, serious in feel (owner briefs, same day)
The owner then asked for "simplicity without sacrificing power" and, right after, for an interface that is
"intuitive but technologically sophisticated", and confirmed: "Glows are OK. Dividers are okay." So the dark finish and
glows stay; the work moved to hierarchy.
- **Today answers "what needs me" first.** A one-line summary sits under the heading ("3 things need your attention
  across your clients", or "Finish setting up…", or "Nothing needs your attention right now"), built only from the
  page's existing counts. "Needs you" comes first when it has rows; otherwise Get started leads and the empty card
  moves below the month.
- **No cards inside cards.** Rows and steps inside a card are now divided rows (hairline dividers, a faint hover),
  not boxes within boxes.
- **Find on one line.** Today's customer search puts the field and button side by side.
- **Plain names for places.** The messages place is called **Inbox** (sidebar, the client tile, both page headings);
  the reply button keeps the verb **Answer**. Everything else in the sidebar keeps its name and stays one click away:
  an earlier owner decision chose a broad, shallow menu, so nothing was folded away.
- **Customer record: recent activity before metadata.** Order is now identity and facts, conversation, notes, then
  the edit form; consent, deals, automations and history stay folded under "More".

## Caching
Stylesheet links already carry a version tag from the file's change time (`app.py`, `version_static_files`), and each
deploy changes it, so browsers fetch new styles at once. Nothing to change.

## Checks
- Every sidebar page and the CRM pages were checked in a local preview with fictional data: no light backgrounds left
  except the intended light-blue buttons, and no text under 4.5:1 contrast.
- Phone width (375px): Results and Deals checked, no sideways scroll.
- `tests/test_app_theme.py`: frames lock dark and load `theme.css` before `ui.css`; the phone app is not locked; the
  palette matches the home page; text pairs pass 4.5:1; white-on-blue rules are overridden.

## Limits
- The customer list rows show name, company, email and phone. Relationship status and last contact per row would need
  a change to the list query; this pass changes no backend, so they stay on the record page.
- No "Good morning, name" greeting: Today is not given the person's name or time zone, and adding them would be a
  backend change. The second brief also asked to keep greetings restrained.
- There is no light mode in the signed-in app now, matching the home page. A light option would be a new setting.
- Pages that are printed or sent to others (`outreach_audit.html`, `sales_report.html`) were not changed.
