# Discover: independent design and accessibility recheck

2026-12-23. Preview at localhost:5071, in-app browser, fictional people, real postings. Looked at 390x844, 820x1180, 1180x800,
1366x768, 1440x900, and 683x384 (what 200% page zoom gives a 1366 laptop). About 35 searches, plus 60 real titles searched back,
80 NIH grants and over 60 job postings opened by script. No project file was changed.

## Score: 7 out of 10 (was 6.5). Not ready to show to customers on their own.
The page itself is now good: calm, fast, keyboard works, results are in view, notes save themselves. What is not good enough is what it says.
Ask for visa sponsorship and you get employers who refuse it. Type a real title and it can say nothing mentions it. Fix U1 to U5 and I
would show it. Until then, only a guided demo with searches you have tried.

| Area | Score | In one line |
|---|---|---|
| Clarity | 6 | Chips and "what it misses" explain most searches, but five common kinds of search mislead (U1, U2, U3, U6, U7) |
| Hierarchy | 7.5 | First result at about 385 px, reason in bold, one main button. "0 results" shouts over right answers (U6) |
| Density | 7 | 3 whole rows at 1366x768, 4 at 1440x900, 2 to 3 on a phone (113 px a row). Facts still wrap as sentences, not columns |
| Consistency | 7.5 | One system on both sides. Small breaks: chips, sheet button, trail, amber rule (U14, U15, U18) |
| Interaction | 8 | Presses are quick, nothing jumps, notes save themselves. Removing a saved item destroys its note (U5) |
| Accessibility | 8 | Lowest text contrast 6.9:1, focus is right nearly everywhere. The browser's text size setting is ignored (U11) |
| Phone | 7.5 | No sideways scroll, good detail page. Filter sheet button and the clipped top need a pass (U14) |
| Words | 6 | Plain and short. But some lines are untrue (U4), cut mid word (U9) or silly ("Does not mention 'am'") |

## N1 to N21
| # | State | What I saw |
|---|---|---|
| N1 | Fixed | A newcomer's typed search is Best match. "protein engineering scientist" leads with Machine Learning Scientist, Protein Design |
| N2 | Fixed | Pasted a résumé, pressed the lower button: 6 skills read, matching on. Two blue buttons still stand together ("See matches", "Save and see matches"): make the first the only one |
| N3 | Fixed | First result about 348 to 386 px down on desktop, 331 to 359 on a phone (was 573 to 694) |
| N4 | Fixed | Both columns reach their end at 1366x768, and the page follows |
| N5 | Fixed | "jobs not in California": 893, none of the first rows there. The no PhD filter keeps 4 "(MS or PhD)" titles, which is right |
| N6 | Partly | Its own examples are gone, "We did not see" and "I know R" are good. New untrue lines: U4 |
| N7 | Partly | SBIR is right now. "postdoc cancer immunology" still leads with 3 grants for organizations. The postdocs are fourth and fifth |
| N8 | Fixed | Stage and note beside Saved, saved on leaving, shown in the Saved list. The note box still shows about 24 letters at 1366 |
| N9 | Partly | No longer the same five. But 62 of 80 NIH grants now have no Similar tab at all (U12) |
| N10 | Fixed | Empty Saved uses the full width |
| N11 | Fixed | With requests blocked: list stays, box unticks, one "Try again", save goes through after. Server error wording read in code only |
| N12 | Partly | One message, fixed at the bottom, nothing moves (0 px). No Undo after removing a saved item or search (U5) |
| N13 | Fixed | No green rows. Amber has its own small problem (U18) |
| N14 | Fixed | Steps and note agree with who may apply. The date is added in place: "Added to your calendar. See calendar" |
| N15 | Fixed | One press on "I know R", with Undo. A search box for skills. Unknown skills say so |
| N16 | Fixed | One line, "13 federal research grants for small companies. Show them". Each side keeps its search |
| N17 | Mostly fixed | Heading "10 results" in full, note read with the count. Two focus jumps left (U19) |
| N18 | Not | Words still run together: "Eligible ApplicantsIndian/Native American" in 19 of 60 grants opened. Also see U9 |
| N19 | Partly | "climate research" gives 55. But a notice for FY 2012 still leads "NSF grants for climate modeling" (U7) |
| N20 | Fixed | Remove a chip and the box clears |
| N21 | Partly | Save bar unpins in short windows, and Saved fits at 820. Text still shows around the sheet's button, and "Saved" is alone on a line at 683 (U14) |

