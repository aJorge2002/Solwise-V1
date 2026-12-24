# Final check of Discover (2026-12-23)

**Verdict: no, not yet.** The list itself is now good enough for a first version: in a fresh sample 2% of job facts were false, and dates, pay, visa rules and student levels held up.
What fails is reading the person. A supervisor's PhD still becomes the technician's when the name is in brackets, an MD-PhD is refused for 38 physician posts,
and a dentist, a DO, an M.Tech and a German doctorate are each read one level or more too low. That error is then repeated on hundreds of postings. Fix F1 to F4, retest résumés, and I would say yes.
"All fixed" is not true: of R1 to R14, 6 are fixed and 8 are not fully. I am an AI model, one reader, and did not build this.

## R1 to R14 (1,327 jobs, 848 notices)
| | State | Evidence |
|---|---|---|
| R1 | **Partly** | "PI:", "Advisor:", "Reported to", reference sections, withdrew: right. Name in brackets or after a dash: still wrong (F1) |
| R2 | **Partly** | Headings are no longer subjects. Now "a professional doctorate in Licensed Pharmacist, California" (F3) |
| R3 | Fixed | 76 of 99 internships state levels; none that asks for a PhD student lacks one; the 6 ids checked are right both ways |
| R4 | Fixed | 65 NSF notices say "Next due date"; none says the notice ends |
| R5 | Fixed | 12 notices say "Its usual due dates have passed"; the 4 ids opened are among them and marked soon |
| R6 | **Mostly** | 26 of 27 named ids no longer state the false number. `ec99f2a02224fe` still wrong; 11 CERN posts lose the upper limit (F6) |
| R7 | **Mostly** | All 21 named ids changed as asked. 9 posts still refuse people whose experience counts (F5); 5 of 164 without a degree do name one (F10) |
| R8 | **Partly** | MD, PharmD and DVM are kept apart on 42 posts. MD-PhD broken (F2), dentists never read (F3) |
| R9 | Fixed | K23 and both audiologist awards right. I did not open the other clinical awards |
| R10 | **Mostly** | 7 of 9 in. Still out: `876378ecfddd59` (R&D Technician II), `61536ec18cfe8b` (Applications Lab Associate II) |
| R11 | **Mostly** | 11 of 15 out. Still in: `4d1e8d9ab665bd`, `6cad9715d427e3`, `47bc2c2582973a`, `ad0f7847827d4c` (supplier quality, plastics) |
| R12 | Fixed | Both ids now tell a mechanical engineer it wants biology. Only these two tried |
| R13 | **Mostly** | All named ids right except `a8c058894bba82` (chip layout, neuroscience; the team does build neural chips). New false field: F7 |
| R14 | Fixed | Clearance, January 3, CAD pay and the 43 high school posts are right |

## Résumés: 25 new ones, 18 right, 3 partly, 4 wrong
- **Wrong:** "DDS … 2017" read as a Bachelor's; "M.Tech in Biotechnology, 2021" as a Bachelor's; "Dr. rer. nat. in Biochemistry, 2020" as a Master's; PharmD given the subject "Licensed Pharmacist, California".
- **Partly:** "Sophomore, Biology major … Expected graduation: May 2029" gives nothing at all; "2016 Ph.D. Ecology and Evolutionary Biology University of Kansas" and "Diplom-Physiker (equivalent to M.Sc. in Physics)" keep the degree and lose the subject.
- The MD-PhD résumé is counted right as read; what the page does with it is F2.
- **35 more short ones written to break it (not in the count):** 11 gave a PhD to someone without one, 1 gave a Master's; DMD, DO, PsyD and Sc.B. were not read; two real PhDs were lost.

## Fresh sample (seed 7741)
| 25 jobs | Right | | Right |
|---|---|---|---|
| Title, employer, type, place | 100 of 100 | Years | 13 of 16 |
| Pay; on site; closing date | 75 of 75 | Career level | 23 of 25 |
| Degree | 25 of 25 | Rules on who may apply | 15 of 16 |
| "Or equivalent" | 20 of 24 | Fields | 36 of 40 |

