# Solwise testing guide

This file explains how to test the merged résumé-to-proposal workflow and supplies data for **five normal cases and three edge cases**. It covers main at `96fd3dd605e0efa577dd82fb76065eb77ca7f15d`, including PDF/DOCX uploads. Search-and-matching work in unmerged PR #153 is outside this guide.

The full A3 assignment instructions were not supplied. These cases satisfy the stated case counts; check any additional A3 requirements before submission.

## Test environment and setup

Use Python 3.13 or newer, Node.js for JavaScript tests, and a modern browser. Work from a disposable checkout of the commit above. In its virtual environment, install the project and development dependencies:

```powershell
python -m pip install -e ".[dev]"
```

For browser tests, use a developer-provided **local scratch server** running that checkout with disposable authentication. Confirm that every database, upload directory, app-data directory, and outbox points to scratch storage before starting. Keep API.SH and other external providers disconnected and sending disabled. If an isolated browser server is unavailable, use the automated route tests below; do not start the app against its default data directory.

Do not use the live website, real accounts, real résumés, customer data, or production databases. All names, addresses, organizations, URLs, and credentials below are fictional test inputs. The `.example` URLs deliberately do not resolve. The simulated posting below is the evidence for manual testing; it is not a verified public opportunity.

Sign in using the scratch server's disposable-account mechanism with email `jordan@resume-test.example`. If it requires a password, use `FictionalOnly!2099` exclusively for this disposable account. These are inputs to create an account, not existing credentials.

On **Leads** (`/work/outreach`), save these sender details:

| Field | Value |
|---|---|
| Business name | Jordan Test Consulting |
| Sender name | Jordan Ellis |
| Postal address | 100 Fictional Avenue, Test City, CA 90000 |
| Reply-to email | Leave blank |
| Sender facts | Leave blank initially |

Use a fresh disposable account for independent cases, or follow the stated prerequisites. Never use Delete all data outside the scratch environment.

## Shared fictional résumé

```text
JORDAN ELLIS
Independent Program Evaluator
Experience
● Facilitated strategy retreats for the boards of four community organizations.
• Created evaluation reports for three fictional literacy programs.
- Completed an evaluation methods course in 2025.
```

The expected first excerpt is exactly:

```text
Facilitated strategy retreats for the boards of four community organizations.
```

For file tests, create a real Word document containing this text and save it as `jordan-fictional.docx`. Export the same document as `jordan-fictional.pdf` with selectable text. Keep literal bullet characters if your editor does not preserve list formatting. Use one page and files smaller than 5 MB. Changing a filename extension does not create a valid document.

## Shared fictional posting and request data

Treat this as a simulated posting only, inside scratch:

> Maple Test Literacy Network seeks an independent consultant to facilitate a board strategy workshop. This is one defined project, fully remote, with no travel. Individual consultants may apply. Responding requires no fees, membership, tender credits, or paid service. Budget: up to USD 18,000. Proposals are due February 12, 2099 at 17:00 UTC-8. Email your proposal to proposals@maple-test.example by the deadline.

Enter these values at `/work/outreach/proposal-request`:

| Form field | Value |
|---|---|
| Buyer name | Maple Test Literacy Network |
| Public link to the request | `https://maple-test.example/rfp/board-workshop` |
| Scope | Facilitation of a board strategy workshop |
| Budget | Up to USD 18,000 |
| Deadline date | `2099-02-12` |
| Deadline time | `17:00` |
| Time zone | Select UTC-8 (stored offset `-8`) |
| Deadline in buyer's words | Proposals are due February 12, 2099 at 17:00 UTC-8. |
| Public proposal email | `proposals@maple-test.example` |
| Exact submission instruction | Email your proposal to proposals@maple-test.example by the deadline. |
| Words from posting to quote | Maple Test Literacy Network seeks an independent consultant to facilitate a board strategy workshop. |
| Paid service requirement | Leave blank; the separate free-response confirmation is still required. |

This date is deliberately in the future. If testing after the deadline, update the simulated posting and all corresponding fields consistently.

## Five normal test cases

### N1 — Paste text and explicitly approve an excerpt

**Data:** Shared fictional résumé and sender details.

1. Open `/work/outreach/resume`.
2. Paste the résumé and select **Find excerpts**.
3. Compare the offered excerpts with the saved text.
4. Select **Approve** for the first excerpt only.

**Expected:** All three bullet formats are detected. Excerpts initially show **Not reviewed**. The first excerpt becomes **Approved** and appears once under sender facts, with its exact wording and punctuation. The other excerpts remain unapproved. No draft or message is created by approval.

### N2 — Read and save a PDF résumé

**Data:** `jordan-fictional.pdf` created from the shared résumé. Use a fresh account with sender details saved.

1. Open the résumé page, choose the PDF, and select **Read the file**.
2. Inspect the extracted text before saving.
3. Select **Save this text and find excerpts**.

**Expected:** A text-review screen appears before saving. After save, bullet excerpts appear, including the filled-circle bullet. All begin unapproved. Each excerpt matches a slice of the text actually reviewed and saved; PDF extraction may normalize document formatting. Reading the file alone adds no approved facts.

### N3 — Read and save a Word résumé

**Data:** `jordan-fictional.docx` created from the shared résumé. Use another fresh account.

