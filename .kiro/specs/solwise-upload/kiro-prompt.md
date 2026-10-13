# M5.2 Effortless upload from the dashboard (Kiro milestone prompt)

> **How to use this prompt.** Read all of it before doing anything. Then write your spec in
> `.kiro/specs/solwise-upload/` (`requirements.md`, `design.md`, `tasks.md`), built from sections 3 to 9 here,
> and **show it to the owner before writing any product code**. After approval, build task by task (section 9),
> test first. Stop at the end and report (section 12).

---

## 0. Preconditions (check them, don't assume)

- M5.1 is accepted by the owner (2,958 passed, 1 skipped; Node 10; 35 guard tests). Its mutation table is waived. Check that `python -m pytest tests/test_solwise_declutter.py -q` passes 35 tests; if not, a mutated file may be left behind, so stop and report.
- **Work in single passes.** No background loops, no automatic reviewer-coder iterations and no polling scripts. Run a command, read its result, move on. Stop at each checkpoint (the spec, then the final report) and wait.
- **Baseline before any change:** `python -m pytest -q` (expect 2,958 passed, 1 skipped, 0 failed) and `node --test tests/js/public.test.cjs` (expect 10 passed). If either is not green, stop and report.
- **Read:** `HANDOFF.md`, `docs/brain/00 Overview.md`, `01 Architecture Rules.md`, `02 Decisions.md`, `03 Status.md`, `05 Financial Analysis.md`, `src/gambit/books_import/contracts.py`, `src/gambit/books_import/importer.py`, `src/gambit/web/financials.py`.

---

## 1. Objective and success criteria

**Objective.** A signed-in owner uploads their business's profit-and-loss file **from the dashboard**. They check how it was read and answer any questions **on one page, without attaching the file again**, then see the results. Business search is **paused**: it stays visible and says it is on the way. The whole product gets simpler.

**Success criteria (each one is testable):**

| # | Criterion |
|---|---|
| S1 | From the dashboard to a saved report takes **3 screens**: Dashboard -> Check your data -> Report. |
| S2 | The file is attached **once**. Answering questions, changing a line's category and analysing never ask for it again. |
| S3 | Before anything is saved, the owner sees: a preview of their file, how every line was read, every problem, and every question. |
| S4 | The units question shows a **real cell from their file** and what it means in dollars under each choice. |
| S5 | Nothing is saved until "Looks right, analyse" succeeds. Cancel deletes the held file. |
| S6 | The held file lives **in memory only**, for **at most 15 minutes**, for **that account only**. |
| S7 | Business search makes **no** map or geocoding request while paused, and says it is on the way. |
| S8 | Every page that talks about the uploaded file says what really happens to it. |
| S9 | The engine, the importer's logic, the database and authentication are unchanged. |

---

## 2. Today versus after

**Today: six steps, and the file is re-attached for every round of questions.**

```mermaid
flowchart LR
    A[Explore: search the map] --> B[Save the business] --> C[Your businesses list] --> D[Research page]
    D --> E["Financial analysis: upload<br/>(choose units first)"]
    E -->|questions| F["Answer + attach the SAME file again"]
    F -->|more questions| F
    F --> G[Report page]
    G --> H[Business diagnosis page]
```

**After M5.2: three screens, one attach.**

```mermaid
flowchart LR
    A["Dashboard<br/>upload card"] -->|"Upload and check<br/>(file attached once)"| B["Check your data<br/>preview · lines · problems · questions"]
    B -->|"Save answers<br/>(file stays on server)"| B
    B -->|"Looks right, analyse"| C["Report<br/>(existing page)"]
    B -->|"Cancel and delete file"| A
```

---

## 3. Owner decisions (approved 2026-10-11; record each in `docs/brain/02 Decisions.md`)

| ID | Decision | Why |
|---|---|---|
| D1 | **The server holds the uploaded file briefly.** In memory only, at most 15 minutes from upload, for the uploading account only. It is deleted when the analysis is saved, on cancel, when a replacement is uploaded, at 15 minutes, or when the app restarts. It is never written to disk, never logged and never sent to the AI. **Supersedes** the 2026-10-10 decision "uploaded files are processed in memory and never stored". | Re-attaching the file for every answer made upload painful. A short, in-memory, owner-only hold removes that without keeping data. |
| D2 | **A "Check your data" page appears after every upload,** before anything is saved. | The owner must see and be able to correct how their file was read. That is the trust step. |
| D3 | **Business search is paused.** Menu and buttons stay visible with a "Soon" tag and an "on the way" panel. No map or geocoding request can run while paused. | Today's goal is upload. Search will return later. |
| D4 | **"More is on the way" messages are allowed** for business search and for more document types. This replaces M5.1's "no coming soon" copy rule for these two topics only. | The owner wants people to know what is coming. |
| D5 | **Results stay on today's report page** (`/financials/reports/<id>`). The six-category grid and citing the original file's rows are the next milestone (it needs an approved books.db migration). | Keeps this milestone to the upload workflow. |
| D6 | **The importer and engine are used exactly as they are.** All new behaviour lives in the web layer. | `books` and `books_import` need approval to change. |
| D7 | **The dashboard is the home of upload.** `/workspace` becomes "Dashboard", with the upload card first. | "Upload documents effortlessly in the dashboard" is the goal. |

---

## 4. Workflow (the heart of this milestone)

