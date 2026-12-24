# Discover: independent design and accessibility audit 2

2026-12-23, 08:36 to 09:25 PT. My own headless Chrome 159, fictional people, real postings, both frames, 320 to 2560 px wide.
The person preview (5071) started just before the last code edits, so I ran the N1 to N12 checks again on a private copy of the newest
files. All of them hold there. Pictures: `C:/Users/ajorg/AppData/Local/Temp/claude/s/989869091388/scratchpad/ux2/shots/`.

## Verdict: 6.5 out of 10 (was 5). Not ready for paying users yet.
The author's claim is mostly true: of the 35 old findings, **25 are fixed, 10 partly, none untouched**. Keyboard, focus, contrast and speed are
now at the level you want. What holds it back is new: seven faults that hit people in the first minutes. A newcomer's search is sorted by
date, a pasted résumé can vanish, results sit below the fold, and some rows say things that are not so. Most fixes are small. I tried four
in the browser (N3, N4, N10, N11) and they work. With N1 to N7 fixed I would expect about 8, and would show it.
By area: simplicity 6, hierarchy 5, consistency 8, states 6, accessibility 8, small screens 7, wording 5.

## The 35 old findings
| # | State | What I saw | # | State | What I saw |
|---|---|---|---|---|---|
| 1 | Fixed | All 11 notices marked for a person quote words that name individuals | 19 | Partly | "that take undergraduates" works. "not in California" backfires (N5) |
| 2 | Fixed | Tabs 45 px high at 9 window sizes | 20 | Partly | Order kept, rows marked, but the mark contradicts the row (N6) |
| 3 | Fixed | The example gives 12 results | 21 | Fixed | Only the × removes a skill. Undo works |
| 4 | Fixed | Résumé taken here, 3 presses, matching on. New trap: N2 | 22 | Fixed | No filters on Saved, typed words stay. Notes do not (N8) |
| 5 | Partly | Reasons, not grades. Green still contradicts the order (N13) | 23 | Partly | Offline keeps the list. Server errors do not (N11) |
| 6 | Fixed | Words, chips and count stay | 24 | Fixed | Whole button at 320 px. Nothing pinned at 360x225 |
| 7 | Fixed | The filter sheet closes itself when the page widens | 25 | Fixed | Arrows on skills, "…" on cut quotes, "See all 47" |
| 8 | Fixed | "Organizations only" is said to everyone | 26 | Fixed | One left edge, level first, Save in view |
| 9 | Fixed | Says no skills were found and links to the list | 27 | Partly | Ring and icon right. Two small ones left (N21) |
| 10 | Partly | Reads "Saved 0", but falls onto its own line at 768, 820, 1024 | 28 | Fixed | One select style, one switch |
| 11 | Fixed | The 38th result comes back in view. Not after Similar | 29 | Fixed | 5.4:1 |
| 12 | Fixed | View and Save at the top of the panel | 30 | Fixed | No repeated ids, one chip, tab named after the item |
| 13 | Fixed | Skip link at Tab 9. Enter goes in, Escape comes back | 31 | Fixed | Switch, tab and row show in high contrast |
| 14 | Fixed | "77 opportunities", "Saved.", focus on the next skill | 32 | Partly | "Your résumé" is still said to people without one (N6) |
| 15 | Fixed | Three columns at 1280. Below that the sheet has a close button | 33 | Partly | In the agency phone bar, not marked as current. Two "Search" |
| 16 | Fixed | Both sides have the switch. It forgets the search (N16) | 34 | Fixed | "Most university jobs are not here yet" under the title |
| 17 | Partly | Newest on arrival, but typed searches keep it (N1) | 35 | Fixed | Filters stay in view, with a new trap (N4) |
| 18 | Partly | Age on the row. A 2011 notice still counts as open (N19) | | | |