1. Upload the DOCX through **Read the file**.
2. Compare the review text with the fictional document.
3. Save the text and inspect the excerpts.

**Expected:** The review screen shows readable résumé text and bullet excerpts are offered after saving. Excerpts remain unapproved until explicitly approved. No message is sent and no external AI service is needed.

### N4 — Preserve approved facts when saving Leads

**Prerequisite:** Complete N1.

1. Open Leads and locate the approved excerpt in sender facts.
2. Save the sender form without editing that excerpt.
3. Return to the résumé page and refresh.

**Expected:** The excerpt still shows **Approved**, occurs once in sender facts, and still has a **Remove** action. Its résumé origin and exact text remain intact. Saving Leads must not silently turn the unchanged excerpt into an ordinary typed fact. Automated regression coverage checks the stored origin and identifier.

### N5 — Save a complete unsent proposal draft

**Prerequisite:** Complete N1 using an account with no other sender facts.

1. Open the manual request page and enter the shared request data.
2. Select **Save and review**.
3. Verify the initial state is **Needs review**, with confirmations unticked and drafting unavailable.
4. Compare every field with the simulated posting. Confirm deadline, proposal email, remote work, defined project, individual eligibility, free response, and the exact quote. Save confirmations.
5. Select **Draft for review** once. Refresh the page.

**Expected:** After confirmations, the request qualifies. One draft is saved for review with a complete subject, the buyer quote attributed to the posted request, and the exact approved résumé excerpt. The draft is labelled **Not sent** and stays separate from ordinary Leads. Copy checks still run; any Held state must display its reason and be investigated rather than bypassed. Refresh creates no second draft. The scratch outbox and outbound-attempt records remain empty.

## Three edge test cases

### E1 — Deadline has no published time zone

**Data:** Shared request, but omit the time-zone statement in the simulated posting and deadline wording, and leave the time-zone selector empty. Keep the date and `17:00` cutoff.

1. Save the request and review it.
2. Confirm only the facts supported by this modified simulated posting.

**Expected:** The request stays **Needs review** because the deadline lacks its published time zone. No draft action becomes available and no draft is created. Solwise must not infer a zone from the browser or sender address. Automated tests also check attempts to bypass the form through a direct draft POST.

### E2 — Entered email is not designated for proposals

**Data:** Shared request with public proposal email `proposals@maple-test.example`, but replace its submission instruction and the simulated posting's email sentence with:

```text
For questions, contact questions@maple-test.example. Apply through the portal.
```

1. Save the modified request.
2. Compare the instruction with the entered proposal address.
3. Leave proposal-email confirmation unticked because the evidence does not support it.

**Expected:** The request stays **Needs review**, and drafting remains unavailable. A questions inbox or unrelated address must not count as proposal permission. Automated tests additionally verify that ticking confirmation cannot override an instruction that does not designate the entered proposal address.

### E3 — Unsupported upload preserves existing data

**Prerequisite:** Complete N1. Create `unsupported.txt` containing `This is a fictional unsupported upload.`

1. Under **Replace the résumé**, attempt to upload `unsupported.txt`.
2. If the browser file picker filters it out, do not rename it to pretend it is a PDF. Run the automated unsupported-upload test instead to exercise server-side rejection.
3. Reopen the résumé page and inspect the existing text and approved fact.

**Expected:** The server refuses unsupported uploads with a useful explanation and paste fallback. Existing saved résumé text and approved facts are unchanged. The test must not pass merely because the browser blocked selection; record whether server rejection was exercised manually or by the automated test.

## Automated verification

Run from the disposable checkout's root. Repository tests use fake authentication, fictional documents, and pytest temporary storage. Confirm `tests/conftest.py` is loaded, all application paths resolve to temporary storage, provider credentials are unavailable to the test process, and no other suite is running. Do not print credentials or edit saved credentials.

Focused résumé and proposal tests:

```powershell
python -m pytest -q -p no:cacheprovider tests/test_resume_reader_web.py tests/test_resume_upload_web.py tests/test_proposal_manual_web.py tests/test_proposal_requests.py tests/test_proposal_preview_web.py tests/test_review_drafts.py
```

Full Python suite, then JavaScript suite (run sequentially):

```powershell
python -m pytest -q -p no:cacheprovider
node --test "tests/js/*.cjs"
```

Check available disk space before full runs. Keep logs outside the checkout. If the calendar grouping test fails near midnight Pacific, record the failure and local time separately, compare with baseline, and rerun during Pacific daytime. Do not alter the clock or treat an unrun check as passed.

## Record results and clean up

This guide was checked against source and existing regression tests; its eight cases were **not executed as part of writing this file**.

For each ID N1–N5 and E1–E3, record Pass, Fail, or Not run; actual outcome; commit; date/time and zone; browser; and any scratch-only screenshot or log. Count a case as passed only after all its expected outcomes are checked. For N5, include the draft identifier and evidence that sending/queueing remained inactive.

Delete only disposable test data when finished. Deleting a résumé removes its text and pending/rejected excerpts; approved excerpts remain sender facts until explicitly removed. Removing an approved fact prevents future use but does not rewrite already saved drafts. Verify these messages before confirming cleanup, and never apply scratch cleanup instructions to real data.
