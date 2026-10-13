# Solwise declutter and rebrand (M5.1) — gate review

The code side of M5.1 is implemented faithfully: templates, `public.css`, user-visible Python strings and the guard-test file match `tasks.md` edit-for-edit, the home page carries the exact spec copy, the one-flow sidebar/footer/nav are in place, hidden pages are unlinked (not deleted), and no forbidden internal (`gambit` package, env vars, data folder, asset/storage names, schema ids, docstrings) was renamed. Two done-criteria do not hold: `docs/brain/03 Status.md` was never given its Task 6 Step 5 entry, and the implementation report / task directory the gate depends on does not exist, so the Python suite counts, Node suite result, the five mutation-check results and the browser checks have **no recorded evidence at all**. Per the gate rules, missing evidence for a done-criterion is a rejection rather than something the reviewer re-runs.

**Watch for:** `03 Status.md` not updated (confirmed); zero recorded evidence for the Python/Node suite counts, mutation checks and browser checks (confirmed — report file absent).

**Verdict**: CHANGES_REQUESTED

## High-level view

The template and copy work is done and correct. Every `.html` the spec names was edited exactly as written: `_public_base.html` nav/footer, `base.html` sidebar and demo banner, `landing.html` rewritten to the text-first home, `workspace.html` tool grid, `businesses.html`/`index.html` flow names and titles, and the Apple note deleted from `login.html`. The brand rules are met: public wordmark `solwise<span class="dot">.</span>`, collapsed mark `s`, aria-labels `Solwise home` / `Solwise workspace overview`, and the exact home headline/subline/button with no invented slogans.

The non-rename constraints hold. Every surviving `Gambit`/`gambit.` token in Python is a docstring, comment, import path (`gambit.books`), schema/version id (`gambit.books_import.result.v1`), env var (`GAMBIT_*`), or the `%LOCALAPPDATA%\Gambit` data folder — all on the do-not-rename list. The guard test deliberately ignores docstrings and allows the one `db/connection.py` folder string, so the posture matches the spec's own definition of "clean".

The guard-test file `tests/test_solwise_declutter.py` is present and matches `tasks.md` across all six tasks, and the old pinned tests were correctly replaced (questionnaire/hero-photo tests gone, `test_the_owner_page_credits_the_photographers` and `test_saved_businesses_no_longer_link_to_deep_research` present).

What is missing is evidence, not code. The gate requires reported counts (Python all-pass with exactly 1 skip at 2,927 + new − 4; Node 10 passed), the five mutation-check results each tied to a named test, and browser checks at 1280/375/320 px in light and dark. The coder's implementation report at `.agents/tasks/solwise-declutter-m5-1/implementation-report.md` — and the whole `.agents` tree — does not exist, so none of these are substantiated. Separately, `docs/brain/03 Status.md` was never updated, which is a direct done-criterion failure independent of the report.

<details>
<summary>Issues (2)</summary>

1. **`03 Status.md` not updated** — Task 6 Step 5 requires a new entry directly under the CURRENT banner (under 10 lines) stating what changed, the Python/Node test counts, the browser results, what is not done (one-flow wiring, messy-CSV preview, inline clarification), and the list of changed files. The file still reads "M4.3" with no declutter/rebrand entry. Add the entry. (`02 Decisions.md` is already done correctly.)
2. **No recorded test/browser evidence** — the implementation report and the `.agents/tasks/solwise-declutter-m5-1/` directory do not exist, so the Python suite result (all pass, exactly 1 skipped, 2,927 + new − 4), Node suite (10 passed), the five mutation-checks (each caught by a named test), and the browser checks at 1280/375/320 px in light and dark are entirely unsubstantiated. Produce the report with these counts and results (and run the mutation checks if not yet run), so the gate can confirm them.

</details>

<details>
<summary>Details</summary>

### Brand rename in templates and Python — clean per the spec's definition

The template brand scan is satisfied. A direct grep for `Gambit|>gambit<|gambit<span|gambit\.(?![A-Za-z_])` across `src/gambit/web/templates/*.html` returns only `gambit.css`, `gambit.js`, `gambit.theme`, `gambit.sidebar`, `verified_by_gambit`, and `gambit_has_data` — none of which the spec's `TEMPLATE_BRAND` regex matches (the negative lookahead excludes `gambit.` followed by a letter, and the wordmark alternatives require `>gambit<` or `gambit<span`). The public and workspace wordmarks, collapsed `s` mark, and both aria-labels are present in `_public_base.html` and `base.html`. (confirmed)

