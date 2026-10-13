# Progress: Solwise grounded AI chat (D4)

Spec: `.kiro/specs/solwise-ai-chat/` (approved: all 13 decisions as recommended). No git, no real AI, live server untouched.

| Task | Tests run | Result | Mutations / notes |
|---|---|---|---|
| 0 | `python -m pytest -q`; `node --test tests/js/public.test.cjs` | 3,570 passed, 1 skipped; Node 10 passed | baseline matches; ledger created |
| 1 | (helper, used by 2-11) | `tests/chat_support.py`: owner reports via FinEnv cached per session; `ScriptedChatModel` | |
| 2 | `tests/test_chat_starters.py` | first run: ImportError (no `chat`); then 9 passed | UK and coffee demo starters exact |
| 3 | `tests/test_chat_input.py` | first run: ImportError; then 17 passed | estimates: UK starters ~2,900-3,060, coffee ~2,370-2,980 |
| 4 | `tests/test_chat_validate.py` | first run: ImportError; then 16 passed (42 for 2-4) | |
| 5 | `tests/test_chat_store.py` | 9 passed (D6 chat.db; conftest sets `GAMBIT_CHAT_DB_PATH`, CRLF kept) | store written before its first run (deviation from strict test-first, noted) |
| 6 | `tests/test_chat_ask.py` | 13 passed | |
| 7 | `tests/test_chat_ask.py` (fake `urlopen`) | 1 passed; no `groq.py` change | CHECKPOINT A: 65 new tests green |
| 8 | `tests/test_chat_limits.py` | 5 passed | `web/chat_limits.py` written with its test before the first run (noted) |
| 9 | `tests/test_chat_web.py` | first run: 25 failed (no routes); after routes 3 test bugs fixed, all passed | routes `financial_chat`, `financial_chat_clear`; `create_app(chat_db_path=)`; delete wiring |
| 10 | `tests/test_chat_web.py` isolation | passed | Bob: 404 on page, chat, clear; no call, no row |
| 11 | `tests/test_chat_web.py` injection | passed | 4 question attempts + obeying model + label injection |
| 12 | `tests/test_paid_endpoints_closed.py` | passed (both routes in signed-out `forms`; in `PRIVATE_ENDPOINTS`) | one LF-only line in the edited block became CRLF (file now uniformly CRLF) |
| 13 | `tests/test_chat_web.py` markup | passed | `_chat_panel.html`, ready-card link, `financials.css` (CRLF kept) |
| 14 | `tests/test_privacy_page.py` | passed (4 new phrases pinned) | `privacy.html` LF kept |
| 15 | focused run (chat_*, paid endpoints, upload web, owner files, privacy) | 155 passed | mutations below |

## Mutation checks (scratch script `%TEMP%\solwise_chat_work\mutate.py`, file restored byte for byte after each)

| # | Mutation | Result | Tests | Reverted |
|---|---|---|---|---|
| M1 | `ChatStore.history` without the `owner_id` filter | CAUGHT | `test_chat_store.py` 1 failed (isolation web test alone does not catch it: Bob's report id differs) | yes |
| M2 | skip `_grounded` in `validate_answer` | CAUGHT | invented-figure test failed | yes |
| M3 | retry once on `quota` | CAUGHT | both 429 tests failed (2 model calls) | yes |
| M4 | call the model before `ledger.reserve` | CAUGHT | reservation-order test failed | yes |
| M5 | `MAX_INPUT_TOKENS = 10000` | CAUGHT | ceiling tests on both fixtures failed | yes |
| M6 | item names in the sales block | CAUGHT | never-sent test failed | yes |
| M7 | question appended to the system message | CAUGHT | 4 injection tests + system-message test failed | yes |

## Claude verification 2026-10-13 (tasks 16-18)
- Full suite and Node re-run green; secrets scan of chat files clean.
- Task 17 browser pass done with a scripted fake model (launcher kept outside the repo): 1280 and 375, starter, answer, busy (fake 429), injection, clear. Found and fixed the 375 px Figures table (test_chat_figures_layout.py).
- Task 19 (real Groq) NOT run: needs the owner's explicit yes.
