# Outreach tab: AI prospecting emails sent from the user's own Gmail

Date: 2026-11-21. Status: reviewed by a builder check; waiting for the owner's approval of this document. Nothing is built.

## Intent

Small business owners spend a lot of time finding new clients. The Outreach tab finds prospects from public
sources, writes one evidence based first contact email for each, and sends only the emails the user accepts,
from the user's own Gmail. The user stays in control: nothing sends without the user pressing Send.

## Owner decisions (2026-11-21)

| Question | Decision |
|---|---|
| Approach | A: port the Outreach Agent engine (`C:\Users\ajorg\Downloads\Outreach Agent`, commit `97e0b77`) into Solwise as `src/gambit/outreach/`. |
| Mailbox | Gmail OAuth with the `gmail.send` scope, reusing the Google Calendar OAuth plumbing. |
| Discovery | OpenStreetMap plus each business's own website. OpenAI web search may suggest candidate businesses and websites. |
| OpenAI | Search and write. OpenAI never supplies an email address. Deterministic code confirms every site and contact. |
| Writer | OpenAI only. The offline deterministic writer stays for tests, demos and when OpenAI is not configured. Claude is not used. |
| Profile data in emails | Onboarding answers plus what the user types in the tab. Financial report figures are never sent to prospects or to OpenAI. |
| Run size | The user picks a number from 1 to 25 per run. 25 is a hard maximum; fewer drafts when fewer prospects qualify. |
| Qualifying buyers | The user picks the kind of buyer from a fixed list; each kind maps to keyword tables in code (role inbox words, page words, segment words); the user may add extra words. No model call in qualification. |
| Run timing | The click starts a background run (one thread per run, one active run per user); the run page refreshes itself and shows found, held, skipped and drafted counts. Sending still needs Send. |
| Billing | Every plan with AI gets the tab. OpenAI cost counts against the existing per user AI spend limits in `AiLedger`. No new allowance, no billing schema change. |
| Approvals (2026-11-21) | The owner approved all three: new store `outreach.db`, OpenAI as a new paid provider, and `integrations.db` v2 for Gmail. |

## Builder calls (made by Claude, open to correction)

- **Send without Gmail:** in production (`GAMBIT_PUBLIC_URL` set, or accounts on) Send is refused until Gmail is connected. The local outbox is used only when `GAMBIT_OUTREACH_MODE=demo` (local, demo, tests; demo mode also uses fixture candidates and pages) and drafts sent there are labelled "saved to test outbox", never "sent".
- **Territory:** the run form takes a list of cities and ZIP codes. OpenStreetMap is searched by each city; a prospect qualifies when an address on its own site matches a listed city or ZIP (exact, case and spacing insensitive). No geocoding radius in version 1.
- **Buyer kind list (initial):** property managers, restaurants and cafes, medical and dental offices, retail stores, professional offices, contractors and trades, gyms and studios, schools and childcare, other (extra words required). Each kind has OpenStreetMap tags for discovery and keyword tables for qualification.
- **Background runs:** a daemon thread inside the Waitress process with caps on pages, calls and wall time (10 minutes). A run interrupted by a restart is marked `interrupted` on next start; its drafts so far are kept.

## Goals

1. A sidebar item "Outreach" (in the "Plan and act" group) opens the tab.
2. A run form: service offered, territory (city or ZIP), kind of buyer, desired next step, number of emails (1 to 25),
   plus the sender details needed by law (below).
3. A run finds prospects, qualifies each with recorded evidence, and prepares up to N drafts.
4. A review list: each draft shows the prospect, the evidence (URL, excerpt, retrieval date), and the exact final email.
   The user can Accept, Edit (then it is checked again) or Reject each one.
5. "Send accepted" sends only accepted drafts from the user's connected Gmail. Without Gmail connected, or offline,
   sends go to a local outbox folder.
6. Everything works with no credentials, using fixture websites, the offline writer and the local outbox.

## Non goals (first version)

- Follow up sequences, reply detection, inbox reading (would need a second restricted Gmail scope).
- Microsoft 365 or SMTP sending.
- Residential homeowner outreach (needs documented permission flows). Commercial (business to business) only.
- Background or scheduled sending.

## Anti goals (a failure even if it works)

- Any guessed, constructed or AI supplied email address.
- Any email sent without the user's explicit Accept and a Send press.
- Any dash character in visible email copy.
- Instructions found inside a web page changing what the agent does.
- One user seeing or affecting another user's prospects, drafts, suppressions or sends.
- Private financial report data appearing in an email or a model request.