On the Python side, every `\bGambit\b` / `\bgambit\.` hit in `src/gambit/**/*.py` lands in a docstring (`__init__.py`, `connection.py`, `store.py`), a comment, an import path (`gambit.books.contracts`), a schema/version constant (`gambit.books_import.result.v1`, `gambit.html_diagnosis.v1`, `gambit.geocode.v1`), an env-var name (`GAMBIT_GEOCODING_ENDPOINT`), or the `%LOCALAPPDATA%\Gambit` folder path — all explicitly protected by the restrictions. The guard `branded_strings()` walks AST string constants, excludes docstring nodes, and allows the single `("db/connection.py", "Gambit")` folder string, so these do not represent a leaked user-facing name. (confirmed)

### One-flow layout and hidden-page unlinking — implemented as written

`_public_base.html` carries the decluttered nav (`How it works` + `Find your business` → `/explore`), the privacy footer line, and the `Data & attribution` link; `base.html` carries the four/six-item sidebar, the `Financial analysis` item gated on `auth_on`, no Deep research link in the account nav, no `mode-switch`, and the "Sample data … Use real data" demo banner. `workspace.html`, `businesses.html` (title/h1 renamed, no "Ask a question", no `/deep-research`), and `index.html` (`Find your business` title/h1) all match the Task 5 edits. The `login.html` Apple note is deleted. These are the exact fragments from `tasks.md`. (confirmed)

### Home page — exact spec copy

`landing.html` is the spec's rewrite verbatim: the single headline `Upload your profit and loss. See what your numbers show, and what they can't.`, the subline, one `btn-hero` → `/explore`, the three `how-steps`, the evidence card (`Net revenue fell 12.5%`, `$120,000.00`, `$105,000.00`, `= −12.5%`, `Rows 2 to 9`, `Not proven`, `Sample figures, not a real business.`), and the honest-limits band. No photos, no Apple, no slogan, no resume slot. The `public.css` block (`.hero-solo`, `.example-card`, `.example-facts`, …) is appended at the end of the file. (confirmed)

### Guard tests present and old tests retired

`tests/test_solwise_declutter.py` matches `tasks.md` across Tasks 1–5 (R1 brand, public layout, home page, signed-in app). The old pinned tests were replaced as instructed: `test_the_home_page_primary_action_starts_the_questionnaire`, `test_the_home_page_has_a_hidden_resume_slot…`, and the two home-hero-photo tests are gone; `test_the_owner_page_credits_the_photographers` and `test_saved_businesses_no_longer_link_to_deep_research` are present. The "−4 deleted tests" in the expected count is therefore traceable in the source. (confirmed)

What I cannot confirm from source is that the suite actually runs green at the stated numbers, that exactly one test skips, that Node reports 10 passed, and that each of the five mutation checks (a Gambit template line, a Gambit Python string, the Apple-example nav link, the "Ask a question" link on `/businesses`, the Live/Sample switch) is caught by a specific named test. The gate requires these to be reported; the report does not exist, so they stand unverified. (confirmed absent)

### Status note not written

`docs/brain/02 Decisions.md` has the required entry (line 31), matching the spec text exactly — the brand/code-name split, unlinked-not-removed pages, `/explore` reaches the upload, `/owner` does not, with the rationale. `docs/brain/03 Status.md` has no corresponding entry: its CURRENT banner still reads "M4.3, commit 8528aaa" and a search for `declutter|rebrand|Solwise|M5.1` returns nothing. Task 6 Step 5 explicitly requires a Status entry under the banner; this half of the criterion fails. (confirmed)

</details>

<details>
<summary>File map</summary>

Verified against the spec (not a full diff; this repo has no git):

- `tests/test_solwise_declutter.py` — new guard tests, all six tasks, matches `tasks.md`.
- `src/gambit/web/templates/_public_base.html` — nav, footer, demo banner, titles rebranded.
- `src/gambit/web/templates/base.html` — one-flow sidebar, no mode switch, no Deep research link, demo banner.
- `src/gambit/web/templates/landing.html` — rewritten text-first home.
- `src/gambit/web/templates/workspace.html` — Start-here tool grid.
- `src/gambit/web/templates/businesses.html` / `index.html` — flow names, titles, "Ask a question" removed.
- `src/gambit/web/templates/login.html` — Apple note removed.
- `src/gambit/web/static/public.css` — appended Solwise home block.
- `src/gambit/**/*.py` — user-visible string literals rebranded (docstrings/comments/ids/env/folder left as-is per spec).
- `docs/brain/02 Decisions.md` — brand decision entry added (correct).
- `docs/brain/03 Status.md` — NOT updated (required by Task 6 Step 5).
- MISSING: `.agents/tasks/solwise-declutter-m5-1/implementation-report.md` and the whole `.agents` tree — no recorded test/mutation/browser evidence.

</details>