## New findings, worst first
| # | Level | What I saw, and the picture | Fix |
|---|---|---|---|
| N1 | High | **A newcomer's typed search is sorted by Newest, not by match.** "protein engineering scientist" leads with a cell biology job. The same words in the address lead with "Machine Learning Scientist, Protein Design". It hits everyone without matching on, on every search. `55-typed-newest.png` | The box sends a hidden `sort=newest`. Send a sort only when the person picked one |
| N2 | High | **A pasted résumé is thrown away.** Two blue buttons stand together. Paste, press the lower one ("Save and see matches"): the text is gone, the page says "Saved. Matching now uses this." and matching is still off. `32-wrongbutton-before.png`, `32-wrongbutton-after.png` | One form and one button that reads the résumé and keeps the ticks. Never say Saved when nothing was |
| N3 | High | **Results are pushed off the screen.** After a search the first one starts 573 to 694 px down, and rows are about 160 to 220 px tall. Whole results in view: none or one at 1366x768 and 1280x800, one at 1440x900, none on a phone. One organization: none at any of these. `11-search-new-1280.png`, `11-search-new-390.png` | See "What to cut". Tried: first result at 376 px, three whole rows at 1366x768, two on a phone. `99-compact-1366.png` |
| N4 | High | **You cannot scroll to the end.** With the pointer over the panel or the filters, scrolling stops with the last 190 to 235 px below the window, and the page does not move. "States pay or award", "Does not ask for a PhD" and "Closing" stayed out of reach at all 6 window sizes. `21c-filters-end-1366.png`, `21-wheel-panel-1366x768.png` | Remove `overscroll-behavior:contain` from both (tried, the page follows). Better: fit both columns to the room under the header |
| N5 | High | **What you rule out comes first.** "jobs not in California": the page says those words were "not used", yet by best match the first 11 are in California. The filter "Does not ask for a PhD" keeps 15 internships titled "(PhD)" and 3 postdocs. `55-not-in-california.png`, `100-no-phd-filter.png` | Take ruled out words out of the ranking too. Drop postdocs and "(PhD)" titles from that filter |
| N6 | High | **Rows and cards say things that are not so.** "$35 an hour" above "Does not state a career level or pay" (7 of the 13 rows so marked). "Your résumé shows 2 of the 4 skills" to someone who gave none. "Not on your résumé: Language models" on the top match, though the résumé says "compare language models". "3 of the 3 skills it names" above two more it names. `56-row-says-both.png`, `54-pyr-list.png`, `02-alex-1440.png` | Name only what is missing. "You have 2 of the 4 skills it asks for" is true for everyone. Say "We did not see" and add "I have this" |
| N7 | High | **Asked for by name, not shown.** "SBIR phase I funding for medical devices": 5 results, none an SBIR, and a small company reads "An organization applies, such as a university". The NIH SBIR notice hides behind "42 more NIH notices". "postdoc cancer immunology": 3 grants, no postdoc, under a line saying the unclear ones come last. `15-sbir-1280.png`, `55-postdoc-immunology.png` | Put notices that say SBIR first. If the asked kind is missing, say so first: "No postdoc here yet". When small companies may apply, say that |
| N8 | Medium | **Stage and note are easy to miss and to lose.** They appear below the fold after Save. A typed note is gone when you open another row. "Keep" jumps the panel to its top, shows nothing on screen and drops focus. The note box shows about 20 letters. `96-keep-after.png`, `90-t3-typed.png` | Stage beside "Saved". Save both as they change. Full width note, shown in the Saved list too |
| N9 | Medium | **"Similar" is the same five for every NIH notice** (10 of 10 tried, 620 notices). The nearest four are found, then those from the same organization are removed. `88-grant-m-more.png` | Rank the nearest first, whoever posts them |
| N10 | Medium | **Empty Saved is squeezed into a 193 px column** from 1280 px up. `75-saved-empty-1440.png` | After the 60rem rule: `.disc-cols.is-plain:has(> .disc-open[hidden]){grid-template-columns:minmax(0,1fr)}` (tried) |
| N11 | Medium | **Failures.** Offline shows a second button, "See how", that does nothing, and the box stays ticked over the old list. A server error on Save reloads the page in silence. On a filter it leaves a bare error page. `58-offline.png`, `62-500-filter.png` | `.disc-failed [hidden]{display:none}` (tried). Treat server errors like offline: keep the list, untick, say "That was not saved" |
| N12 | Medium | **Messages move the page.** "Saved." pushes everything down 36 px, so a second press on the same spot opens another row. Scrolled down, it cannot be seen. `87-save-shift.png`, `87-save-scrolled.png` | One message fixed at the bottom of the window, with Undo |
| N13 | Medium | **Green marks the wrong rows.** Seven CERN posts, civil engineering included, are green for a business student and a biology student. "3 of 3 skills, your field" is white. `02-alex-1440-full.png` | Green only when a skill or the field matches as well. Or no colour |
| N14 | Medium | **"Get ready" argues with the page.** Overview: "A person can apply". Get ready: "Check who may submit", and a note asking "whether I could". "Add closing date" leaves for the calendar in March 2027 with no link back. `94-ready-grant.png`, `94-calendar.png` | Build steps and note from the same answer. Add the date in place: "Added. See calendar" |
| N15 | Medium | **Adding a missed skill** takes 4 presses, a 1,490 px scroll and a guess at the group. One not on the list (Tableau) cannot be added. `91-t5-group.png` | A search box at the top. "I have this" beside a missing skill: 1 press |
| N16 | Medium | **Business opens on federal research grants:** all 13 for someone with no leads, 13 of 16 for a window cleaner. Changing side forgets the search. An agency owner lands on research jobs. `77-business-1280.png`, `81-biz-leads-ux2biztestco.png` | One line instead: "13 research grants for small companies. Show". Remember the side and the search |
| N17 | Medium | **Screen readers.** Under 1280 px the results heading reads only "12". After "leukemia grants" they hear "56 opportunities", never that none is about leukemia. Focus is lost after Keep, Try again and removing a kept search | Name the heading in full. Read the note with the count. Move focus on purpose |
| N18 | Medium | **Broken quotes.** Words run together ("eligibility.Foreign") in 336 of the 748 quotes about who may apply, on two tabs. `88-grant-m-needs.png` | A space where a tag was removed |
| N19 | Low | "climate research" gives one result, posted in July 2011 | Stop calling very old notices open. Under 5 results, offer the whole field |
| N20 | Low | Remove a chip and the box still says "grants for cancer" over 802 grants of every kind. `97-chip-off.png` | Clear the box |
| N21 | Low | "Saved" alone on a line at 820. "12 results" under Filters at 320. Sort touches the line below it. Text shows around the filter sheet's button. At 200% zoom the skills page leaves 139 px to read, with text under the Save bar. `11-search-new-820.png`, `63-320-list.png`, `51-phone-filters-ticked.png`, `65-zoom200-you-scrolled.png` | Let the search box shrink, count on its own line under 360 px, Sort 44 px high, a solid bar behind the button, unpin Save in short windows |