**Jobs: 321 facts, 307 right, 7 missing, 7 FALSE** ("equivalent" 4: `813cd3d8f251c8`, `597cc960ae1eb0`, `ad930813dabcf0`, `3505c7fd7a2adb`; years 2: `47c35eae5b350e`, `40a1f6030b3b30`; field 1: `3505c7fd7a2adb`).
**10 notices: 65 facts, 63 right, 0 missing, 2 FALSE** (Epidemiology on `a54dcd9b18c4de` and `e683d4ee7ace99`). Skills and fields of study were looked over, not counted.

## U1 to U19
| | State | | State |
|---|---|---|---|
| U1 | Fixed. 8 results, all 8 say they can sponsor. Broken sentence: F11 | U11 | **Partly.** Text and switch now grow; lines overlap (F9) |
| U2 | Fixed. The title comes first | U12 | Fixed. 20 of 20 NIH grants have Similar |
| U3 | Fixed. "lab technician" 74, technicians first; says "no degree" was not used | U13 | **Partly.** Still a thin card, now with a link to who can apply, steps and Save |
| U4 | Fixed. "Mid to senior level"; no HDX-MS degree | U14 | **Mostly.** Gap and pill button right; the side switch is still gone on a phone after a search |
| U5 | Fixed. Undo brought back the note and "Applied" | U15 | Fixed on the rows I saw |
| U6 | Fixed. "No exact match", "7 close ones", each says what it lacks. The phone filter button still says "Show 0 results" | U16 | Icon fixed; focus ring not tested |
| U7 | **Mostly.** NSF is a funder; "high school" is dropped in silence (F8) | U17 | Fixed (code read, not pressed) |
| U8 | Fixed. 10 near ones for Boston; Fellowships for Fulbright | U18 | Not tested |
| U9 | Fixed. No quote cut in a word in 18 grants | U19 | Fixed (code read, not pressed) |
| U10 | **Partly.** For a chemist aiming at neuroscience the first is "0 of 1 skill, toward your goal" | | |

## 21 searches: 13 right, 2 partly, 6 wrong
Right: single cell postdoc; remote bioinformatics; F31 neuroscience; SBIR medical devices; MSL oncology; new faculty grants; PhD ML internship; CRISPR San Diego; H-1B biologist; K08; mass spec with a Master's; NASA astrophysics; part time.
Partly: "summer internship for undergraduates chemistry" (2 results, neither a chemistry post); "jobs for veterinarians" (finds 1 of the 4 posts that ask for a DVM).
- **"NSF CAREER award"**: one result, Mid-Career Advancement. The CAREER program (`8ff677b7565545`) is on the list as a grant and is not shown.
- **"high school student summer research"**: 58 results with MS and PhD internships on the first screen. Nothing says "high school" was not used.
- **"entry level lab technician no degree"**: 4 of the first 6 ask for a degree. It does say so, but "Sample Management Technician (No Degree Needed)" is not up there.
- **"clinical research coordinator Boston"**: "6 results": data engineers, software engineers, a Medical Director. The real one is in Forest, VA.
- **"pharmacist jobs in industry"**: one director post. 140 records name a PharmD in their degree line.
- **"small company funding for clean energy"**: four NIH notices first; the Energy Department's is fifth.