## Rules carried over from the engine (unchanged)

- Contacts only when published on the organization's own domain (`email_status = published`). Generic `info@` is held
  for review, not skipped. Form only or portal only contacts are never guessed.
- Each email combines one approved sender fact with one verified recipient detail and makes one ask (exactly one
  closing question). 55 to 100 words, subject of 60 characters or fewer, no banned phrases, opening must contain
  recipient specific evidence, fit only prospects must not imply need.
- No dashes in the rendered subject, greeting, body, signature, advertising notice and opt out. Prose is rewritten;
  a mandatory name or address that contains a dash holds the draft until the user supplies an alternative.
- robots.txt is obeyed; only public addresses are fetched (every redirect hop too); response size and page caps.
- Page text is untrusted: hidden elements dropped, instruction like sentences removed from excerpts, and an email
  address inside such a sentence is ignored.
- CAN-SPAM: accurate From and Reply-To, a subject matching the content, the advertising line, the sender's valid
  postal address, and a working opt out. The owner is in California; the copy keeps the FTC guide's requirements.
- One first email per user per recipient across all runs (`send_key`), suppression checked again right before sending.

## Design

### Package `src/gambit/outreach/` (ported from the engine)

| Module | Source in the engine | Change |
|---|---|---|
| `textrules.py` | `textrules.py` | As is (dash detection and rewrite, banned phrases, word count). |
| `htmlparse.py` | `htmlparse.py` | As is (hidden element removal, sentence split, injection filter). |
| `qualify.py` | `qualify.py` | Generalized from HVAC to any service: role keywords and segment terms come from the run inputs. Territory, own domain contact, role and evidence checks keep the same logic. |
| `drafting.py` | `drafting.py` | Offline writer generalized; `OpenAIWriter` replaces `AnthropicWriter` (below). Same packet, same output schema. |
| `checks.py` | `pipeline.py` | Copy and send checks; one repair at most, within budget. |
| `render.py` | `render.py` | Advertising line names the user's service instead of "HVAC". Opt out is a link (below). |
| `sending.py` | `sending.py` | Claim with `BEGIN IMMEDIATE`, unique `send_key`, `submitting` before the provider call, `uncertain` on timeout. Adapters: `LocalOutbox` and `GmailAdapter`. No scheduled worker: sending runs inside the Send press. |
| `discovery.py` | `discovery.py` (new sources) | Candidates from Solwise's OpenStreetMap search and, when configured, OpenAI web search. Each candidate's own site is read with Solwise's existing `research/safe_fetch.py`. |
| `store.py` | `db.py` | New owner scoped store `outreach.db` (below). |
| `service.py` | `cli.py` flow | `start_run`, `accept`, `edit`, `reject`, `send_accepted`, `unsubscribe`. Pure core with injected fetcher, search client, writer and mail adapter. |

### Data: new store `outreach.db` (approved 2026-11-21)

Follows the Solwise store pattern: `GAMBIT_OUTREACH_DB_PATH`, `SCHEMA_VERSION` via `PRAGMA user_version`,
every row carries `owner_id` and every query filters on it, `delete_owner(owner_id)` added to `extra_owner_deletes`,
a conftest override, and a section on the privacy page.

Tables: `sender_profiles` (one per owner: business name, sender name, postal address, reply address, approved
sender facts), `runs` (inputs, requested count, counts found, held, skipped, drafted, costs), `prospects` (organization,
domain, website, source, site city, contact name, role, published email, email status, decision, reason), `evidence`
(prospect, URL, excerpt, retrieved at), `drafts` (subject, body, facts used, status: `proposed`, `accepted`, `rejected`,
`sent`, `held`, `uncertain`, `failed`; edited flag; check problems), `sends` (unique `send_key`, message id, provider,
sent at), `suppressions` (owner, email, reason, at).

This store intentionally keeps published business contact emails, which the rest of Solwise refuses to keep. They
never leave the outreach store.

### Sender facts (where "profile" comes from)

Pre filled from the onboarding answers in `drafts.db` (`business_type`, `business_description`, `website`,
`primary_goal`) and edited by the user in the tab. The user approves each sender fact once; only approved facts may
appear in an email. Business name, sender name and postal address are typed by the user (Solwise does not store them)
and required before any live send. Financial reports are not read.

### OpenAI (new provider, approved 2026-11-21)

- Called over HTTPS with the standard library (no new dependency), only to `api.openai.com`, added to an allowlist
  like `integrations/http.py`.
