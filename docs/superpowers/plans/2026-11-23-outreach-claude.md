# Outreach on Claude with Complete Prospect Details Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Outreach's AI runs on Claude (Sonnet 5.5 by default), and every prospect carries a verified phone, address and background, with free steps first.

**Architecture:** A new `ClaudeClient` with the same interface as `OpenAIClient` (plus `find_details`), chosen by config. A new `details.py` finds phone and address for free from pages and the map, and verifies paid gap-fill answers against search citations. `runs.py` stores details per prospect (`outreach.db` v3) and only pays for what free steps missed.

**Tech Stack:** Python 3.13, Flask, SQLite, `anthropic` Python SDK (Messages API, beta endpoint for server-side fallbacks), pytest with fakes.

**Spec:** `docs/superpowers/specs/2026-11-23-outreach-claude-design.md`

## Global Constraints

- Tests only in pytest with fakes; no network, no real key, no real data folder (owner rule).
- No email address ever comes from the AI; every phone/address must trace to a source containing it, else "Not published (checked: their website, OpenStreetMap, web search)".
- Claude requests: `client.beta.messages.create`, `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`, `thinking={"type": "adaptive", "display": "summarized"}`, `output_config={"effort": ...}`; no `temperature`, no forced `tool_choice`.
- Web search tool exactly `{"type": "web_search_20260209", "name": "web_search", "max_uses": 3}`.
- Effort: fit plus background `low`, gap fill `low`, candidate search `low`, site profile `low`, write `medium`.
- Default model `claude-sonnet-5-5`; search price default `10.00` USD per 1000; live run cap set to `3.00`.
- Plain words, no dashes in page copy; error text never echoes a provider reply.
- Never commit, push or deploy without the owner's OK (commit steps below mean "stage for the owner's commit").

## Review Focus

- A citation page that lists many businesses (a directory) with the right digits next to another name: must be rejected (Task 5 test).
- A phone written differently on the source ("(559) 555 0199" vs "559.555.0199"): must still match by digits (Task 5 test).
- Claude replies with `stop_reason` `pause_turn` after web search: treat as `truncated`, never half a result (Task 2 test).
- A business with two locations: both kept, labelled "Main" and "Second location" (Task 4 test).
- Page text containing planted instructions in a background quote or summary: dropped like fit reasons today (Task 6 test).

---

### Task 1: Provider settings

**Files:**
- Modify: `src/gambit/outreach/config.py`
- Test: `tests/test_outreach_config_claude.py`

**Interfaces:**
- Produces: `AIConfig(provider: str, api_key: str, model: str, pricing: Pricing, effort: str | None, search_micro_per_call: int)`; `OpenAIConfig = AIConfig` alias kept; `OutreachConfig.ai: AIConfig | None` with property `openai` returning the same object (existing callers keep working). Env names: `GAMBIT_OUTREACH_AI`, `ANTHROPIC_API_KEY`, `GAMBIT_OUTREACH_CLAUDE_MODEL`, `GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK`, `GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK`, `GAMBIT_OUTREACH_SEARCH_USD_PER_1000`.

- [ ] **Step 1: Write failing tests** `test_claude_settings_turn_on_claude` (only Claude vars set: `cfg.ai.provider == "claude"`, `model == "claude-sonnet-5-5"`, `search_micro_per_call == 10_000`), `test_partial_claude_settings_stop_startup` (key without prices raises `OutreachConfigError`), `test_both_providers_need_a_choice` (both sets, no `GAMBIT_OUTREACH_AI`: raises; with `=openai`: provider openai, OpenAI prices used), `test_openai_only_unchanged` (existing env gives provider openai, `cfg.openai is cfg.ai`).
- [ ] **Step 2: Run** `python -m pytest -q tests/test_outreach_config_claude.py` — FAIL (no `ai`).
- [ ] **Step 3: Implement** in `config.py`; Claude effort is per call (config `effort` None for Claude).
- [ ] **Step 4: Run** the new file plus `tests/test_outreach_*.py` — PASS.

### Task 2: Claude client

**Files:**
- Create: `src/gambit/outreach/claude_client.py`
- Modify: `pyproject.toml` (add `anthropic` pinned to the installed release)
- Test: `tests/test_outreach_claude_client.py`

**Interfaces:**
- Consumes: `AIConfig` (Task 1); prompts/schemas from `drafting.py`, `fit.py`, `profile.py`, `openai_client.SEARCH_PROMPT`.
- Produces: `class ClaudeClient(config: AIConfig, sdk: Any | None = None)` with `.model`, `.last_summary: str`, `.last_searches: int`, and methods matching `OpenAIClient`: `write(packet, repair_notes=None, previous=None) -> (dict, in, out)`, `search(query) -> (list[Candidate], in, out)` (source `"claude_search"`), `structured(...)`, `analyze_site(page_text)`, `assess(payload)`; plus `find_details(org: str, website: str, place: str, missing: list[str]) -> (dict, in, out)` returning `{"text": str, "citations": [{"url", "title", "cited_text"}]}`. Errors raise `OpenAIError(code)` (reused class, same codes). `sdk` is an object with `.beta.messages.create(**kw)` returning a dict or an object with `.to_dict()`.