## The tasks, in presses
| Task | Presses | How it went |
|---|---|---|
| Find a paid internship I can apply for | 3, typing those words | 59 found, a fitting one on top. By filters 2, if you can reach the pay box (N4) |
| Why it suits me | 1 | Clear, in view, with the posting's words. The best part of the page |
| Save, stage, note | 5 and a scroll | It works, but nothing you can see says so (N8) |
| Keep a search | 1 | Works. Removing one has no Undo |
| Add a missed skill, then take one away and undo | 4 and a long scroll, then 1 and 1 | N15. Undo is very good |
| Business, open a lead, get back | 3 there, 2 back | Only the browser's Back returns you, and the research search is gone |
| Give a first résumé | 3 and a paste | A biology student got the right internships at once, if they press the right button (N2) |

## Measured
- **Keyboard:** arrows move between results, Enter opens and lands on the title, Escape returns, tabs take arrows, the filter sheet keeps focus
  (only "Skip to content" escapes it). Focus after swaps is right except in N17.
- **Contrast:** lowest text 6.9:1, example text 5.4:1, box borders 5.3:1, switch 3.7:1. In high contrast the chosen side is not shown.
- **Targets:** smallest is 30x28 with a taller touch area; lists on a phone are 42 px or more. **Reduced motion:** the loading line and slides stop.
- **Speed:** 105 to 195 ms a press, with the test suite running. No sideways scrolling from 320 px up.

## Words
| Now | Better |
|---|---|
| 2,189 openings from 58 science employers and federal research funding (257 are only announced) | 1,338 science jobs from 58 employers, and 851 federal funding notices |
| Nothing here that fits mentions "leukemia", so these are about Cancer research in general | No grant here mentions leukemia. These are about cancer |
| 23 more NIH notices take any health field, yours too | 23 more NIH grants accept any health topic |
| Nothing is about all of these subjects at once, so these are about at least one | Nothing covers both. These cover one of them |
| Names other subjects, takes undergraduates, 2 of 3 skills | Wants a computer science or engineering degree. Takes undergraduates |
| Your résumé shows it. / This posting names no skills we know | You have the skill it asks for. / (say nothing, and hide the card) |
| We found no skills we know in your résumé. Pick yours and matching can start | We could not find your skills in this résumé. Pick them from a list |
| SQL no longer counts as your skill. / SQL counts again | SQL removed. / SQL added back |
| Keep this search and see what is new next time. / Kept as applied. / Solwise no longer keeps that search | Save this search. / Saved. / Search removed. (One word, Save, for one idea) |
| Only lines from your own résumé, word for word (above a letter that has others) | Everything it says about you is copied from your résumé |
| I am applying for Neuroengineer Intern. Your posting names Machine learning, Python and Data analysis | I am applying for the Neuroengineer Intern role. You ask for machine learning, Python and data analysis |
| Right type, no need seen. / Little seen yet. / They ask. / Seen. (Business) | The kind of buyer you asked for. / No reason found yet. / (remove the last two) |
| The list of research and science opportunities has not been set up here, or cannot be read now | We cannot load opportunities right now. What you saved is below |
| Refine results, Data and maths, programme, Best match beside Fits me now | Filters, Data and math, program, one sort by fit |

## What to cut, in this order
1. **Everything between the search box and the first result:** the résumé strip, the "Keep this search" sentence and up to three notes. One line.
2. **The grey summary in each row.** 324 postings share theirs with at least two others; 24 AbbVie internships all start "Envision spending your summer".
3. **Facts said twice in the panel:** pay three times, the same quote on three tabs, "All 11" and "Edit" going to one page, and generic "Get ready" steps.

## Next to Linear, Stripe, Attio, Ramp and Vercel (from what I know of them, not measured today)
- **List:** theirs are one or two lines a row, with facts in columns you can run an eye down. Yours are sentences that wrap to five or more lines.
- **Detail:** theirs is a full height pane that scrolls by itself. Yours starts a third of the way down and hides its own end (N4).
- **Editing:** they save as you type and confirm in one fixed place. You have a Keep button, lose the note and move the page.
- **Filters:** theirs open from a small button. Yours hold a column open for 160 controls.
- **Where you match or beat them:** the address holds the whole state, the keyboard works nearly everywhere (N17), presses are quick, and reasons come with the posting's words.

## Not tested
Real screen readers (I read the accessibility tree), Safari, Firefox, real phones, a résumé sent as a file, closed postings, and real users.