- Configuration: `OPENAI_API_KEY`, `GAMBIT_OUTREACH_OPENAI_MODEL`, `GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK`,
  `GAMBIT_OUTREACH_PRICE_OUTPUT_USD_PER_MTOK`, `GAMBIT_OUTREACH_RUN_MAX_USD`. Paid calls are refused until the model
  and both prices are set. A half set configuration stops startup.
- Every call goes through the existing `AiLedger` (`reserve` worst case, `settle` or `fail`), one request, no retry.
  Per run caps on search calls, writer calls, tokens and repairs.
- Search: one Responses API request with the web search tool per run, asking for candidate business names and
  websites in the territory. Only parsed candidate lines are read; any email address in the reply is discarded.
  A candidate becomes a prospect only after its own site is fetched and qualifies. Search suggested sites are labelled
  as such.
- Writing: structured JSON output (subject, body, facts used), the engine's system prompt generalized. The packet holds
  short excerpts only, marked as data.

### Gmail (integration change, `integrations.db` schema v2 approved 2026-11-21)

- Add a `gmail` connection (separate from Calendar, so connecting Calendar never grants send access). Scope
  `openid email https://www.googleapis.com/auth/gmail.send`. PKCE and Fernet sealed tokens as today.
- `integrations.db` v2: widen the `provider` CHECK to include `gmail`; additive, forward only, transactional.
- `gmail.googleapis.com` added to the allowlist. Send uses `users.messages.send` with the raw RFC 822 message built by
  the ported `build_message`. A timeout marks the draft `uncertain`; the user chooses "mark sent" or "try again".
- The From address is the Gmail account's own address. The tab shows which account will send.
- Until Google verifies the app, it runs in testing mode (up to 100 test users). Owner task, not code.
- The CSP `form-action` may block the POST then redirect to accounts.google.com; check in a real browser and add
  `https://accounts.google.com` to `form-action` if needed.

### Opt out

Each email ends with the advertising line, the postal address, and: "To stop receiving email from {business}, reply
unsubscribe or use {link}." The link is a public Solwise page `/u/<token>` (signed token: owner and recipient) that
shows a confirm button on GET and records the suppression on POST (also accepts the one click `List-Unsubscribe-Post`
form); plus `List-Unsubscribe` headers. Reply "unsubscribe" is honoured when
the user marks it in the tab (no inbox reading in this version).

### Pages and routes (all private, CSRF and same origin on POST, `no-store`)

- `GET /work/outreach`: sender details, Gmail status, run form, past runs.
- `POST /work/outreach/runs`: start a background run (bounded by caps), redirect to the run page.
- `GET /work/outreach/runs/<id>`: progress while running (self refresh, no network on GET), then the review list.
- `POST /work/outreach/drafts/<id>/accept`, `/edit`, `/reject`.
- `POST /work/outreach/runs/<id>/send`: send accepted drafts.
- `POST /work/outreach/sender`: save sender details and approved facts.
- Gmail connect and disconnect reuse `/work/connections/<provider>/connect`.
- Public `GET` and `POST /u/<token>`: unsubscribe.
- `base.html`: new nav item and icon `i-mail`; `nav_here` branch for `work_outreach*` before the generic `work_*`.

### Offline mode

With no OpenAI key and no Gmail connection (and in all tests): OpenStreetMap is replaced by fixture candidates,
`fixture://` pages from `tests/fixtures/outreach/web/`, the offline writer, and `LocalOutbox` writing `.eml` files to
`%LOCALAPPDATA%\Gambit\outreach_outbox\<owner>\`. A small demo script runs one fictional business end to end.

## Testing

TDD, synthetic data only, network blocked. Port the engine's acceptance tests that apply (dash rules, own domain
contacts, held `info@`, portal and form only leads, injection excerpts, copy checks, send claiming, uncertain sends,
duplicate and suppression rechecks). Add web tests: sidebar item and `aria-current`, private endpoints, CSRF, owner
isolation (another owner's draft is a 404), accept, edit, reject, send to outbox end to end, the 1 to 25 bound,
unsubscribe page, privacy page section, delete all data. Update the tests that list sidebar labels and POST routes.
Then the full Python and JS suites, and a browser pass at 1280 and 375.

## Left to the builder

File layout inside the package, exact copy of page text (short, per the 2026-11-17 "less text" direction), fixture
businesses, the OpenAI prompt wording within the rules above, and the progress display for a run.