### 4.1 The owner's journey, including every branch

```mermaid
flowchart TD
    H["Home page<br/>'Upload your statement'"] --> SI{Signed in?}
    SI -->|no| L["Sign in"] --> DB
    SI -->|yes| DB["Dashboard<br/>upload card first"]
    DB -->|"choose file + Upload and check"| UP{"POST /financials/upload<br/>checks"}
    UP -->|"empty, too big, Excel/PDF, not .csv"| DBP["Dashboard with the problem<br/>nothing held"]
    UP -->|"saved-analyses limit reached"| DBP
    UP -->|"importer REJECTS the file<br/>(unreadable, unknown layout)"| DBP
    UP -->|"held store full (20)"| DBP
    UP -->|ok| HOLD["File held in memory<br/>15-minute clock starts"]
    HOLD --> CK["Check your data"]
    CK -->|"Save answers<br/>(units, questions, Change)"| SET["Re-read the held file<br/>with the answers"]
    SET -->|"invalid or forged answer"| CKE["Check page with the error<br/>nothing changed"]
    SET --> CK
    CKE --> CK
    CK -->|"Looks right, analyse"| AN{"Still blocked?<br/>units missing / required question /<br/>must-fix problem"}
    AN -->|yes| CKE
    AN -->|no| ENG{"Engine accepts?"}
    ENG -->|"engine blocks"| CKB["Check page: engine problems<br/>as Must fix, nothing saved,<br/>file still held"]
    CKB --> CK
    ENG -->|"saved (or exact duplicate)"| DEL["Held file deleted"] --> AI{"AI box ticked?"}
    AI -->|yes| EXP["Existing AI explanation<br/>(ledger, consent)"] --> RP
    AI -->|no| RP["Report page<br/>'Upload a newer statement' link"]
    CK -->|"Cancel and delete file"| CAN["Held file deleted"] --> DBN["Dashboard: 'Your file was deleted. Nothing was saved.'"]
    CK -.->|"15 minutes pass, restart,<br/>or a newer upload"| GONE["Check isn't available (404)<br/>'Upload it again'"]
```

### 4.2 What happens between the browser, the routes and the store

```mermaid
sequenceDiagram
    autonumber
    actor O as Owner (browser)
    participant R as Flask routes (web/financials.py)
    participant H as HeldUploads (memory)
    participant I as Importer (books_import, unchanged)
    participant E as Engine + store (books / books_store, unchanged)

    O->>R: POST /financials/upload (file, business name, csrf)
    R->>R: same origin + CSRF + check_upload + report cap
    R->>I: import_statement(bytes, currency=USD, unit_scale=None)
    alt REJECTED
        R-->>O: 422 dashboard with problem (nothing held)
    else readable
        R->>H: hold(owner, business, label, filename, bytes)
        H-->>R: upload_id (replaces this owner's older one)
        R-->>O: 303 to /financials/check/<upload_id>
    end
    O->>R: GET /financials/check/<upload_id>
    R->>H: get(owner, upload_id)
    R->>I: settle(bytes, units, answers, category changes)
    R-->>O: 200 Check your data (preview, lines, problems, questions)
    loop until nothing blocks
        O->>R: POST /financials/check/<id>/answers (unit_scale, ans:, txt:, cat:)
        R->>R: validate each answer against the CURRENT questions and lines
        R->>H: update(owner, id, units, answers, changes)
        R-->>O: 303 back to the check page (or 400 with the error)
    end
    O->>R: POST /financials/check/<id>/analyse (ai_consent?)
    R->>I: settle(...) and confirm READY, units chosen, nothing blocking
    R->>E: analyze_and_save(owner, workspace, canonical_csv, label)
    E-->>R: report_id (or blocked issues)
    R->>H: discard(owner, id)
    R-->>O: 303 to /financials/reports/<report_id>
```

### 4.3 Life of a held file

```mermaid
stateDiagram-v2
    [*] --> Held: upload accepted
    Held --> Held: Save answers (re-read)
    Held --> Held: engine blocked on analyse (nothing saved)
    Held --> Deleted: analysis saved or duplicate found
    Held --> Deleted: Cancel and delete file
    Held --> Deleted: same owner uploads a newer file
    Held --> Deleted: 15 minutes after upload (checked on every access)
    Held --> Deleted: app restarts (memory only)
    Deleted --> [*]
    note right of Held
        memory only, never on disk
        visible to its owner only
        never logged, never sent to the AI
    end note
```

### 4.4 Settling answers (each time the check page is built)

The held record stores **units**, **answers** (question id -> value) and **category changes** (label as written -> category). "Settling" turns them into importer options. It reuses today's round logic in `_import_with_answers` (`web/financials.py`), with the bytes coming from the store instead of a re-attached file.

```mermaid
flowchart TD
    S0["options = ImportOptions(currency=USD,<br/>unit_scale=held.unit_scale,<br/>category_overrides=held.category_changes)"] --> S1["result = import_statement(held.data, options)"]
    S1 --> S2{"Any stored answer whose<br/>question appears in this round?"}
    S2 -->|no| S5
    S2 -->|yes| S3["apply them with options_with_answers()<br/>(validated as today)"]
    S3 --> S4{"round < MAX_ANSWER_ROUNDS (6)?"}
    S4 -->|yes| S1
    S4 -->|no| S6["error: answers could not be settled<br/>(show on check page)"]
    S2 -.-> S5["Stored answers whose question no longer appears<br/>are dropped from the record (not an error):<br/>an earlier answer made them unnecessary"]
    S5 --> S7["return result + the answers actually applied"]
```

