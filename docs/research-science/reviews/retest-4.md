# Independent re-test 4, the search box (2026-12-23, evening)

By a fourth tester who did not write the code. Their words, unchanged. What was done is in `progress.md`.

**Verdict: no, not yet.** It is close, and the remaining blockers are few and specific. I ran the functions only, opened no page and changed no source file. Grades are mine; user shares are guesses.

**60 new sentences: 34 right, 17 partly, 9 wrong** (retest-3: 29, 18, 13, on other sentences).

## The 8 points
The original sentences now work, except as noted. Most gaps are in variations.

1. **Lab/tech: fixed** (60 of 64 titles).
2. **Places: fixed** (NYC 36 of 36). Portland and "st louis" still fail.
3. **Pay: fixed.**
4. **Biology: partly.** Biology and "near me" work. "Lab" is still dropped unsaid.
5. **Degrees and moves: partly.**
   - "MS in chemistry" is read as Mississippi: 0 results.
   - "postdoc looking for industry jobs" gives 15 postdocs.
   - The original postdoc sentence puts directors among the first six.
6. **Research assistant: fixed.**
7. **Deadlines: partly.**
   - "grants due before march 1" shows the 31 closing in March and none of the 127 due earlier.
   - "NIH deadlines in june 2027" finds 0 of 10.
8. **Funding for a profession: partly.** Nurses are fixed. "grants for physician scientists" finds 1 of about 12.

## Wrong
| Sentence (users) | Came | Should have |
|---|---|---|
| lab assistant houston tx no experience (4%) | 0; Wisconsin offered | Houston's Laboratory Technician, shown nowhere |
| science jobs in LA (3%) | Louisiana | Los Angeles area |
| lab work in portland oregon (1%) | 0; "does not mention portland" on Portland jobs | 12 |
| teacher looking to switch to biotech (2%) | 0, "switch teacher" | Entry-level jobs |
| work in a hospital lab (2%) | Grants first | Clinical lab jobs |
| funding for a nonprofit doing community health (2%) | Drones, oceans | Community health notices |
| who funds research on sickle cell disease (1%) | Mostly jobs | NIH notices |
| sales rep for lab equipment (1%) | 12 unrelated | "None" |
| patent agent (<1%) | 11 AI-agent jobs | "None" |

## Partly
- **Limit not applied:**
  - bioinformatics, phd not required (3%): 12 of 36 ask for one. The note says only states can be excluded, yet a no-PhD filter exists.
  - bachelors in biology (4%)
  - python and SQL, genomic data (2%)
  - just graduated, biochemistry, boston (4%): two of four need a PhD
  - high school senior (1%): 1,324 jobs
- **Nearby places not offered:** boston internships (3%); research associate, redwood city (2%)
- **Poor first results:**
  - research scientist cambridge ma (3%)
  - lab jobs paying 60k (3%): engineers 1st and 3rd
  - ms in statistics (2%): LC-MS first
  - neuroscience degree (2%): medical director 4th
- **Words misread or lost:** MD non clinical (1%); technical support scientist (1%), 906 results; K08 clinician scientist (<1%); monkeys (<1%)
- **Other:** neuroscience postdoc, misspelled (1%), misses Biohub's; fellowships due this month (1%), near ones give no reason

## Harm from the rules
- **Spelling:** 7 of 458 correct words were changed. "Moderna jobs" becomes "modern" and returns all 1,324 jobs. Also electrician to electrical, maize to maze.
- **Titles:** "statistical programmer" gives 0 and nothing near; 6 such posts exist.
- **States:** "CT imaging scientist" is read as Connecticut, "MA in psychology" as Massachusetts.
- **Pay:** "401k benefits" is read as $401,000.

## Must fix before release
1. "MS" and "MA" as degrees, not states (about 4%).
2. "Before" a date must mean before; a year beside a month must not empty the list.
3. Never "correct" Moderna or other real names.
4. Portland, "st louis", Los Angeles and LA.
5. A postdoc or PhD wanting "industry jobs", however worded.
6. "phd not required" should use the existing filter.
7. A job in the typed city must appear at least as near (Houston).

## Can wait
Statistical programmer, unknown titles, nearby cities, "lab" dropped unsaid, ranking, nonprofit and "who funds" wording, physician scientists, CT, 401k.

## What decides it
Common wordings still give a confident wrong answer: an empty list, the wrong state, or dates after the deadline asked for. With these seven fixed and rechecked with variations, I would say yes.
