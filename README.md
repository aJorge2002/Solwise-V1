# About the Agentic System

> **Problem to be solved**: Small business owners spend significant amount of time in finding prospecting clients. Making this process automated saves time and resources in which can be allocated to different necessities. 
## Team Charter

### Team Members

- Adrian Jorge

### System Name

Gambit

### System Goal

Using the goals of a business, the agent will discover prospecting clients, collect evidence, identify the needs of the business, and generate intelligence briefs. Everything the agent finds will be backed up with sources. System aims to reduce the time required for research. System will also scrape contact information and create basic excel sheet with information on potential clients. 

### Who Is Better Off When This Works?

Independent consultants and small business owners looking for new clients.

Additional potential users include insurance agents and brokers, private contractors, real estate agents, financial advisors, freelancers, B2B sales representatives, career services professionals, marketing agencies, accountants, and other service-based professionals who are looking for new business leads.


---

## Run gambit. Discovery (local web app)

gambit. Discovery finds real local businesses in OpenStreetMap data, saves them to a local SQLite database through the ingestion pipeline, and shows which ones are new.

**One-time setup** (from the repository root, in a terminal):

```powershell
python -m pip install flask==3.1.3
```

**Start it:**

```powershell
python run.py
```

Then open <http://127.0.0.1:5000> in your browser and press `Ctrl+C` in the terminal to stop. Use `python run.py --port 5001` if port 5000 is busy.

- **Live** mode searches OpenStreetMap through the public Overpass API, one search per click, up to 10 businesses, with a short pause between searches.
- **Demo** mode (switch in the page header) uses fictional businesses, needs no internet and stores them in a separate `gambit-demo.db` file.
- The database is `%LOCALAPPDATA%\Gambit\gambit.db`. Set `GAMBIT_DB_PATH` to use another location; it must not be inside OneDrive.
- The app listens on `127.0.0.1` only and has no login. Do not expose it to a network.
- Business data is © OpenStreetMap contributors, available under the Open Database License (ODbL).

Run the tests with `python -m pytest -q`.

---

## AI website research (preliminary)

On **Saved businesses** (Live mode), **Research Business** turns one saved business into an evidence-linked research report with a single click. The analyst does not have to find the website. It runs only when you click it, for that one business, never during discovery, filtering or page refreshes.

**Configure the key.** gambit. reads it from the `GROQ_API_KEY` environment variable and never saves, prints or commits it. If you stored it as a Windows user variable, open a **new** terminal and it is already there. Otherwise set it for the current terminal only:

```powershell
$env:GROQ_API_KEY = "your-key-from-the-Groq-console"
python run.py
```

### The workflow

```
OpenStreetMap  ->  Groq browser search (only if no website)  ->  identity verification
               ->  website research (up to 3 pages)          ->  evidence-backed report
```

1. **OpenStreetMap.** If the saved record (or an analyst confirmation) already has a website, it is used and no search is made.
2. **Groq browser search.** Only when no website is known: one request to `openai/gpt-oss-20b` with Groq's built-in `browser_search` tool, using the business's name, industry and known place (never a guessed domain). Groq does not allow browser search together with structured output, so this request is plain text, bounded to 2,048 output tokens and a 90 second timeout. Only `CANDIDATE:` lines are read, at most three candidates. Everything Groq returns is treated as untrusted.
3. **Identity verification.** Each candidate passes the same URL-safety rules as research, then its homepage is read once (obeying `robots.txt`) and compared with the saved name and place:
   - **Verified**: the name matches and so does a street address, map coordinates within 1 km, or an independent source. A site that Groq merely suggested is never Verified.
   - **Partially corroborated**: only the name and city match. One such candidate is used for clearly flagged *provisional* research; it is never promoted to Verified.
   - **Analyst-attested**: you saved the site yourself without automatic verification.
   - **Needs review**: several plausible candidates, so none is chosen and research stops. You see them with their evidence and decide.
   - If nothing matches, or nothing is found, research stops and says so. A website that already exists is never replaced by a search result.
4. **Website research.** The existing safe fetcher reads the homepage plus at most two relevant pages (services, then pricing, then booking or schedule, then FAQ, then About). At most **3 pages**, about 15,000 characters. It obeys `robots.txt`, uses the name `GambitResearchBot`, reads only public `http`/`https` pages on ports 80/443, refuses private or local addresses (also after redirects) and never leaves the approved site. Cleaned text (email addresses and phone numbers redacted) goes to a **separate** Groq request with strict JSON-schema output.
5. **Report.** An idea is kept only if each quote it cites appears word for word on the cited page. The report shows where the website came from (OpenStreetMap, web search or analyst) and its real verification level, the pages inspected, observed facts, potential consulting opportunities with their quotes, unknowns, and which page topics were read, not yet investigated or unavailable. Hypotheses are possible areas to look into, never proven problems.

### Cost and limits