**Two different checks, on purpose:**
- **At POST time** (`/answers`), every submitted answer must belong to a question on the page *now*, and every `cat:` key to a line on the page now. Anything else is a forged or stale form: refuse it with 400 and change nothing.
- **At settle time**, a stored answer that stopped being asked is quietly dropped. Questions can disappear because of other answers.

### 4.5 When "Looks right, analyse" is enabled

```mermaid
flowchart TD
    A{"Units chosen?"} -->|no| X["Disabled: 'Choose how the amounts are written.'"]
    A -->|yes| B{"File states units that differ<br/>from the choice?"}
    B -->|yes| X2["Disabled: Must fix 'Your file says thousands,<br/>you chose exact amounts.'"]
    B -->|no| C{"Any required question unanswered?"}
    C -->|yes| X3["Disabled: 'Answer the questions marked required.'"]
    C -->|no| D{"Any blocking importer issue?"}
    D -->|yes| X4["Disabled: 'Fix the problems marked Must fix.'"]
    D -->|no| E{"Importer status READY?"}
    E -->|no| X3
    E -->|yes| OK["Enabled"]
```

The server repeats **exactly the same checks** in `POST /analyse`. A disabled button is a convenience; the server is the rule.

### 4.6 The security gate on every new route

```mermaid
flowchart TD
    Q["Request to a /financials/check route"] --> P{"Accounts on?"}
    P -->|no| DIS["disabled_page() (as today)"]
    P -->|yes| U{"Signed in?<br/>(PRIVATE_ENDPOINTS, before_request)"}
    U -->|no| LG["Redirect to sign-in<br/>(POST returns to /workspace after)"]
    U -->|yes| M{"POST?"}
    M -->|yes| CS{"same origin + CSRF ok?"}
    CS -->|no| F403["403 (as today)"]
    CS -->|yes| G
    M -->|no| G{"held.get(owner, id)"}
    G -->|"unknown / expired / other owner's"| N404["404: This check isn't available"]
    G -->|found| OKR["handle; response is no-store"]
```

### 4.7 Paused search

```mermaid
flowchart LR
    X["GET /explore"] --> P{"state.search_paused?"}
    Y["POST /discover"] --> P
    P -->|yes| PANEL["'Business search is on the way' panel<br/>no geocoder, no Overpass, nothing saved"]
    P -->|no| OLD["today's search, unchanged"]
```

### 4.8 Navigation before and after

```mermaid
flowchart LR
    subgraph Before[Sidebar after M5.1]
      b1[Overview] --- b2[Find your business] --- b3[Your businesses] --- b4["Financial analysis (accounts on)"] --- b5["Data and attribution"] --- b6["Account (accounts on)"]
    end
    subgraph After[Sidebar after M5.2]
      a1[Dashboard] --- a2["Your analyses (accounts on)"] --- a3["Find your business · Soon"] --- a4["Data and attribution"] --- a5["Account (accounts on)"]
    end
    Before --> After
```

Public site: the top-nav button and the home-page button both become **"Upload your statement"** -> `/workspace`. A signed-out visitor goes to sign-in, then back to the dashboard.

---

## 5. Screens and exact copy

Use these strings exactly. `{…}` marks a value filled in at render time. Plain words, no slogans.

### 5.1 Dashboard (`/workspace`, `workspace.html`)
- Title: `Dashboard &middot; Solwise`. Eyebrow: none. h1: `Dashboard`.
- Lead: `Upload your profit and loss, check how it was read, and see what your numbers show.`
- **Upload card** (first section; also used on `/financials` through a shared partial `_upload_card.html`):
  - h2: `Upload your profit and loss`
  - File label: `Statement file (CSV)`. Hint: `Exported from QuickBooks, Xero or a spreadsheet. Up to {max_mb} MB.` Link: `Download a CSV template`.
  - Name label: `Business name (optional)`. Prefill: the account's most recent report `business_label`, else empty.
  - Button: `Upload and check`
  - Note: `Your file is held for up to 15 minutes while you check it, then deleted. Only the results are saved.`
- **Recent analyses:**
  - h2: `Your recent analyses`. The latest 5 for this account, each linking to its report, with date and label.
  - Empty: `No analyses yet. Upload a statement to create one.`
  - Link: `All analyses` -> `/financials`.
- **More on the way** (a card):
  - h2: `More on the way`
  - p1: `Today Solwise reads profit-and-loss CSV files. Coming next: sales and order exports (Square, Shopify, Stripe), bank statements, Excel files and PDFs.`
  - p2: `Business search is on the way too: you'll be able to find your business on the map and link it to your analyses.`
- **Accounts off:** the upload card and recent list are replaced by: `Uploading needs sign-in, and accounts are not set up on this computer.` The "More on the way" card stays.

### 5.2 Check your data (`/financials/check/<upload_id>`, new `check.html`)
- Title: `Check your data &middot; Solwise`. Eyebrow: `Step 2 of 3`. h1: `Check your data`.
- Lead: `This is how Solwise read {filename}. Nothing is saved until you choose “Looks right, analyse”.`
- **Summary** (a definition list):
  - `Layout`: one of the layout phrases in 6.4.
  - `Periods found`: `{label} ({start} to {end})`, comma-separated.
  - `Held until`: `{HH:MM} (15 minutes from upload)`.
  - Then a separate form with the button `Cancel and delete file`.
