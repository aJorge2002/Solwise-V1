# Outreach on Claude, with complete prospect details (design, 2026-11-23)

## Intent

The owner has Claude API credits and no OpenAI credits, so the Outreach tab's AI moves to Claude (Sonnet 5.5 by default).
At the same time every prospect becomes a complete lead: phone number, street address and a short background, never a
blank field. Outreach is meant to be top level: leads must look finished. Cost must stay low ("same results, less
money"): paid AI only does what free steps cannot.

## Goals

- Outreach's five AI jobs (find businesses, read the owner's site, judge fit, write, repair) run on Claude through
  Anthropic's official Python SDK (`anthropic`), model from settings, default `claude-sonnet-5-5`.
- Each prospect shows: phone(s), street address(es) (both labelled when a business lists two: "Main", "Second
  location"), and a 2 to 3 sentence background (what they do, how long, who runs it, anything notable), each with its
  source link.
- No blank fields: a value that truly cannot be found reads "Not published (checked: their website, OpenStreetMap,
  web search)".
- About 7 to 8 cents per finished lead on Sonnet 5.5 (estimate, to be replaced by a measured number).

## Non-goals and anti-goals

- No email address ever comes from the AI (unchanged rule: emails only from the business's own site).
- Never a made-up phone or address. A wrong number on a lead is worse than "Not published". Every phone and address
  must be traced to a source that contains it.
- No change to how drafts are checked or sent, to suppressions, or to the per-user AI limits.
- OpenAI is not removed: it stays selectable for when the owner has OpenAI credits.

## Approaches considered

1. **Claude client beside the OpenAI one, chosen by a setting (picked).** A new `claude_client.py` with the same five
   methods plus one gap-fill method; `runs.py` keeps calling the same interface. Least change, easy rollback.
2. Replace OpenAI outright. Simpler code, but no way back if Claude credits run out.
3. One Claude "agent" per prospect doing everything with search. Fewer moving parts in code, but pays for search on
   every prospect (about 15 to 20 cents a lead) and loses the free steps. Rejected on cost.

## The workflow (per run)

1. **Find businesses (free first).** OpenStreetMap as today; its records now also keep `phone`/`contact:phone` and the
   address. Claude web search only tops up (one call, `max_uses` 3).
2. **Rules first (free).** Unchanged `qualify`: out of area, no usable inbox, already contacted: no AI is paid for.
3. **Read their website (free).** Page parsing now also keeps `tel:` links and JSON-LD `LocalBusiness`/`Organization`
   data (telephone, address). Free extraction fills phone and address from: JSON-LD, `tel:` links, contact/footer text
   (US phone and street address patterns), and the OpenStreetMap record.
4. **One Claude call: fit plus background** (effort `low`). The existing fit prompt and schema gain a `background`
   (2 to 3 sentences) with supporting quotes. As with fit reasons today, a background sentence is kept only when its
   quote appears word for word on a page that was read.
5. **Gap fill, only for qualified prospects still missing a phone or address** (effort `low`, web search `max_uses` 3).
   Plain-text answer in fixed lines (`PHONE: ... | LABEL: ... | SOURCE: url`). A value is accepted only when the same
   digits (phone) or street number plus street name (address) appear in the `cited_text` of a search citation from that
   source. Anything not verified becomes "Not published (checked: ...)".
6. **Write the email** (effort `medium`), as today, with the new facts available to the packet.

## Claude specifics

- SDK: `anthropic` added to `pyproject.toml` dependencies. Client built with the key, `timeout=90`, `max_retries=1`.
- Requests: `client.beta.messages.create` with `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`
  (a declined request is retried on a fallback model inside the same call), `output_config={"effort": ...}`. No
  `thinking` parameter (Sonnet 5.5 runs adaptive), no forced `tool_choice`, no `temperature`.
- Structured jobs (fit plus background, site profile, write) use `output_config.format` JSON schema. Search jobs
  (candidates, gap fill) return plain text and are parsed, because citations are needed for verification and citations
  cannot be combined with `output_config.format`.
- Web search tool: `{"type": "web_search_20260209", "name": "web_search", "max_uses": 3}`.
- Error codes stay the same as today: auth, rate, timeout, network, malformed, truncated (`stop_reason` `max_tokens`),
  refused (`stop_reason` `refusal`).
- Caching: top-level `cache_control` on requests whose fixed part is long enough to cache; the prompts are short, so this
  may save little; it is kept only if `cache_read_input_tokens` shows hits in the live test.

## Money

- The ledger charges tokens at the configured prices plus web searches at
  `GAMBIT_OUTREACH_SEARCH_USD_PER_1000` (default 10.00). A call's reservation includes `max_uses` searches.
- The per-run cap stays `GAMBIT_OUTREACH_RUN_MAX_USD` (default 1.00); live is set to 3.00 so a 25-draft run finishes.

## Settings (fail closed, as today)

- `GAMBIT_OUTREACH_AI` = `claude` or `openai` (default: `openai` when the OpenAI settings are set, for existing servers).
- Claude: `ANTHROPIC_API_KEY`, `GAMBIT_OUTREACH_CLAUDE_MODEL` (e.g. `claude-sonnet-5-5`), and the existing
  `GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK` / `..._OUTPUT_...` (2 and 10 for Sonnet 5.5). Set together or not at all.
- The key goes on the server through a hidden prompt script (like `set-email.sh`); never in chat or logs.

## Storage

`outreach.db` v2 to v3 (owner approves schema changes; approved 2026-11-23 with this design): one additive column
`prospects.details TEXT NOT NULL DEFAULT '{}'` holding `phones` and `addresses` (each `{value, label, source_url, how}`),
`background` (`{text, sources}`), and `checked` (where a missing value was looked for).

## Screen

The prospect card in Outreach review shows Phone, Address and Background under the business name, each with a small
source link; "Not published (checked: ...)" in muted text when not found. Plain words, no dashes in page copy.

## Calls made after the builder check (Claude's calls, for the owner to check)

1. **Whose word counts for a gap-filled phone or address.** Accepted only from: the business's own domain, its Google
   Business listing, Yelp, BBB, the local chamber of commerce, a state business registry, or OpenStreetMap; and the
   citation's `cited_text` must also name the business (its name, ignoring case and "Inc/LLC"). A multi-business
   directory page without the name next to the number never counts. Why: matching digits alone does not prove the
   number belongs to this business.
2. **Prices per provider.** Claude has its own `GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK` / `..._OUTPUT_...`;
   OpenAI keeps the existing ones. `GAMBIT_OUTREACH_AI` defaults to whichever provider is fully set; when both are,
   it must be set (startup stops otherwise). Each provider's set is checked on its own (fail closed).
3. **Which prospects get complete details.** Free details (site, map) for every prospect. Paid gap fill runs in the run
   for qualified prospects, and for a held prospect when the owner approves it. Skipped prospects show what was found
   free, with no paid fill.
4. **Drafts.** The new details are for the owner's lead card only; the email packet and its checks are unchanged (the
   fit angle already carries the "why them").
5. **Live reasoning feed.** Requests send `thinking: {"type": "adaptive", "display": "summarized"}` so the run feed keeps
   its short reasoning summaries (`last_summary`), still filtered for planted instructions.
6. **Search top up.** Claude's candidate search runs only when OpenStreetMap finds fewer than 3 times the requested
   number of drafts.

## Left to the builder

- Exact US phone and address patterns, and how JSON-LD is pulled before scripts are skipped.
- How the existing tests' fake OpenAI client maps onto a fake Claude client.
- One live test after deploy, with the owner's OK: 2 drafts, measured cost replaces the estimate in the runbook.