## New findings
**F1 (critical). A name in brackets or after a dash still gives its PhD to the person.** "Lab Technician, Roe Lab (Mary Roe, PhD), 2022-2024" makes a BS holder "You have a PhD." on 176 jobs. So do "— Dr. Mary Roe, PhD —", "Mary Roe, PhD (PI)", "Dr. J. A. van der Berg, PhD", and inside the education section "Thesis: Kinases (Mary Roe, PhD), 2022".
"Applied to PhD programs in Genetics, 2023" gives a PhD in Genetics; "PhD-level coursework" gives a PhD; "Master's coursework (12 credits)" a Master's. **Fix:** stop listing the words before a name. Count a degree only when the line, or a table cell, starts with it or with a school or date. After "Name," it counts only in the first line. Refuse "applied to", "coursework", "-level". Otherwise ask.
**F2 (high, new harm from R8). An MD-PhD is refused for 38 physician posts.** "Asks for an MD or DO. You have a PhD." in 33 as a conflict (`0ddf4449c9e8d3`). The PhD hides the MD that was read. **Fix:** test every degree held, not only the highest.
**F3 (high). Degrees not read or misnamed.** DDS, DMD, DO without full stops, PsyD, Dr. rer. nat., M.Tech, Sc.B., "Doctorate in"; and a licence line taken as a subject. The page then states a lower degree as fact. **Fix:** add them; take a subject only from the degree's own line; when an unknown degree word stands in the education section, ask.
**F4 (high). A real PhD is dropped when the education section lists only the Bachelor's.** "Ian Moss, PhD" with "BS Chemistry, 2009" is a Bachelor's, stated as sure; so is a PhD under "CREDENTIALS". **Fix:** when the name line and the section disagree, ask.
**F5 (high). 9 posts refuse people the employer accepts.** "3 years of laboratory experience may substitute for degree" reads "Asks for a Bachelor's degree", as a conflict: `07f9fe1286fcf6`, `12ce6cfb4a8b91`, `2257f5fc4516d2`, `3505c7fd7a2adb`, `41919e682b0a4a`, `4445962b32f5f0`, `63b9a8871deed7`, `806d2a40fdf3cf`, `aa287b8ef83616`. R6 dropped the line for years and lost it for the degree. **Fix:** such a line makes the degree "or experience".
**F6 (medium). Upper limits are lost on 22 CERN posts.** "2 to 6 years" reads "2 or more", and a PhD is told "It gives none for a PhD" over "a PhD with no more than 3 years" (11, `47c35eae5b350e`). "A maximum of two years" is not shown (11, `6d52c82acb0c4a`). `ec99f2a02224fe` also says "none for a PhD" over "Ph.D. … 8+ years" (cut at "Ph."). **Fix:** keep the upper number and say "at most".
**F7 (medium). False fields.** "Will be exposed to potential food allergens" makes 6 Eurofins jobs Immunology (`ecd1ad67cf9dc3`); "public health" as a phrase makes at least 4 notices Epidemiology. **Fix:** drop both.
**F8 (medium). Searches above.** **Fix:** an award's own name in capitals beats the kind filter; "high school" says it was not used; "PharmD" for pharmacist, "DVM" for veterinarian; a job title that nothing in the place has is "No exact match"; Energy before NIH for energy.
**F9 (medium). Larger browser text overlaps.** At 200% the lines under each title print over each other: size is in rem, line height is fixed at 20px (`discover.css`, `.disc-row-facts`, `-fit`, `-asks`, `-miss`). **Fix:** `line-height:1.5`.
**F10 (low). Words and gaps.** About 84 posts say "or equivalent experience" for "or equivalent education" or plain "or equivalent" (48 AbbVie). About 18 that take a PharmD or MD say "Asks for a PhD" (`0ae35e99b422ce`). 4 that say they are not for PhDs do not show it (`a3a9a45a02232e`, `ab56c780cbd2e1`, `cba5e31c07cbb7`, `6b1f8c8e44150f`). Degree missed on `d86b8f3fe73203` (PhD), `53aff9eb6154a0`, `eb66fb9c9f7fab`, `0105a9e4c7c155`, `271577be099e52`.
**F11 (low). "214 more do not state . Show them"** on every visa search. `_SILENT` in `discover_view.py` has no word for visa. **Fix:** add "whether it sponsors a visa".

Not tested: screen readers, real phones, a résumé file, removing a kept search, the pages behind the notices. Counts marked "about" come from filters I read only in part.