## New findings, worst first
| # | Level | Where and what a person sees | Evidence | Fix |
|---|---|---|---|---|
| U1 | High | **Ask for a visa, get employers who refuse.** The rows say nothing about it | "sponsors visas": 12 results, all 12 refuse ("does not sponsor employment visas"). "visa sponsorship": at least 20 of the first 25 refuse. "visa sponsorship machine learning scientist": the fifth says "not eligible for visa sponsorship" | You already store this. Read visa words as a filter "Sponsors a visa", drop the refusals, and put "Does not sponsor a visa" on rows |
| U2 | High | **A real title is not found, and the page says nothing mentions it** | Typing "Research Internship Open Ecosystem" gives one other job and "None of these mentions 'ecosystem'". That posting exists and closes in 16 days. "ecosystem" was read as Environmental science | Look for the typed words in titles first, always. A title match beats a field guess. (54 of 60 titles came back in the top five) |
| U3 | High | **The résumé outranks what was typed.** Matching on, "lab technician" gives 1,350 results led by Machine Learning Engineer Intern. "no degree" is ignored without a word | Only chip: "Jobs". The exact title "Sample Management Technician" comes sixth. With matching off the same search is right | Typed job title first, fit second. Show it as a chip ("Title: lab technician"). Read "no degree", or say it was not used |
| U4 | High | **Facts that are not so, beside the quote that disproves them** | "1 or more years" from "within one year of completing their PhD". "3 or more years" from "a fixed-term assignment (three years)": 5 of 15 postdocs. "Master's degree" from "HDX-MS". "Show your Bachelor's degree" over "A PhD student". "A senior role" on "Scientist I" and 58 more titles with no senior word (353 checked): the employer's "mid-senior" is read as senior, then shown in quote marks as "Level set by the employer on the posting" | "Mid to senior level" for that value, no quote marks around our words. Drop years that follow "within" or describe the term. Read MS as a degree only near degree words. Say "Show that you are a PhD student" |
| U5 | High | **One press on the bookmark deletes the note and the stage. No Undo** | Saved, note, "Preparing". Pressed the bookmark: "Removed from saved." Saved again: note empty, stage back to Saved. Kept searches also go with no Undo | Undo in the message, as skills have. Keep the note and stage for 30 days |
| U6 | Medium | **"0 results. Nothing matches all of that" above the right answer** | The Shared Instrumentation Grant for a mass spectrometer. The F31 for a PhD student in cancer: it takes any health field, so it does match. Those rows do not say what they miss | Count grants that take any field as results. Otherwise head it "No exact match. 7 close ones" and drop the "0 results" |
| U7 | Medium | **Small words and agencies are treated as search words** | "I am a high school student...": chip "am high school summer", row "Does not mention 'am'". "NSF grants for climate modeling": "Does not mention 'nsf'" on a Commerce notice for FY 2012, first in the list, its 2011 date said twice | Drop "am". Read NSF, NIH, NASA, DOE as the funder. Never lead with a notice over 3 years old. Say the date once |
| U8 | Medium | **Dead ends without the near list** | "paid internships for undergraduates in Boston": two paid Boston internships exist, but the page is empty with two links. "fulbright scholarship": the only way on is "Drop 'fulbright' 2,199" | Show those two as near, "Does not say it is for undergraduates". For fulbright offer Fellowships (15), not everything |
| U9 | Medium | **Quotes end in the middle of a word** in the first card of a grant: "status with th", "For profit organizatio" | 61 of 69 quotes about who may apply, NIH grants. It repeats the bold line above it | Cut at a word, add "…", or hide the quote behind "In its words" |
| U10 | Medium | **"Toward my goals" does not keep its promise** ("use skills you already have") | Biology student, goal Neuroscience: first is Mechanical Engineering Intern, which wants a year of mechanical design. No skill in common | Need one shared skill or a fitting subject, and a goal field the job is about, not the company |
| U11 | Medium | **Larger text in the browser makes nothing larger, and removes parts** | Root text at 200%: titles stay 15 px, while the side by side panel and the Business switch vanish. Page zoom works | Sizes in rem, or keep the column rules in px |
| U12 | Medium | **No Similar tab on 62 of 80 NIH grants**, the shared instrumentation one included, though two sister grants sit under it in the list | Script over 80 grants. 20 of 20 jobs have the tab | Fall back to same kind and purpose, any funder |
| U13 | Medium | **Funding on the Business side is a thin card:** funder, award, link. No summary, who may apply, steps or Save. A search there with no hit offers "Find new buyers" | The same notices are full on the research side | Open the same panel on both sides. For funding offer "Search all grants" |
| U14 | Low | **Phone and narrow.** After a search the box touches the header (0 px) and the side switch is gone. The sheet's button is square, unlike every other, with a row showing in the 32 px under it. At 820 "21 results" wraps. At 683x384 no result is in view | Measured 65 px and 65 px; `border-radius:0`; panel padding 32 px | 12 px above the box. Pill button, `bottom:0` over a solid bar, no padding under it. Count `nowrap`. Saved as an icon under 720 px |
| U15 | Low | **Words in rows.** "Asks for a Master's degree, A senior role, 2 of 3 skills". Chips say one thing twice: "HPLC and chromatography" and "hplc". Business chips sit under the count, research ones above. The trail names the job after a reload and "Discover" after a press | Seen in most job rows | Small "a". One chip per idea. Same place on both sides. One rule for the trail |
| U16 | Low | **The icon for organizations is a bar chart**, so it reads as a score. The focus ring on tabs cuts the first and last letters | Every grant; "Requirements" with the keyboard | A building. 6 px of padding inside each tab |
| U17 | Low | "What you are studying" takes anything and says "Matching now uses this" | "Underwater basket weaving" changes nothing. Kinesiology, History, Computer Science do work, on row and panel | Say "We do not know this subject, so it is not compared" |
| U18 | Low | **Amber is hard to learn.** Lead Biostatistician (Master's, 5 years, 1 of 4 skills) is white and "What lines up". The Director beside it is amber and "Check this before you apply" | Alex, an undergraduate, "remote biostatistics jobs" | Amber when the role level conflicts too |
| U19 | Low | After "I know R", and after "Try again", focus leaves for the results heading | `disc-count` both times | Go to "You have", or back to the button that failed |

## Checked and fine
- **Keyboard:** Tab, arrows in the list, Enter (lands on the title), arrows in tabs, Escape back to the row, Escape out of the filter sheet
  and back to its button. Show more lands on the first new row. Saving keeps focus and place.
- **Subject on the page about you:** changed Biology to Computer Science. The list, the row ("Wants Molecular and cell biology") and the panel
  ("Yours is in Computer Science") all used it.
- **New words:** planned grants ("Not open yet, planned for about Feb 26, 2027"), awards ("Your university or another sponsor sends the
  application with you") and nationality rules with their quotes are clear. The CERN one says the same line twice for two quotes.
- **No console errors. No sideways scroll** at any size. Reduced motion stops all movement (read in the style sheet, not emulated).
- "Fits me now" is no longer offered: with matching on, Best match does that job. That is the right cut.

## Not tested
Real screen readers, Safari, Firefox, real phones, a résumé as a file, a Business side with real leads, the agency frame, a true server error.
