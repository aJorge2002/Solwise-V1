# Independent re-test 2 (2026-12-23, 16:40 PT)

By a second tester who did not write the code, with new résumés and searches. Their words, unchanged. What was done is in `progress.md`.

**Verdict:** yes for the résumé reader as a first version. No for the search box until findings 1–3 are fixed.

I wrote every résumé and expected answer before running. They are invented, not real users' files. Search grades are mine alone. No project file changed.

## Counts

| Test | Right | Subject only | Asked | Wrong level |
|---|---|---|---|---|
| 60 ordinary | 40 | 3 | 13 | 4 |
| 30 tricky | 23 | 1 | 5 | 1 |

- I had mis-keyed two expected subjects (B05, E01) and corrected them to right.
- **School and date above the degree (12):** 9 right, 1 subject, 2 asked, 0 wrong.
- **Clinicians:** 8 of 8 right.
- **Students (10):** 7 right, 1 asked, 2 wrong.
- **Non-US (8):** 4 right, 3 asked, 1 wrong.
- **PDF text (6):** 1 right, 1 subject, 3 asked, 1 wrong.
- **Asked:** 2 of the 13 were justified, because the résumé gave no level or no date.
- **Match statements:** I judged all 54 drawn, not 40: 45 right, 8 imprecise, 1 false.
- **Searches (25):** 11 right, 10 partly, 4 wrong.

## Wrong levels
- **E02:** `Ph.D. (Biotechnology) — Jadavpur University — pursuing since 2022` gave "a finished PhD". Right: Master's, PhD student.
- **T22:** `PhD in Genome Sciences, started September 2023, on leave of absence since June 2026` gave "a finished PhD". Right: Bachelor's.
- **B09:** `MD/PhD, 2021 – present (expected 2029)`, next line `PhD program: Molecular Physiology and Biophysics`, gave "studying for a PhD and a MD now, with a finished PhD". Right: Bachelor's, student.
- **B04:** `Combined BS/MS in Computer Science and Engineering / Expected June 2027`. Postings then say "You have a Bachelor's degree"; there is none. The page's question doesn't show this assumption.
- **F06:** one-line header `LEONARD FITCH Statistician Rockville MD 20850 …` gave "studying for an MD now". Right: Master's, not a student. Rare.

## False statement
Senior Biostatistician, Natera (e6a8083fe554f9) asks for an "Advanced degree in Biostatistics, Statistics…". For `Master of Science in Public Health, Biostatistics` it said "Yours is in Public Health. Wants Statistics or similar". `MPH in Biostatistics` gets "ok".

The imprecise ones mostly drop a condition:
- Biochemistry Intern (8d710a0a4ff691): "no degree requirement", but it needs Junior standing.
- AI Intern (d29559260b5f22): doesn't tell an Associate holder it needs a Master's or PhD.

## Wrong searches
- `remote biostatistics jobs over $120k`: 0 matches, "does not mention 'over'". $120k is dropped silently. Without the pay words: 10.
- `entry level biotech jobs in Cambridge MA no experience needed`: 0. Without "biotech": 1, the right one.
- `I have a master's in bioinformatics and need visa sponsorship`: searches for the words "have" and "master's".
- `ELISA technician jobs near Philadelphia`: the only match is a Field Service Engineer. "Technician" is dropped silently.

Main partly ones:
- **High school diploma:** 127 good results, under a false note that "High school" was not used.
- **Small business, medical devices:** misses "Small Business Translator: MedTech".
- **R01 cancer immunotherapy:** two of the top three near results are jobs.
- **Nurse, Chicago:** the two ideal jobs appear only as near misses.

## Ranked by users touched (my estimate)
Extra probes, outside the counts:
1. **"Biotech" is a narrow tag.** `biotech jobs in Boston` gives 1 result (a Medical Director), though 122 postings are in Boston or Cambridge. San Diego gives 0 of 31.
2. **Describing yourself fails.** `I have a bachelor's in chemistry looking for lab work in New Jersey` gives 0. So does `I have a PhD in physics and want to work in biology`.
3. **Pay amounts are never used, and the page doesn't say so.** `jobs over $100k` searches for "over".
4. **A degree in progress with only a start date reads as finished:** 16 of 20 wordings, including `2023 –`, `2023 - now`, `2023 to date`, `since 2023`. PhD internships then show a conflict and postdocs show "ok".
5. **Town and state without a comma in the education part:** 9 tried, 4 wrong, 5 asked. `BS Biology, Towson University, Towson MD, 2019` gives "a finished MD".
6. **Needless asking:** `Associate in Applied Science`, `Associate in Science`, `ADN`, a date on the line above the degree, "some college, no degree".
7. **Spelled-out degree names hide the real subject:** `Master of Public Health, Epidemiology`; `Bachelor of Science in Business Administration, Accounting`. `B.S.E. Electrical Engineering` becomes "E. Electrical Engineering".
8. **MD/PhD students with the PhD on its own line:** rare, always wrong in 3 of 3 tries.
9. **MBBCh, Licenciatura, Dr. rer. nat.:** asked, not wrong.

## What decides it
- **Résumé reader:** when wrong, the sentence is usually glaring ("a finished MD"), so "Is that right?" should catch it, except B04. I can't test how many people click Yes unread. Fix 4 and 5 first: they give the most damaging errors.
- **Search:** nothing asks the user to confirm, and failures look like "nothing available".
