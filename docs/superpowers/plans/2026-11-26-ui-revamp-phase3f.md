# UI revamp phase 3f: the rest (plan, 2026-11-26, overnight run)

Spec `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` section 16 (3f row), 10, 13, 14. Branch `ui-revamp/phase3`
(worktree `.worktrees/ui-revamp-phase3`), after merging `main` (Outreach Pro). Ledger
`.superpowers/sdd/2026-11-25-ui-revamp-phase3/progress.md`.

## Scope

Restyle onto `ui-` classes, keeping every route, op, field name, permission and word that a non revamp test pins:

| Task | Templates |
|---|---|
| 3f.1 Automations | `automations.html`, `automation.html` |
| 3f.2 Templates | `account_templates.html`, `account_template.html`, `templates.html`, `template_edit.html` |
| 3f.3 Agency admin | `activity.html`, `approvals.html`, `agents.html`, `agent_edit.html`, `usage.html`, `health.html`, `unmatched_email.html` (inline style removed) |
| 3f.4 Money and plans | `plans.html`, `rebilling.html`, `report.html` (print rules move to `ui.css`) |
| 3f.5 Start and public | `start.html` (no agency yet), `report_abuse.html` and `not_available.html` (public, outside the agency frame: inline styles move to `ui.css` classes) |
| 3f.6 Drop the sheets | `_layout.html` stops loading `product.css`, `workspace.css`, `agency.css` (and `app.css` once no agency template uses its classes); delete `agency.css`; legacy pin and app class pin empty; every agency template in `MIGRATED`; at most 5 main choices per page |

## Rules for each template

- Cards are `ui-card` sections with an `h2`; lists are `ui-list` rows; forms `ui-form ui-fields` with `ui-label` and
  `ui-field`; buttons `ui-button` (`--primary` for the one main action of a card, `--soft` otherwise, `--danger` for
  delete); notes `ui-note`; status words `ui-pill`.
- Tables become lists of rows (`ui-row` with title and sub) or `ui-stats` for numbers.
- A delete that used `onsubmit="return confirm(...)"` uses the `confirm` macro instead (no inline handlers).
- Page copy keeps its words; dashes removed where the scan finds them (R20 ledger line for any old test word change).

## Tests (failing first)

- `MIGRATED` gains every template above; the dash, inline handler, inline style and icon scans then run on them.
- `test_answer_templates_use_no_legacy_class` gains them all; `LEGACY_AFTER_3A` shrinks to empty.
- `app_css_classes_in_agency_templates()` becomes empty and the app.css link test flips to "not linked".
- `_layout.html` head links: only `ui.css` (plus the theme script) on agency pages.
- Main choice count at most 5 on each restyled page (the spec 13 counter used in 3d and 3e).
