# Independent re-test 3, the search box (2026-12-23, 17:10 PT)

By a third tester who did not write the code. Their words, unchanged. What was done is in `progress.md`.

**Verdict: No. The search box is not good enough for real users yet.** The résumé reader has not got worse.

I ran functions only and opened no page. No project source was changed. Grades are mine alone; user shares are guesses. To repeat: `C:/Users/ajorg/AppData/Local/Temp/claude/s/989869091388/scratchpad/check6/run6.py 1 60`.

## Counts
| Test | Result |
|---|---|
| 60 new searches | 29 right, 18 partly, 13 wrong |
| Retest-1 failed searches (12) | 10 fixed, 2 partly |
| Retest-2 failed searches (13) | 9 fixed, 3 partly, 1 not |
| Pay, 15 results | 15 agree: 11 against the posting's words, 4 only against the employer's pay field |
| 10 résumés | 10 right |

## Wrong (share of users)
| Sentence | Came | Should have |
|---|---|---|
| lab tech jobs in austin (10%) | 4, three software | Lab Assistant, Histotechnician, Research Associates |
| research assistant positions in nyc (10%) | 0, none close | Nearest New York or associate posts |
| masters in public health jobs (5%) | Medical directors | Master's-level posts |
| recent grad with a BS in microbiology looking for work in Missouri (5%) | 0; Iowa first | About 10 junior lab posts in Columbia, MO |
| what jobs can I get with an associate's degree in biotechnology (4%) | Associate Directors | 45 posts asking for that degree |
| I'm a postdoc in immunology and want to move to industry (4%) | 4 postdocs | About 26 industry scientist posts |
| bioinformatics scientist san fransisco (3%) | 3 poor | Twist's bioinformatics post, only "close" |
| grants closing in january (3%) | 5, one right | 68 |
| internships with deadline in the next month (3%) | 1 | 6 |
| clinical trial manager remote (2%) | Research associates, VPs | The 4 manager posts, marked not remote |
| gc-ms (2%) | 101 mass spectrometry, 4 naming it | 12; 8 missing |
| funding for nurse scientists (1%) | 0 | 3 nursing notices |
| NOAA climate change research funding (1%) | One 2012 notice | NOAA's 2027 climate notice |

## Partly
- **Words dropped unsaid:**
  - lab jobs near me (10%)
  - python jobs biology; NSF biology grants (5%)
  - R programming clinical data; SBIR phase I grants for diagnostics (Phase IIB first); organic chemist (first medicinal chemist is 32nd)
- **Too strict:**
  - internships in california summer 2027 (14 of 40)
  - undergrad chemistry internship ("Chemistry Intern" only close)
  - remote jobs for phd biologists; water testing lab analyst; obesity and nutrition research grants
- **Misread:**
  - research associate salary over 80000 south san francisco (pay unread)
  - jobs that sponsor H1B visa in cambridge ma (rightly empty, but searched "sponsor ma")
  - how much does a research associate make
- **Loose:**
  - ecology (asbestos analysts 4th to 8th)
  - which companies are hiring protein engineers?
  - automation engineer lab robotics bay area
  - do any companies here hire people without a degree? (first: a $130,000–170,000 biologist; also a neurosurgeon resident)

## Retests
- **Retest-1, partly:** "pharmacist fellowship" gives only two F30s for dual-degree students. "Part-time lab assistant" gives three internships.
- **Retest-2, not fixed:** "small business grants for medical devices" still misses the MedTech Translator.
- **Retest-2, partly:**
  - ELISA Philadelphia: nearby Pennsylvania posts not offered.
  - Nurse Chicago: the two best are only close.
  - Chemistry New Jersey: 0, and none of 11 New Jersey lab posts offered.

## Pay and biotech
- **Pay means the top of the range.** For "jobs over $100k", 165 of 738 start lower, 10 of the first 25. The chip still says "Pays $100,000 a year or more".
- **Biotech:** the 49 companies are fair. The chip says "Biotech and pharma companies", but nothing says which. 286 of 307 Eurofins jobs are out, including "mRNA Process Development Scientist" in Boston, while LGC is in.

## Must fix before release
From extra probes, outside the 60:
1. **"Lab" and "laboratory", "tech" and "technician" are different words.** "lab technician" misses 35 of 54 such titles; "lab tech" misses 50.
2. **Places as typed.** "jobs in nyc" finds 3 of 36. Lower-case "ma", "ca", "tx" become search words: "research associate cambridge ma" gives 0.
3. **Pay without "k".** "jobs over $90000" gives 0 and "No posting here mentions 90000". "over 100,000" fails too.
4. **"Biology" vanishes after another recognised word.** "biology jobs in Boston" returns exactly the 43 Boston jobs. Say what was dropped, including "near me".
5. **Degrees and moves:** associate's, master's, postdoc to industry.
6. **"research assistant" gives 0 and nothing close.** No such title exists here; offer research associates.
7. **Deadlines:** use the existing closing-date filter, or say the words were not used.
8. **The job-title rule empties funding searches** (nurse scientists).

## Can wait
Typos, GC-MS, ecology, NOAA, questions, the no-degree tail, ranking, pay wording, naming the biotech companies.

## What decides it
Common entry-level titles, cities and pay amounts fail, and the page then looks as if no jobs exist. Items 1 to 4 matter most. With 1 to 8 fixed and new sentences tested, I would expect a yes.
