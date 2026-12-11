# Moving to another computer (2026-12-11)

The code now lives in the private repo **aJorge2002/Solwise-V3**: every branch, plus everything that was uncommitted.
solwise.org still runs `d0ae2fe` (PR #127). Old remotes Solwise-V1 (origin, where PRs go) and Solwise-V2 are unchanged.

## On the new computer
```
git clone https://github.com/aJorge2002/Solwise-V3.git "Solwise V4"
cd "Solwise V4"
pip install -e .            # or the steps in README / HANDOFF.md
python scripts/run_tests.py # about 6.5 min
```
Not in git (copy by hand only if you need them):
- `~/.ssh/lightsail-oregon.pem`: needed for deploys (`python scripts/release.py`)
- your local `.env` and `%LOCALAPPDATA%\Gambit` data
- `C:\Users\ajorg\Solwise-video-kit`

## Where things stand
- **PR #128 (one-page agent editor, branch `feat/one-page-agent`):** open, 7,652 tests passed. In the browser, the page worked: the Still missing list switches with the business and channel, the words swap with the start but your own typing is kept, and making "Solwise sales" landed on its page with the right description. Not finished: the edit-in-place save was not clicked in the browser.
- **The branch conflicts with main:** it was cut before PR #127, so `agent_page.html` conflicts and the **Delete agent button is missing** on the branch. Merge main into it, keep both the settings form and the `ap-delete` block, then rerun the suite.
- **Text alerts:** built but off until Twilio is upgraded. Phone push (ntfy) is on.
- **Presentation:** https://claude.ai/artifact/T4tmfgXsE5JWaHskWuWK1C (6 slides).

## Paste prompt for the next session
> Read CLAUDE.md, docs/brain/00 Overview.md and 03 Status.md, then docs/handoff/2026-12-11-move-to-solwise-v3.md. Merge main into feat/one-page-agent (keep the Delete agent block), run the suite, finish the browser check of saving an agent in place, then ask me before merging PR #128.
