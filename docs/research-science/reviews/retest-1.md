# Independent re-test 1 (2026-12-23, 16:05 PT)

By a tester who did not write the code. Their words, unchanged. What was done about each finding is in `progress.md`.

**Verdict: no, not yet. "All fixed" is not true: of F1 to F11, 5 are fixed and 6 partly.** The matching statements are mostly right. The résumé reader still states wrong degrees as sure on common layouts, and country searches fail.

I read code and ran functions only; I opened no page. `discover.css` and `discover_routes.py` were edited while I tested. The reader, match and search files were not. I changed no project source file.

## Counts
| Test | Result |
|---|---|
| 47 ordinary résumés (a 48th dropped as my own bad item) | 34 right, 3 partly, 3 wrong, 7 blank, 0 asked |
| 48 adversarial | 29 right, 6 asked, 13 wrong or lost |
| 59 matches, 109 degree, level, years and eligibility statements | 102 right, 3 imprecise, 4 false; 1 years line missed |
| 26 searches | 13 right, 7 partly, 6 wrong |

- **Blank** means no degree was found and `sure` stayed True, so the "we found X, choose your level" question never appears.
- **Adversarial:** 36 of the 48 lines were tried in two places. Under Experience, 36 of 36 were right. Inside Education, 9 were wrong and 5 asked.

## Findings, by severity

**1. Critical: students stated as graduates when the date sits on the school line above the degree.** This is a very common US layout.
- Input: `Example University  Aug 2024 - May 2028 / Bachelor of Science in Biology / High School of Test 2020-2024`. Gave: Bachelor's, finished, sure. Right: undergraduate.
- The same with `Sept 2022 - Present / PhD in Biology / Test College 2018 - 2022 / BS in Biology` gave a finished PhD. A Master's due May 2027 also read as finished.
- Cause: `read()` looks at the lines below first and takes the next school's date.
- Fix: if the line above has a school and a date, use it. If the dates above and below disagree, ask.

**2. High: MD/PhD on one line loses the MD (F2 again).**
- `MD/PhD, Test University, 2016`, or only `LEO KANT, MD, PhD` with no education section, gives a PhD. 33 physician posts then conflict. PharmD/PhD and DVM/PhD lose the first degree too.
- Fix: keep every level on a line, not only the highest.

**3. High: plain degrees vanish without a question.**
- `BS Biology 2015`, `MS Chemistry 2018, Test University`, `BS Biology Test University 2015`: nothing, because a two-letter degree followed by a subject and then a year is not matched.
- All capitals: `BACHELOR OF SCIENCE, CHEMISTRY, 2009`, `PHD, GENETICS, 2015`, `BS CHEMISTRY, 2009`: nothing.
- Also nothing: BDS, BVSc, BPharm, MChem, MSci, ScM, MHS, B.E., high school diploma, "Rising junior studying Chemistry", "Example College '27".
- Fix: match these. When an Education section exists and no degree is read, ask.

**4. High: country names are not places.**
- "jobs in Switzerland for a mechanical engineer" gives 0 exact and offers California and Texas as close ("does not mention switzerland"). There are 54 open Swiss postings; "mechanical engineer in Geneva" gives 10.
- "jobs in Germany microbiology" also gives 0, though microbiology posts in Berlin are listed.
- Fix: treat a country as a place filter.

**5. High: the new profession filter empties award searches.**
- "dentist research career award", "physician scientist career award", "K08 for dentists", "pharmacist fellowship": 0 results and 0 close.
- Two NIDCR dentist scientist awards and the parent K08 and K23 are in the list.
- Fix: apply that filter only to jobs. For awards, use the word.

**6. High: a job title becomes the subject.**
- `NADIA ISMAIL, PhD / Director, Bioanalysis` gives "You have a PhD in Director, Bioanalysis" on 134 statements. "Senior Scientist, Oncology" does the same.
- Fix: never take a subject from below the name line.

**7. Medium: wrong degree from lines inside Education, or under a heading it does not know** (such as "Laboratory and Clinical Experience" or "Career").
- `Edited PhD theses in Biology, 2020-2024`, `PhD studies in Chemistry, 2017-2019, left without degree`, `Honorary Doctorate`, `Father: PhD in Chemistry…`: each gives a PhD.
- `Master's certificate in Project Management` and `Operated MS (Thermo Q Exactive), 2023`: each gives a Master's.
- `KIM SOTO, BS, PhD`, then a job dated "2018-present", gives a current graduate student.
- `MS in Biology (transferred from PhD program)` gives a PhD.

**8. Medium: false match statements.**
- "MD" for molecular dynamics becomes "PhD or MD or DO" on 4 posts (`479bfd236d758f`, `cf6b543e8b2917`, `e9065ed06a38cd`, `ae060d35a15b8d`).
- A PharmD student is refused by 2 internships that name PharmD (`4eab731d39e628`, `34488f97348f35`).
- A dentist is given a PharmD's years (`e6c4b0ad2ea958`).
- `0e2eb0bc7c5735`: "degree or with 1+ years" is read as both.

**9. Medium: search words.**
- "I just finished my PhD in chemistry, what jobs are there in Massachusetts": 0, because it requires the word "finished". "PhD chemistry jobs Massachusetts" gives 14.
- "part-time lab assistant for college student": 11 results; the ones I saw are CERN studentships and internships. "Lab assistant" is dropped without saying so.
- "histology technician": Histotechnician I is 11th; a Senior Histopathologist is first.
- "women's health" returns "STARBASE Wright Patt". A curly apostrophe gives better results.
- "quantum computing" matches a sequencing job through "Qubit".

## F1 to F11
| | State | Evidence |
|---|---|---|
| F1 | Partly | All 8 named lines right; finding 7 remains |
| F2 | Partly | Right on two lines (only 4 DVM conflicts); 33 when on one line |
| F3 | Fixed | All 8 named degrees read; BDS and others still blank |
| F4 | Fixed | Now asks; CREDENTIALS read |
| F5 | Partly | The 9 named are soft; at least 9 others still refuse with "or an equivalent combination" on the next line (`3566d46cea543c`, `4fdb41268375bb`, `2295f608516351`) |
| F6 | Partly | PhD and 2-year limits kept (22 posts). "Master's with 2 to 6 years" still reads "2 or more" on 11. `ec99f2a02224fe` is still cut at "Ph." |
| F7 | Partly | Named cases fixed; new false field "Qubit" |
| F8 | Partly | CAREER, high school, Boston, pharmacist and veterinarian fixed. Clean energy still puts four NIH notices first. New harm: finding 5 |
| F9 | Fixed in code | Line height is now in rem; not viewed at 200% |
| F10 | Fixed | One odd "equivalent" left (`f9cac0fc75fcf9`). Of the 5 missed degrees I opened one: it is only preferred |
| F11 | Fixed in code | Visa wording added |

## What decides it
1. **Findings 1 to 3.** An ordinary student, an MD/PhD, or someone who writes "BS Biology 2015" gets a wrong or empty level, with no question asked.
2. **Findings 4 and 5.** Country and clinician award searches say nothing exists when it does.

Fix those, retest with new résumés in the date-above layout, and I would expect a yes.