- **Questions:**
  - h2: `{n} question before analysis` / `{n} questions before analysis` / `No questions`.
  - **Units** (always first, required):
    - Legend: `How are the amounts written?`
    - Example: `Cell {ref} says {text}.` If none can be found, omit this line.
    - Options:
      - `Exact amounts — {text} means {dollars_1}`
      - `Thousands — {text} means {dollars_1000}`
      - `Millions — {text} means {dollars_1000000}`

      Without an example, use the M5.1 wording: `Exact amounts — 95,000 means $95,000`, and so on.
    - Declared by the file: `Your file says the amounts are in {words} (cell {ref}). Choose the same to continue.`
  - **Other questions:** the importer's `question` text, a `(required)` or `(optional)` tag, `Where in your file: {locations[:5]}`, and `Hint (not applied for you): {suggestion}`.
- **Preview:**
  - h2: `Your file, first 12 rows`. Caption: `Exactly as written. Cells longer than 40 characters are shortened.`
  - A table: a header row of column letters, a second header row of role tags (6.4), and a row-number column.
- **How each line was read:**
  - h2: `How each line was read`.
  - One group per category in importer display order (`DISPLAY_NAMES`), then `Left out`.
  - Each item: label as written · `rows {rows}` · basis phrase (6.4) · a `Change` select (all `OVERRIDE_VALUES` with their display names; current one selected).
- **Problems:**
  - h2: `Problems`. Groups `Must fix`, `Worth knowing`, `Notes`. Each item: the importer's message + `({ref})` when known. Empty: `No problems found.`
- One form wraps questions and changes. Its button: `Save answers`.
- **Analyse** (a separate form):
  - h2: `Analyse`
  - The AI checkbox with today's wording (from `financials.html`), unticked.
  - Button: `Looks right, analyse`
  - When disabled, the hint lists the reasons from 4.5.
- **Unavailable** (404, any reason):
  - Title and h1: `This check isn't available`
  - Text: `Files are held for 15 minutes, and only for the account that uploaded them. Upload the file again to start a new check.`
  - Button: `Go to the dashboard`.

### 5.3 Notices and problems
- After cancel: `Your file was deleted. Nothing was saved.`
- Held store full: `Too many files are being checked right now. Try again in a few minutes. Nothing was saved.`
- Answer refused: `That answer could not be used: {reason}. Nothing was changed.`
- Duplicate file: today's notice `You have already analyzed this exact file, so the saved report is shown.` (the held file is still deleted).

### 5.4 Paused search panel (`/explore` and `POST /discover` while paused)
- h1: `Business search is on the way`
- p: `Soon you'll be able to find your business on the map and link it to your analyses. You don't need it to get started: upload your statement now.`
- Button: `Upload a statement` -> `/workspace`.
- Sidebar item: `Find your business` followed by `<span class="nav-tag">Soon</span>`.

### 5.5 Public site and report page
- Top-nav button and home-page button: `Upload your statement` -> `/workspace`.
- Home "How it works" (`<h3>` texts in this order):
  1. `Upload your profit and loss`: `A CSV export from QuickBooks, Xero or a spreadsheet.`
  2. `Check how it was read`: `See every line Solwise read, answer any questions, and fix anything that's wrong.`
  3. `Review the results`: `Each finding shows its number, its formula and the rows it came from.`

  Add one line after the steps: `Business search and more document types are on the way.`
- Keep the M5.1 headline, subline, example card and "Every finding says how sure it is" section.
- Report page: a link at the top, `Upload a newer statement` -> `/workspace`.

### 5.6 Honest wording (replace every old claim)
| File | Old | New |
|---|---|---|
| `financials.html` (upload hint) | `The file is analyzed in memory and not kept.` | Removed; the upload card's note replaces it. |
| `financials.html` (AI hint) | `Your uploaded file is not sent and is never stored.` | `Your uploaded file is never sent to the AI.` |
| `financial_report.html:113` | `Your uploaded file is not sent and is not stored.` | `Your uploaded file is never sent to the AI, and it was deleted when this analysis was saved.` |
| `web/financials.py` delete-original notice | `Solwise did not keep your uploaded file…` | `Solwise deleted your uploaded file when this analysis was saved, so there is no original to delete. Your analysis is unchanged. Use "Delete report and analysis" to remove the analysis.` |
| `docs/brain/05 Financial Analysis.md` | "read in memory only / never stored" | Describe D1. |

---

## 6. Technical design

### 6.1 File map

