# Independent re-test 5, the search box (2026-12-23, evening)

By a fifth tester who did not write the code. Their words, unchanged.

**Verdict: no, not yet.** The seven original sentences work, except "MA in psychology" (0 results). Ordinary rewordings still return full-looking wrong lists.

**50 new sentences: 27 right, 16 partly, 7 wrong**, about retest-4's rate. Functions only; grades and user shares are my guesses.

**Seven points**
1. MS/MA: partly. "I have an MS in data science": 812 jobs, LC-MS first.
2. Dates: partly. "before the end of march 2027": 0 of 82.
3. Names: fixed.
4. Places: partly. "jobs in la": 2, neither there.
5. Industry: partly. "postdoc to biotech scientist": postdocs.
6. No PhD: partly. "dont have a phd": PhD internships.
7. Typed city: partly. "research associate houston" omits Houston's Laboratory Technician.

**Wrong: came → should have**
- scientist jobs in the uk (2%): San Diego first → 13 UK posts
- i dont have a degree… (3%): all 1,324 → 81
- gap year… med school (3%): "Med Device" → junior lab jobs
- funding to start a biotech company (3%): basic research → SBIR
- mass spec jobs (2%): 4 → 101
- lab technician third shift (2%): 0 → 9 titled "3rd"
- hearing loss grants (1%): bariatric surgery → NIDCD

**Partly**
- Right posts missing or low: medical laboratory scientist california (4%), clinical research no experience (4%), chemistry degree texas (3%), PhD immunology boston (3%), STEM grants for teachers (2%), postdoc san francisco (2%), formulation new jersey (2%), conference grants (1%)
- Poor order or limit unapplied: internships for biology majors (5%), data science internship (4%), undergraduate research (4%), animal research (2%), food science degree (2%)
- Words misread or dropped: wet lab (4%), visa sponsorship (3%), pfizer (3%; one Schrödinger job → "none")

**New harm** (cause inferred from code)
- "MA lab jobs" finds 70, 22 outside Massachusetts; "lab jobs in MA" finds 196.
- "reserch" is not corrected.

**Must fix before release**
1. Lower-case uk, usa, us, la (3%).
2. Towns without postings (4%): "jobs in oakland ca" lists 163 elsewhere, with a note. 25 of 34 such towns do this; say none.
3. "Don't have a degree/PhD" (3%).
4. The person's subject dropped unsaid: data science, biotechnology (3%).

**Can wait:** everything else, including dates, leaving academia, mass spec, shifts, and 103 foreign jobs under "USA".

**What decides it:** those four, about 13% of users, look like answers and are not. With them fixed and rechecked, I would release with the rest open.
