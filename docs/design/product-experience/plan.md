# Leads product experience: audit, model and plan (2026-12-22)

Branch `ui/product-experience` from `70322e4`. Uncommitted. Baseline measured in headless Chrome on a frozen copy with
fictional data, as an agency member, a person with no agency, and a brand new account, at 1440 and 390 px.

## What the words mean in the app (from the code)
| Word | What it is | Stored |
|---|---|---|
| Search ("run") | One press of Find buyers, with its settings | `runs` |
| Lead ("prospect", shown as "buyer") | A business a search found that you may approach. It has not asked for anything | `prospects`, inside one run |
| Opportunity | Not a record. A word on the profile pages for "leads or posted requests" | none |
| Proposal request | A buyer's published request. They are asking | `proposal_*.db` |
| Outreach | An email draft, its send, follow ups (day 3 and 7), or a logged call | `drafts`, `sends`, `followups`, `call_queue` |
| Business profile | **The user's own** business: services, ideal customers, facts. Not a lead's | `business_profile.db` |
| Client / customer | A won lead / that client's own contacts | `crm.db` |

Lead Finder, Opportunities, Outreach and Business Profiles are one area (`/work/outreach*`) wearing four names.

## Findings (D = observed defect, P = design judgement, H = usability hypothesis, untested with users)
| # | Sev | Type | Finding and evidence | Root cause |
|---|---|---|---|---|
| 1 | Critical | D | A lead has no page and no list of its own. To resume, scroll past the form, setup and follow ups to Past searches, open the right search, then find the card. | Leads are displayed per run because they are stored per run |
| 2 | High | D | Home says "Nothing needs you right now" while a follow up is due and an approved email is unsent. | Today reads `crm.db` only |
| 3 | High | D | Result cards are 392 to 562 px tall; 1 to 2 fit a laptop screen. 8 leads = 5,507 px (6,706 on a phone). They cannot be compared. | Every part of a card is its own full width row |
| 4 | High | D | Two navigation systems. Business profile, a tab of Leads, swaps the Leads tabs for different pill tabs and moves the sidebar highlight to More > You, while the breadcrumb still says Leads. | Pages built in separate projects |
| 5 | High | D | Two search pages for the same engine: "Find buyers" asks "What do you sell?" of someone whose profile already says so, and "Find opportunities" lives under the profile. | Same |
| 6 | High | D | The call list drops the reason, website, opener and the way back to the lead: a name, a number and an open form, about 540 px each. | Reads `call_queue` only |
| 7 | Medium | D | Results say the counts twice in two wordings, under an H1 of "Leads", with no tab marked current; "Found 7 of the 3 businesses you asked for". | |
| 8 | Medium | D | With no agency, the H1 sits 112 px left of its content (272 against 384). | Heading rule covers the agency frame only |
| 9 | Medium | D | Email setup appears twice on Leads: a status card, and the two cards it links to. | |
| 10 | Medium | D | On a phone the Leads tab is not marked current on Calls, Proposals or Business profile. Verified requests has no area tabs at all. | `_CURRENT` lists two endpoints |
| 11 | Medium | D | Proposals' main button is not styled as the main button; its tab and H1 use different names. | |
| 12 | Medium | P | Buyer, lead, business to approach, opportunity, posted project, request, proposal, match: eight nouns for two things. | |
| 13 | Medium | H | Send sits above the results, out of sight of the card where you approve. | |
| 14 | Low | P | "Accept" under a heading "Approve". Kept: owner's word, pinned across help and tests. | |

Accessibility baseline was good: no contrast, accessible name, duplicate id or heading order failures found by script on 12
pages. This work must keep that, not claim it.

## Model
**Your business** (what you sell) -> **Find** (businesses, or posted requests) -> **Lead** (one page per business) ->
**Outreach** (email, follow up, call) -> **Won** (a client). The lead is the canonical record; a search is only where it came from.

Considered: (a) one page for everything: rejected, it hides capability. (b) Rename and split the sidebar: rejected, five
daily places work and links are live. (c) Side panel over a list: rejected for now, needs client rendering the app does
not have. **Chosen: one area, one tab bar, a lead record with its own address.**

| Tab | Answers | Address |
|---|---|---|
| Find buyers | Who could I sell to? Two ways: describe it, or use your business profile | `/work/outreach`, `/profile/find`, results `/runs/N` |
| Your leads (new) | Who am I working on, and what is next? | `/work/outreach/leads`, one lead `/leads/N` |
| Call list | Who do I call? | `/calls` |
| Proposals | Who is asking for what I sell? | `/proposal-*` |
| Business profile | What do I sell? (Overview, Your business, Supporting facts, Résumé) | `/profile*`, `/resume` |

Words: **lead** = a business you may approach. **Find buyers** = the action. **Proposal request** = a published request.
"Opportunity" goes. Every existing address keeps working.

## Rules for the area
Page: a record, or a place you would link to. Fold: detail of the thing above it. Tabs: places in the area only. Pill:
status only, never a button. One primary button per card. No dialogs. A press returns you to the page you pressed it on.
Next step has one rule (`outreach/worklist.py`) used by Home, Leads, and the lead page, so they never disagree.

## Journeys and acceptance
| Journey | Before | Must be |
|---|---|---|
| A, B Find and judge | 1 to 2 leads per 900 px screen | at least 3 |
| C Judge one business | no page | one page: why, contact, email, history, next step |
| D Email | approve, scroll up, send | Send stays in view; same on the lead page |
| E Come back | Leads, scroll 1,300 px, search, scroll to card | Home or Leads names the work; 1 press to the lead |

## Work packages (one owner, in order; each tested before the next)
1. Area tabs, highlights, trail, heading alignment. Low risk. 2. `worklist.py`, store reads, Your leads, lead page, press-returns.
Medium: touches redirects. 3. Results density and Send bar. Medium: many pinned tests. 4. Find page. 5. Call list. 6. Profile
and Proposals. 7. Home and search links. 8. Checks, independent audit, report.
Rollback: each package is additive or template level; no schema change, no new dependency, no new network call.
