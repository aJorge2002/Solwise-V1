# Continue the overnight run (2026-11-28, second update)

Paste everything below the line into a new Claude Code session opened in `C:\Users\ajorg\Solwise V4` when the 5 hour
limit has room (under 60% is best) and the weekly limit is under 90%.

---

Run `git switch main` and `git pull --ff-only origin main` in `C:\Users\ajorg\Solwise V4` (stop and say why if it refuses).
Read `CLAUDE.md`, `docs/brain/00 Overview.md`, `docs/brain/01 Architecture Rules.md`, the top of
`docs/brain/03 Status.md` and `docs/handoff/2026-11-28-morning-report.md`. Never run `python run.py` or app code outside
pytest.

Then read and follow `docs/handoff/2026-11-27-overnight-everything.md` (the gate, the rules, the stages), starting at
**Stage 6 (polish that reads as quality)**, from a new worktree on `main`. Stages 1 to 5 are released (Stage 5 merge `d8b1b50`, crm.db v15; Stage 4 `47afe6f`, outreach.db v6) (agency tiers merged as `59b1b75`,
PR aJorge2002/Solwise-V1#53; the Stripe tier prices are still unset, so nothing is sold yet).

Notes from the last run:
- Line endings: `sed -i` and Python `newline=""` rewrites have tripped on CRLF files here. Prefer the Edit tool, or read
  and write with universal newlines.
- `ui.css` is 29,907 bytes (LF) against a 30 KB budget: almost no room. Reuse classes.
- A `ui-list` counts as one main choice; Today is at 5 with the Get started card.
- Main now maps every agency endpoint (`agency_tiers.FEATURE_OF` or `ALWAYS_OPEN`); a test fails for a new agency
  endpoint with neither, so map each one a stage adds.
- The container listens on port 5000 (health checks inside it use `http://127.0.0.1:5000`).

Usage: check `mcp__ccd_session_mgmt__get_usage` at the start of each stage; at 90% of the 5 hour or 95% of the weekly
limit, commit the task in hand on its branch, update this file with the exact stage and task, and stop.