- [ ] **Step 1: Write failing tests** with `FakeSdk` recording kwargs and returning canned dict responses: `test_write_sends_the_agreed_request` (kwargs include `betas == ["server-side-fallback-2026-07-01"]`, `fallbacks == "default"`, `output_config["effort"] == "medium"`, `output_config["format"]["type"] == "json_schema"`, no `temperature`/`tool_choice`; returns parsed draft and usage tokens), `test_search_uses_web_search_and_counts_searches` (tools exactly the constraint value, `last_searches` from `usage.server_tool_use.web_search_requests`, emails and non-http sites dropped), `test_summary_comes_from_thinking`, `test_stop_reasons_map_to_codes` (`refusal`→refused, `max_tokens`→truncated, `pause_turn`→truncated), `test_sdk_errors_map_to_codes` (AuthenticationError→auth, RateLimitError→rate, APITimeoutError→timeout, APIConnectionError→network; built from `anthropic` classes), `test_find_details_returns_text_and_citations` (citations of type `web_search_result_location` collected from text blocks).
- [ ] **Step 2: Run** — FAIL (module missing).
- [ ] **Step 3: Implement**; every request also sends top-level `cache_control={"type": "ephemeral"}` (kept only if the live test shows cache reads); real SDK built lazily as `anthropic.Anthropic(api_key=..., timeout=90, max_retries=1)`; responses normalised with `.to_dict()`; JSON jobs parse the last text block.
- [ ] **Step 4: Run** — PASS.

### Task 3: Search fees in the meter

**Files:**
- Modify: `src/gambit/outreach/runs.py` (`_Meter.call`, `PROVIDER`)
- Test: `tests/test_outreach_runs_ai.py` (add)

**Interfaces:**
- Consumes: `AIConfig.search_micro_per_call`, client `.last_searches`.
- Produces: `_Meter.call(purpose, est_input, max_output, fn, *, client: Any = None, max_searches: int = 0)`; worst case adds `max_searches * search_micro_per_call`; settled cost adds `client.last_searches * search_micro_per_call`; ledger provider is `cfg.provider`.

- [ ] **Step 1: Failing test** `test_search_fees_are_charged`: fake client with `last_searches = 2`, tokens 1000/100, Claude prices 2/10, search 10.00 → ledger row cost `2*10_000 + 2_000 + 1_000` micro.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS with existing runs tests.

### Task 4: Free phone and address

**Files:**
- Modify: `src/gambit/outreach/htmlparse.py` (keep `tel:` hrefs in `Page.phones: list[str]`, JSON-LD objects in `Page.jsonld: list[dict]`, read before scripts are skipped; invalid JSON ignored)
- Modify: `src/gambit/outreach/sources.py` (`Candidate` gains `phone: str = ""`, `address: str = ""`), `src/gambit/discovery/overpass.py` (record keeps `phone` from `phone`/`contact:phone`)
- Create: `src/gambit/outreach/details.py`
- Test: `tests/test_outreach_details.py`

**Interfaces:**
- Produces: `Contact(value: str, label: str, source_url: str, how: str)`; `Details(phones: list[Contact], addresses: list[Contact], background: dict, checked: list[str])` with `to_json() -> str` and `missing() -> list[str]` (`"phone"`, `"address"`); `free_details(pages: list[Page], cand: Candidate) -> Details`; `normalize_phone(text) -> str` (10 US digits or "").

- [ ] **Step 1: Failing tests**: `test_jsonld_business_gives_phone_and_address`, `test_tel_link_gives_phone`, `test_contact_page_text_gives_address` (US street pattern), `test_map_record_fills_what_the_site_lacks` (how `"OpenStreetMap"`), `test_two_locations_are_labelled` (labels `"Main"`, `"Second location"`), `test_same_number_written_twice_is_kept_once`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS plus `tests/test_outreach_*.py`.

### Task 5: Verified gap fill

**Files:**
- Modify: `src/gambit/outreach/details.py`
- Test: `tests/test_outreach_details.py` (add)

