# M5.1 Solwise declutter and rebrand

## Objective
Clean up the site so it shows the name Solwise and offers one path: find your business -> upload your
profit and loss -> review the results. Analyst, Apple, questionnaire, owner-flow, company and deep-search
pages are unlinked, not deleted: they must still work when someone types their address.

## Read first, in this order
1. `HANDOFF.md` (rules, how the owner works, pitfalls)
2. `docs/brain/00 Overview.md`, `01 Architecture Rules.md`, `02 Decisions.md`, `03 Status.md`
3. `.kiro/specs/solwise-declutter/requirements.md`, `design.md`, `tasks.md`

The spec is approved. `tasks.md` holds the exact files, test code, edits and commands. Follow it.

## Steps
1. Run the baseline: `python -m pytest -q` (expect 2,927 passed, 1 skipped) and `node --test tests/js/public.test.cjs` (expect 10 passed). If the baseline is not green, stop and report.
2. Do Tasks 1 to 6 in `tasks.md`, in order, test first: write the test, see it fail, make the change, see it pass.
3. Mutation-check the guards. Make each change below temporarily, confirm a test in `tests/test_solwise_declutter.py` fails, then undo it:
   - put "Gambit" back in one template;
   - put "Gambit" back in one Python message;
   - re-add the "Apple example" link to the public nav;
   - re-add the "Ask a question" link on `/businesses`;
   - re-add the Live / Sample data switch.
4. Verify in a real browser (`python run.py`, synthetic data only) at 1280 px and 375 px, plus 320 px for `/`. Check light and dark themes, that nothing scrolls sideways, and the clicks listed in Task 6, Step 3.
5. Run the focused tests, then the full Python suite, then the Node suite, one after another (not in parallel).
6. Update `docs/brain/02 Decisions.md` and `03 Status.md` as Task 6, Step 5 says.

## Restrictions
- Change templates, `public.css` and user-visible string literals only. No route, `PRIVATE_ENDPOINTS`, database, engine (`books`), importer logic (`books_import`), authentication or AI changes.
- Do not delete any page, template, route, photo or test file. Unlink only.
- Do not rename internals: the `gambit` package, `GAMBIT_*`, `%LOCALAPPDATA%\Gambit`, `gambit.css` / `gambit.js`, localStorage keys, `GambitPublic`, schema or version ids, `USER_AGENT`, `ROBOTS_TOKEN`, docstrings, comments.
- Use the exact home-page copy from the spec. Don't add new wording beyond what the spec gives.
- No new dependencies, providers or paid calls. Never print or commit `GROQ_API_KEY`.
- Synthetic data only. Never open the owner's real databases.
- This folder has no git: do not `git init`, commit, push or snapshot.
- Preserve each file's line endings (some Python files are CRLF).
- Standing rule: fix reproducible in-scope bugs without asking, and add a regression test for each.

## Stop and ask before going further if
- A "Gambit" string looks like a stored marker or a value sent to another service. Propose an `ALLOWED_PY` entry with the reason instead of changing it.
- A test fails for a reason other than the brand word or the menus and pages this spec changes.
- Any step would need a Python logic change, a route change, or deleting something.
- A kept page can only be fixed by changing what it does, not just its links or copy.

## Stop condition and report
Stop after Task 6. Report:
- every changed file, grouped by task;
- test counts (Python passed, skipped, failed; Node passed);
- the mutation-check results (which test caught each change);
- browser results at 1280, 375 and 320 px, light and dark;
- any `ALLOWED_PY` entries and why;
- what did not go to plan;
- known limits.

Then wait for the owner. The next milestone (one-flow wiring, messy-CSV preview, inline clarification) needs its own prompt.
