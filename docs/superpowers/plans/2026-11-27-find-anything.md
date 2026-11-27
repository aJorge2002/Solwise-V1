# Stage 3: Find anything (plan, 2026-11-27)

Source: `docs/handoff/2026-11-27-overnight-everything.md`, Stage 3 (owner approved). Branch `feat/find-anything` from
`main` (`b070717`), worktree `.worktrees/find-anything`.

**Goal:** Ctrl K (Cmd K on a Mac), or the Search button in the top bar (phones too), opens one search box over clients,
customers (name, email, phone), conversations, invoices, the member's own leads and pages. Results grouped, keyboard
navigable, Enter opens. Only what this member may see.

## Rulings

1. **One read endpoint, POST:** `POST /agency/search` (endpoint `agency_search`, in `agency_routes.ENDPOINTS`), CSRF and
   same origin like every agency POST, `no-store`, JSON `{"results": [{"group", "label", "sub", "url"}]}`, at most 20.
   POST keeps the search words out of addresses and logs, as the existing Find page does (review R3, 2026-11-23).
2. **Scoping reuses the service's principal:** the read runs inside `CrmService._read`, so a staff member limited to some
   clients, a hidden client and another agency never appear. A client login never reaches `/agency/*` (it lands in
   `/app`). Leads are the member's own (Leads is per account). Archived customers are left out.
3. **Fixed statements:** one statement each for clients, customers, conversations and invoices (all limited to the
   visible client ids), one for leads in outreach.db; pages are a fixed list filtered by role. Under 2 characters: pages
   only, no statement.
4. **Plain HTML first:** the top bar's Search is a link to the existing Find page; the script turns it into the box. No
   new dependency; a few bytes of `ui.css` for the chosen row only.
5. **Pages:** Today, Leads, Add a client (client.create), Money (billing.manage), Agents, Find a customer, Account.

## Tasks

1. `src/gambit/crm/search.py` `search(svc, actor, agency_id, words, *, leads=None) -> list[dict]` plus pages. Tests
   `tests/test_find_anything.py`: groups and labels, scoping (other agency, hidden client for limited staff, archived),
   statement budget (2 clients and 30 clients run the same number of statements), under 2 characters pages only.
2. Route `agency_search` and the top bar markup (`_ui.html` topbar: a Search link with `data-find`, a `<dialog>` with a
   labelled combobox input, a listbox, a live status line). Tests: CSRF, client login refused, JSON shape, markup roles
   and labels, no dashes.
3. `gambit.js`: Ctrl K or Cmd K and the Search link open the dialog; typing fetches (debounced); Arrow keys move
   `aria-activedescendant` and `aria-selected`; Enter opens; Escape closes. Test: the script names every id the markup
   uses.

Full suite twice, one review, fix pass, then the gate.