| File | New / changed | Responsibility |
|---|---|---|
| `src/gambit/web/held_uploads.py` | **new** | The in-memory store (6.2). Pure Python, no Flask. |
| `src/gambit/web/check_view.py` | **new** | Pure function: held record + `ImportResult` + `Grid` -> the check page's data (6.3). No Flask, no I/O. |
| `src/gambit/web/financials.py` | changed | Upload holds the file. New check, answers, analyse and cancel routes. A `settle()` helper (from `_import_with_answers`). A `save_analysis()` helper (workspace choice + `analyze_and_save`, moved out of the upload route). Re-attach code removed (6.7). |
| `src/gambit/web/app.py` | changed | `create_app(..., held_uploads=None, search_paused=False)`; `SEARCH_PAUSED = True`, which `main()` passes in; the paused branch in `explore`/`discover`; new endpoints in `PRIVATE_ENDPOINTS` and `_RETURN_AFTER_LOGIN`; dashboard data (recent reports, label prefill). |
| `templates/workspace.html` | changed | Dashboard (5.1). |
| `templates/_upload_card.html` | **new** | The upload form partial (dashboard and `/financials`). |
| `templates/check.html` | **new** | Check your data (5.2). |
| `templates/financials.html` | changed | Uses the partial; the clarify block is removed. |
| `templates/index.html` | changed | Paused panel branch (5.4). |
| `templates/base.html` | changed | Sidebar (4.8) and "Soon" tag. |
| `templates/_public_base.html`, `landing.html` | changed | Buttons and "How it works" (5.5). |
| `templates/financial_report.html` | changed | Top link and wording (5.6). |
| `static/financials.css` | changed | Check-page styles (tables scroll inside a labelled region; nothing scrolls the page sideways at 320 px). |
| `static/gambit.css` | changed | `.nav-tag` (small pill, existing tokens). |

### 6.2 `held_uploads.py`

```python
HOLD_SECONDS = 15 * 60
MAX_HELD = 20

@dataclass(frozen=True)
class HeldUpload:
    upload_id: str              # secrets.token_urlsafe(16)
    owner_id: str
    business_id: str | None
    business_label: str         # whitespace-collapsed, max 80 chars
    filename: str               # display only: basename, max 80 chars, never used as a path
    data: bytes
    sha256: str
    created_at: float           # clock() seconds
    unit_scale: int | None = None
    answers: Mapping[str, str] = MappingProxyType({})            # question id -> value (applied ones)
    category_changes: Mapping[str, str] = MappingProxyType({})   # label as written -> category value or "ignore"

    @property
    def expires_at(self) -> float: ...

class HeldUploadsFull(Exception): ...

class HeldUploads:
    def __init__(self, clock: Callable[[], float] = time.monotonic, *,
                 hold_seconds: int = HOLD_SECONDS, max_held: int = MAX_HELD) -> None: ...
    def hold(self, *, owner_id: str, business_id: str | None, business_label: str,
             filename: str, data: bytes) -> HeldUpload: ...      # replaces the owner's older one; may raise HeldUploadsFull
    def get(self, owner_id: str, upload_id: str) -> HeldUpload | None: ...   # None: unknown, expired, other owner's
    def update(self, owner_id: str, upload_id: str, *, unit_scale: int | None,
               answers: Mapping[str, str], category_changes: Mapping[str, str]) -> HeldUpload | None: ...
    def discard(self, owner_id: str, upload_id: str) -> bool: ...
    def __len__(self) -> int: ...                                # live (unexpired) records
```

- One `threading.Lock` around every method. Expired records are swept at the start of every method.
- **Replacement happens before the cap check,** so an owner replacing their own file never hits "full".
- `upload_id` must match `[A-Za-z0-9_-]{16,32}` at the route; anything else is a 404 without touching the store.
- Never log `data`, `filename` or `business_label`.
- The display time for "Held until" uses wall-clock time computed at render (`datetime.now() + remaining`); the store itself uses its monotonic clock.

### 6.3 `check_view.py`

```python
def build_check_view(*, held: HeldUpload, result: ImportResult, grid: Grid | None,
                     remaining_seconds: int, now_wall: datetime) -> dict[str, Any]
```

It returns plain data for `check.html`:
- `summary`: filename, layout phrase, periods, held-until text.
- `units`: example `{ref, text, dollars{1,1000,1000000}}` or None; declared `{value, ref}` or None; chosen.
- `questions`: askable clarifications, required first. Same fields as today's `_clarify_view`, minus `hash`.
- `preview`: `columns[{letter, role_words}]`, `rows[{number, cells[str]}]`. Up to 12 rows; cells cut at 40 characters with `…`.
- `lines`: `groups[{category, display, items[{key, label, rows, basis_words, target}]}]` plus `left_out[...]`, from `result.mapping` and `result.excluded`.
- `problems`: `must_fix` / `worth_knowing` / `notes`, from `result.issues` by severity and blocking.
- `can_analyse` (bool) and `blockers` (list of the 4.5 reasons).

**Units example:** the first `result.records` item with `value_state == "present"` and a `source` cell. If there is none (for example, units not chosen yet), use the first non-empty cell in a column whose `DetectedColumn.role` is a period. Parse it with `books_import.values.parse_amount_cell` (read-only use; use the value only when `kind == "number"`). If it cannot be parsed, show the cell text without dollar values. Format dollars with the existing `money_text` (`insights/patterns.py`).

### 6.4 Plain-word phrases (complete these maps from the code; never show a raw code)

- **Layout** (`contracts.Layout`):
  - `gambit_long`: `Solwise's own format`
  - `long_variant`: `one row per line, with a period, an account and an amount`
  - `accounts_by_period`: `accounts in rows, periods in columns (a typical QuickBooks or Xero export)`
  - `periods_by_category`: `periods in rows, categories in columns`