**Interfaces:**
- Consumes: `ClaudeClient.find_details` result (Task 2), `Details` (Task 4).
- Produces: `GAP_PROMPT` (asks for lines `PHONE: <value> | LABEL: <Main or Second location> | SOURCE: <url>` and `ADDRESS: ...`, from the allowed sources only, "NONE" when not found); `apply_gap_fill(details: Details, org: str, own_domain: str, raw: dict) -> Details`; `ALLOWED_SOURCE_HOSTS` (google.com/maps business, yelp.com, bbb.org, openstreetmap.org, plus `own_domain`, any host containing "chamber", any `*.gov`/state registry host).
- Rule: accepted only when the source host is allowed, a citation with that URL has `cited_text` containing the value (phone by digits, address by street number plus first street word) and the business name (case-insensitive, without Inc/LLC/Co). Anything missing after this gets `checked` = `["their website", "OpenStreetMap", "web search"]`.

- [ ] **Step 1: Failing tests**: `test_cited_phone_with_name_is_accepted`, `test_directory_page_without_the_name_is_rejected`, `test_host_not_allowed_is_rejected`, `test_phone_matches_by_digits_whatever_the_format`, `test_none_reply_marks_not_published`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.

### Task 6: Background in the fit check

**Files:**
- Modify: `src/gambit/outreach/fit.py` (`FIT_PROMPT` asks for `background`: up to 3 sentences, each with a word-for-word quote; schema adds `background: [{"text","quote"}]`; `FitResult.background: list[FitReason]`, kept only when quote found on a page and no `INJECTION_RE` hit)
- Test: `tests/test_outreach_runs_ai.py` (add) or `tests/test_outreach_fit.py` if it exists

- [ ] **Step 1: Failing tests** `test_background_kept_only_with_a_page_quote`, `test_background_with_planted_instructions_is_dropped`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement** (update `FakeAssessor` replies to include `"background": []`). **Step 4: Run** — PASS.

### Task 7: Store and run wiring

**Files:**
- Modify: `src/gambit/outreach/store.py` (`SCHEMA_VERSION = 3`; `_V3_CHANGES` adds `prospects.details TEXT NOT NULL DEFAULT '{}'`; v1→v3 and v2→v3 additive in one transaction; `set_prospect_details(owner_id, prospect_id, details_json)`; `prospect()`/`prospects()` return `details` parsed)
- Modify: `src/gambit/outreach/runs.py` (free details for every prospect; background from fit; gap fill via `deps.detailer.find_details` only for qualified, metered with `max_searches=3`; candidate search only when map found fewer than `3 * inputs.count`; feed text says "Claude" or "OpenAI" from `cfg.provider`); `RunDeps.detailer: Any = None`; `fill_details(owner, prospect, *, store, deps, meter)` reused by approve
- Modify: `src/gambit/web/outreach_routes.py` (approve: `runs.fill_details` before `make_draft`)
- Test: `tests/test_outreach_store.py` (add v2→v3 test), `tests/test_outreach_runs_ai.py` (add)

- [ ] **Step 1: Failing tests**: `test_v2_store_gains_details_column` (create v2 file from `_SCHEMA_V1`+`_V2_CHANGES`, open, `user_version == 3`, old rows kept), `test_qualified_prospect_gets_gap_fill_others_do_not` (fake detailer counts calls == qualified count), `test_every_prospect_card_has_no_blank_field` (each stored `details` has a phone and address or `checked`), `test_map_short_runs_claude_search_map_plenty_does_not`, `test_approving_held_prospect_fills_details`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** all `tests/test_outreach_*.py` — PASS.

### Task 8: App, card, server script, docs

**Files:**
- Modify: `src/gambit/web/app.py` (`outreach_deps`: `ClaudeClient` when `cfg.ai.provider == "claude"`, used as writer, searcher, assessor and detailer; OpenAI path unchanged, detailer None)
- Modify: `src/gambit/web/templates/work_outreach_run.html` (prospect card: Phone, Address, Background lines with a small "source" link; muted "Not published (checked: ...)")
- Create: `deploy/set-claude.sh` (hidden prompt for the key; appends `GAMBIT_OUTREACH_AI=claude`, `ANTHROPIC_API_KEY`, model, prices 2.00/10.00, `GAMBIT_OUTREACH_RUN_MAX_USD=3.00`; refuses if already set; key pattern `^sk-ant-[A-Za-z0-9_-]{20,}$`)
- Modify: `deploy/env.example`, `docs/deploy-lightsail.md`, `docs/free-week-runbook.md` (none), `docs/brain/02 Decisions.md`, `docs/brain/03 Status.md`
- Test: `tests/test_outreach_web.py` (add)

- [ ] **Step 1: Failing tests** `test_claude_settings_build_a_claude_client` (app config with Claude env: deps writer is `ClaudeClient`), `test_card_shows_details_and_not_published` (page contains the phone, "Not published (checked:" and no dash in the new copy).
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Full suite** `python -m pytest -q` in the background (about 8 minutes) — all pass.
- [ ] **Step 6:** Independent review on the most capable model, one fix pass, suite green; ask the owner before commit, push and deploy.