- **At most one browser-search request** per missing-website lookup, and **at most one analysis request** per run. Neither is ever retried and there is no fallback model or provider.
- **Both are cached.** The search result (including "not found" and "needs review") is saved per business and reused; it is repeated only if you press **Search again**. The analysis is reused while the pages' content, prompt version and model are unchanged. Reopening or refreshing a report never calls Groq.
- Only the analyst's click starts anything: a GET request, a refresh or a filter never searches, fetches or calls Groq. One business is researched at a time and never automatically in bulk.
- Reports and searches are saved outside the repository (`%LOCALAPPDATA%\Gambit\research\` and `...\website_discovery\`; the SQLite schema is unchanged) together with the token counts Groq reports.
- Reports are labelled **preliminary** and **not verified**. For other code, `from gambit.research import get_research_report` returns a business's validated report (or `None`) without any network use.

### Adding or confirming a business website

OpenStreetMap often has no website for a business that has one, so "No website listed in OpenStreetMap" only means it has not been checked. On **Saved businesses**, use **Add website** (or **Confirm or change**) next to a business:

- The address is tidied and must pass the same safety rules as research (public `http`/`https` only, ports 80/443, no logins, no private or local addresses). Social-media, map and directory pages are refused: enter the business's own site.
- gambit. reads that page once (obeying `robots.txt`) and looks for the saved business name and its place (street address, city, or the city of the search area it was found in). A name and city match is saved as *partially corroborated*; a street address, nearby map coordinates or an independent source make it *verified*. If nothing matches, you see what was and was not found, and you may still save it by ticking that you checked it yourself; it is then marked as analyst-attested. This manual entry is an administrative fallback: the ordinary workflow finds the website for you.
- A different address never replaces an existing one silently: you must tick **Replace**, and the old value stays in the history. A site already used by another saved business is refused, so similar businesses are not merged without a review.
- The OpenStreetMap record is never changed. Confirmations are kept in `%LOCALAPPDATA%\Gambit\websites\<business id>.json` (no schema change), shown with an **Analyst-confirmed** badge, and make the business eligible for **Research Business**.

---

## Outreach tab (AI prospecting emails)

Signed in, open **Outreach** in the sidebar. Save your sender details (business name, your name, postal address, and the facts about your business that emails may use), then fill in the service, cities or ZIP codes, the kind of buyer, the next step you want and how many emails to prepare (1 to 25). Solwise finds businesses, reads up to three public pages of each one's own site (obeying robots.txt), keeps only an email address the business published on its own domain, and drafts one email per qualified prospect with the evidence beside it. Review each draft: Accept, Edit (checked again) or Reject; a held prospect with a general inbox can be approved. Only accepted drafts are sent, when you press Send, from your connected Gmail. Every email has an advertising line, your postal address and an unsubscribe link (`/u/<token>`).

Round 2 (2026-11-22): paste your website and press **Read my website**; Solwise reads up to three of its pages and (with OpenAI) suggests your service, kind of buyer, a next step and facts about you, each quoted from your site and unused until you press Save. Then give **Where** and **How many** and press **Go**. The run page shows a live feed of what the agent is doing, including OpenAI's short reasoning summaries when your account receives them. With OpenAI, each business gets an AI fit score (1 to 10) with quoted reasons; code still decides the address (published on their own site only), the area (a quoted address naming your city or ZIP, never a headquarters line) and opt outs. Scores below `GAMBIT_OUTREACH_FIT_MIN` (default 6) are held for you. Past searches can be deleted one by one or all at once; who you emailed and who unsubscribed is kept.

```powershell
python scripts/outreach_demo.py
```

Settings: `GAMBIT_OUTREACH_MODE=demo` (fixture businesses and a local test outbox; nothing is sent). Live mode needs `GAMBIT_ENABLE_GEOCODING=1` for OpenStreetMap, and Gmail through the existing Google OAuth client (`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GAMBIT_INTEGRATIONS_KEY`); add the `gmail.send` scope and the redirect URI `<GAMBIT_PUBLIC_URL>/work/outreach/gmail/callback` in Google Cloud. Until Google verifies the app, at most 100 test users can connect. AI search and writing are off unless `OPENAI_API_KEY`, `GAMBIT_OUTREACH_OPENAI_MODEL`, `GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK` and `GAMBIT_OUTREACH_PRICE_OUTPUT_USD_PER_MTOK` are all set (a partial set stops startup); `GAMBIT_OUTREACH_RUN_MAX_USD` caps each run (default 1.00). `GAMBIT_OUTREACH_OPENAI_EFFORT` sets how much a GPT-5 model thinks first (default `low`; `none`, `minimal`, `medium`, `high`, or `off` to send no setting for older models such as gpt-4.1); the client allows up to 2,000 output tokens per email and 4,000 per search, and reserves that worst case in the ledger. `GAMBIT_OUTREACH_OPTOUT_SECRET` signs unsubscribe links (defaults to the Flask secret). Not verified live yet: Gmail sending, OpenAI and live OpenStreetMap discovery.

## Roadmap

**Now:** gambit. Discovery v0.1 (find, save and review real local businesses) and preliminary AI website research.

**Planned research-quality improvement (not started).** The analysis should separate four kinds of statement instead of treating them all as "opportunities":

- **business strengths** (what the business appears to do well),
- **marketing offers** (such as an introductory price or a class pass),
- **research questions** (things worth checking), and
- **evidence-supported operational problems** (only where the pages themselves show a problem).

An introductory offer or a feature on its own must never establish a problem: for example, a "10 days for $65" offer does not show a retention problem. Hypotheses should name which of the four kinds they are, and only the last kind may be presented as a finding.

**Planned, not started: gambit. SmartMatch.** An analyst uploads a PDF or DOCX resume, gambit. extracts professional skills and experience, the analyst confirms or corrects them, and gambit. recommends businesses based on consulting opportunities and the analyst's capability fit.

Design principles:

- Extraction starts as plain Python, with no paid APIs unless they are clearly needed later.
- It reuses the six existing consulting service categories.
- Analyst fit is kept separate from business opportunity quality; the two are never blended into one number.
- Every recommendation explains why the business was suggested.
- Nothing is invented: resume qualifications and business problems appear only if the resume or public evidence supports them, and the analyst confirms the extracted profile before it is used.
- Resumes are private. They get access controls, a retention limit and a delete option, and are never sent to third-party services without explicit consent.
- The current database schema is not changed until the SmartMatch milestone is approved.