- **Column roles** (`DetectedColumn.role`): `label` -> `Label`, a period -> the period's label, `total` -> `Total (left out)`, `ignored` -> `Ignored`, `account_code` -> `Account code`, `canonical` -> the header as written. List every role the importer can produce (grep `role=` in `books_import/`) and give each one a phrase.
- **Mapping basis** (`MappingDecision.basis`; verified in the code on 2026-10-11):
  - `label` -> `matched by its name`
  - `section` -> `under its section heading`
  - `column_header` -> `named by its column heading`
  - `category_column` -> `its category column says so`
  - `override` -> `you chose`
  - `total_as_line` -> `a total used as a line`
  - `total_label` -> `named as a total`
  - `declared_zero` -> `you said this is zero`

  Grep `basis` in `books_import/` once more and cover any value not listed.
- **Column roles** verified in the code: `period`, `ignored`, `canonical`, `label`, `account_code`, `total`, `category`, `measure`.

**A test must fail if any layout, role or basis value has no phrase.** Import the enum or collect the values from the source.

### 6.5 Routes

| Method | Path | Endpoint | Private | CSRF + same origin | After sign-in return | Success | Errors |
|---|---|---|---|---|---|---|---|
| POST | `/financials/upload` | `financials_upload` (existing) | yes | yes | `/workspace` (**changed**) | 303 -> check | 400/422 the page it came from (`return_to` = `dashboard` or `financials`, validated); 503 when full |
| GET | `/financials/check/<upload_id>` | `financial_check` | yes | n/a | n/a | 200 | 404 unavailable |
| POST | `/financials/check/<upload_id>/answers` | `financial_check_answers` | yes | yes | `/workspace` | 303 -> check | 400 check page with the error; 404 |
| POST | `/financials/check/<upload_id>/analyse` | `financial_check_analyse` | yes | yes | `/workspace` | 303 -> report | 400 still blocked; 422 engine blocked; 404 |
| POST | `/financials/check/<upload_id>/cancel` | `financial_check_cancel` | yes | yes | `/workspace` | 303 -> dashboard + notice | 404 |

Every response from these routes sends `Cache-Control: no-store`, as the existing financial routes do.

### 6.6 Form field contract

| Field | Where | Values | Validation |
|---|---|---|---|
| `csrf` | every POST | session token | the existing `check_csrf()` |
| `file` | upload | the CSV | the existing `check_upload()` |
| `business_label` | upload | text | whitespace-collapsed, max 80 |
| `business_id` | upload (optional) | a saved business id | the existing `requested_business()` |
| `return_to` | upload | `dashboard` / `financials` | anything else -> `dashboard` |
| `unit_scale` | answers | `1` / `1000` / `1000000` | the existing `UNIT_CHOICES`; empty = unchanged |
| `ans:<question id>` | answers | an option value | the question must be askable now; the value must be among its options unless `free_text` |
| `txt:<question id>` | answers | free text | only for `free_text` questions; max 64 chars |
| `cat:<mapping key>` | answers | an `OVERRIDE_VALUES` value | the key must be in the current `result.mapping`; stored by its `label`; a value equal to the importer's own decision is not stored |
| `ai_consent` | analyse | `1` | unchanged semantics |

Keep the existing bounds: `MAX_QUESTION_ID_CHARS`, `MAX_ANSWERS`, `MAX_ANSWER_CHARS`. Add `MAX_CATEGORY_CHANGES = ImportLimits().max_rows`.

### 6.7 Removed (with their tests rewritten, not deleted)
`source_token`, `source_matches`, `_CLARIFY_TOKEN_SALT`, `CLARIFY_TOKEN_MAX_AGE`, `_read_bindings`, the `qh:` / `src` fields and the "attach the same file again" form.

**Keep `_question_hash` only if still needed; otherwise remove it.** Its security purpose (answers can't move to another file) is now met by the server holding the bytes: an answer can only ever apply to the held file of the account that owns that upload id.

### 6.8 Search pause wiring
- `SEARCH_PAUSED = True` is a module constant in `web/app.py`.
- `create_app(..., search_paused: bool = False)` stores it on `state.search_paused`. `main()` passes `search_paused=SEARCH_PAUSED`.
- **Why the default is False:** about 26 existing test files build the app and use `/explore` or `/discover`. Some seed data through `POST /discover`, for example `tests/test_deep_research_web.py::Env`. They keep working untouched.
- New tests build with `search_paused=True`. One test asserts that `main()` passes `SEARCH_PAUSED` (monkeypatch `create_app` and the server start).
- **While paused:** `explore` renders `index.html` in paused mode, and `discover` renders the same panel. Neither touches `state.geocoder`, `state.fetch` or the database.

---

## 7. Edge cases (each needs a test)

| # | Situation | Expected |
|---|---|---|
| E1 | Empty file / over 5 MB / Excel or PDF bytes / not `.csv` | Problem on the page it came from; nothing held |
| E2 | The importer cannot read the file (REJECTED) | Problem with the importer's blocking messages (max 20, with cells); nothing held |
| E3 | 50 saved analyses already | Today's limit message; nothing held |
| E4 | 20 files already held by other accounts | Message 5.3; nothing held; status 503 |
| E5 | The same owner uploads twice | The first id is a 404; the second works |
| E6 | Another account opens or posts to my id | 404 for every route; my record untouched |
| E7 | 15 minutes pass (injected clock) | 404 on every route; the record is gone |
| E8 | The app is rebuilt (restart) | 404 |
| E9 | Answer to a question not on the page / forged id / invalid option / overlong text | 400 with the error; the record unchanged |
| E10 | `cat:` key not on the page or invalid value | 400; the record unchanged |
| E11 | An answer that removes another question | Next render: that question gone, its stored answer dropped, no error |
| E12 | Analyse with units missing / a required question open / a must-fix problem | 400, check page with the reasons; nothing saved |
| E13 | The file states thousands, the owner chose exact | Must fix on the check page; analyse refused |
| E14 | The engine blocks after a READY import | 422 check page with the engine's errors as Must fix; nothing saved; still held |
| E15 | Exact duplicate of a saved file | Redirect to the saved report with the duplicate notice; held record deleted |
| E16 | AI ticked, no key / budget used up | Calculations saved; the existing AI notice; held record deleted |
| E17 | Signed out (session ended) during the check | Sign-in, then `/workspace`; the record is still valid if within 15 minutes and the same account |
| E18 | Accounts off | Dashboard shows 5.1's message; `/financials*` uses today's `disabled_page()` |
| E19 | Windows-1252 file | The check page shows the importer's note under Notes; works |
| E20 | A cell with `<script>` or a formula (`=HYPERLINK(...)`) | Shown escaped as text in the preview; nothing executes |
| E21 | `?mode=demo` | The dashboard upload works as in live mode (financials are not sample data) |

---

## 8. Messy synthetic files (create under `tests/fixtures/books/messy/`, fictional numbers only)

| File | What makes it messy | Expected end |
|---|---|---|
| `quickbooks_style.csv` | 3 title rows, blank rows, section headings ("Income", "Expenses"), "Total Income" and "Total Expenses" rows, `$` and thousands separators, 2 year columns | Check page with units -> Analyse -> report |
| `xero_style.csv` | "Profit and Loss" title, a business name line, a date-range line, account codes column | Same |
| `periods_in_rows.csv` | One row per month, categories as columns | Same |
| `parentheses_and_dashes.csv` | `(1,250.00)` negatives, `-` for empty | Dash question appears; after the answer -> report |
| `mismatched_totals.csv` | Total Expenses differs from its lines by $500 | Worth knowing (or Must fix if the importer blocks it); the behaviour matches the importer |
| `cp1252.csv` | `Café supplies` saved as Windows-1252 | Notes: read as Windows-1252; report |
| `script_cell.csv` | One label is `<script>alert(1)</script>` | Escaped in preview and lines |

Each file goes through the **real routes** in an end-to-end test (`tests/test_upload_flow_e2e.py`): upload -> check -> answers -> analyse -> report. Each reaches the report, or a precise question or problem. **Never** a 500.

---

## 9. Tasks (ordered; test first in each)

```mermaid
flowchart LR
    T0[T0 Preconditions + baseline] --> T1[T1 held_uploads store]
    T0 --> T2[T2 Search pause]
    T1 --> T3[T3 Upload holds the file + dashboard card]
    T3 --> T4[T4 check_view + GET check page]
    T4 --> T5[T5 Answers: units, questions, Change]
    T5 --> T6[T6 Analyse + cancel; remove re-attach; rewrite old tests]
    T3 --> T7[T7 Navigation, public copy, honest wording]
    T2 --> T7
    T6 --> T8[T8 Messy files end to end]
    T7 --> T8
    T8 --> T9[T9 Full verification, browser, docs, report]
```

| Task | Deliverable | Tests first (new file unless noted) | Done when |
|---|---|---|---|
| T0 | Baseline recorded | n/a | 2,958 passed / 1 skipped; Node 10 |
| T1 | `held_uploads.py` | `tests/test_held_uploads.py`: hold/get/update/discard; expiry at 15:00 exactly (expired at `>=`); owner isolation; replacement; cap of 20 with replacement exempt; immutable records; never writes a file (assert a temp dir stays empty with `HOME`/`TMP` redirected) | All pass; mutation checks M1 and M2 caught |
| T2 | Search pause | `tests/test_search_paused.py`: paused GET/POST show the panel; the fetch and geocoder spies are never called; no DB rows; `main()` passes `SEARCH_PAUSED`; unpaused behaviour unchanged (one existing search test runs green) | M3 caught |
| T3 | Upload -> hold -> 303; dashboard card | `tests/test_dashboard_upload.py`: the card is first; prefill; recent 5; More on the way; accounts-off message; E1 to E5; `return_to` | Pass |
| T4 | `check_view.py`, `check.html`, GET route | `tests/test_check_view.py` (pure: phrases complete per 6.4, units example, preview cut-off, grouping, problems split, blockers); `tests/test_upload_check_web.py` (GET renders, E6 to E8, no-store) | Pass |
| T5 | POST answers | `tests/test_upload_check_web.py`: units saved; question answered; free text; Change applied and shown as "you chose"; E9 to E11; CSRF/same origin | M4 caught |
| T6 | Analyse/cancel; old code removed | `tests/test_upload_check_web.py`: E12 to E17; the record is gone after analyse/cancel; the saved report equals one made from the same canonical CSV; AI path unchanged. **Rewrite** `test_financial_clarification_web.py`, `test_financial_upload_security_web.py` and `test_m3_2d_end_to_end.py` for the held flow, keeping every security property they assert (list the old to new mapping in the report) | M5 and M6 caught |
| T7 | Navigation and copy | Update `tests/test_solwise_declutter.py` (public button `/workspace` "Upload your statement"; sidebar labels 4.8; "How it works" steps), `test_ui_shell.py`, `test_public_shell.py`, `test_onboarding_routes.py`; add the 5.6 wording tests (no "never stored"/"not kept"/"not stored" left in templates, except "never sent to the AI") | Pass |
| T8 | Messy files | `tests/test_upload_flow_e2e.py` with section 8's files; E19 to E21 | Pass |
| T9 | Verification + docs + report | Section 10 | Section 12 report delivered |

**Mutation checks** (break on purpose, confirm a named test fails, restore exactly, re-run that test):

| ID | Break | Must be caught by |
|---|---|---|
| M1 | `get()` ignores expiry | `test_held_uploads` expiry test |
| M2 | `get()` ignores the owner | `test_held_uploads` isolation and E6 |
| M3 | `discover` ignores `search_paused` | `test_search_paused` |
| M4 | `/answers` accepts a question id not on the page | E9 test |
| M5 | `/analyse` skips the blocker check | E12 test |
| M6 | analyse does not `discard()` the record | "record gone after analyse" test |

---

## 10. Verification

1. Run the focused tests for each task as you go. At the end, run the **full Python suite**, then **Node**, one after the other (not in parallel).
2. **Real browser check** with fake sign-in and synthetic files only. Build a launcher **outside the repo**, in a temp or scratch folder, that creates the app the way `tests/test_deep_research_web.py::Env` does:
   - `environ=AUTH_ENV` from `tests/test_auth.py`;
   - a `FakeAuthClient` through `auth_client_factory`;
   - temp `db_path`, `demo_db_path`, `books_db_path` and `ai_db_path`;
   - `fetch=lambda category, area: []` and `search_paused=True`.

   Pre-register and confirm one synthetic user (`owner@example.test`) with the fake client's API, as `Env.signed_in` does, then run `app.run(host="127.0.0.1", port=5055)`. Never touch `%LOCALAPPDATA%\Gambit`.
3. At **1280 px** and **375 px** (and **320 px** for the check page), in light and dark, walk through:
   1. Sign in -> Dashboard: the upload card is first and "More on the way" shows.
   2. Upload `quickbooks_style.csv` -> Check your data:
      - the summary, preview and line groups are visible;
      - **no sideways page scroll** (`document.documentElement.scrollWidth <= window.innerWidth`), with the preview table scrolling inside its own region.
   3. Choose units: the dollar meanings match the cell.
   4. Change one line's category and save: it shows "you chose".
   5. Analyse with the AI box unticked -> Report, which has the "Upload a newer statement" link.
   6. Upload again, then Cancel -> the dashboard notice.
   7. Paused search: the sidebar "Find your business · Soon" -> panel; the network panel shows no request to Overpass or Nominatim.
   8. An expired check: shorten `hold_seconds` in the launcher to 30, wait, refresh -> the unavailable page.
4. **Scans:**
   - no "never stored", "not kept" or "not stored" left in templates (except "never sent to the AI");
   - `grep -rn "GROQ_API_KEY=" src tests` finds nothing new;
   - the M5.1 guard tests still pass.

---

## 11. Restrictions and when to stop and ask

**Never in this milestone:**
- **Off-limits code:** don't change `src/gambit/books/`, the logic of `src/gambit/books_import/` (read-only use only), `src/gambit/books_store/`, the database schema, `src/gambit/auth/`, the AI ledger, AI prompts or `insights/` calculations.
- **No new dependencies,** providers, paid calls or storage beyond the in-memory store.
- **No disk:** never write the held file anywhere, never log it, never send it to the AI.
- **No real data:** synthetic files only; never open the owner's real databases.
- **No git:** don't `git init`, commit, push or snapshot. Preserve each file's line endings (some are CRLF).

**Stop and ask the owner before:**
- any migration or schema change;
- any change to how sign-in works;
- changing the importer or engine (even "small");
- deleting a test instead of rewriting it;
- any behaviour this prompt doesn't cover that a person would notice.

**Standing rule:** fix reproducible in-scope bugs without asking, and add a regression test for each.

---

## 12. Definition of done and report

**Done when:**
- S1 to S9 are each shown by a named test or a browser step;
- every edge case E1 to E21 has a passing test;
- mutation checks M1 to M6 were each caught;
- the full Python suite passes (expected about 2,958 plus the new tests; give exact counts) and Node passes 10;
- the browser walk-through passed at 1280, 375 and 320 px, light and dark;
- `02 Decisions.md` has D1 to D7 (dated 2026-10-11, with why);
- `03 Status.md` has an M5.2 entry under 10 lines with the CURRENT banner updated;
- `05 Financial Analysis.md` describes the held file.

**Report** (write it to `.agents/tasks/solwise-upload-m5-2/implementation-report.md` and summarise it to the owner):
1. Files changed and new, grouped by task.
2. Test counts: Python passed, skipped, failed; Node.
3. Mutation table M1 to M6 (break -> the test that caught it -> restored).
4. Old to new test mapping for the rewritten clarification and security tests.
5. Browser results per width and theme, with any issues found and fixed.
6. Deviations from this prompt and why.
7. Known limits: for example, the held store is per process; a multi-process deployment would need a shared store, and that is a public-launch item.

Then **stop and wait**. The next milestone (M5.3): the six-category results grid and citing the original file's rows. It needs an approved books.db v3 migration.
