# Science audit 2: does Discover now tell scientists and students the truth? (2026-12-23)

I am an AI model, not a human scientist or grants officer, and I did not build this. One reader made every judgment here; nobody has checked them.
I read the code as it stood at 08:37 and the list `real3.db` (1,338 jobs, 851 funding notices), and compared records with their source's own raw answer. "Whole list" means a check over
every record, whose hits I then read. Later I looked for N1 to N6, N12 and N14 again in the newer `real4.db` with the code of 08:59. **They are still there.** One thing is better: the same
job in several places is one row now (in `real3.db` 50 jobs took 102 rows too many). My grades and scripts are in `<scratchpad>/sciaudit2/` (`grades.json`, `new_questions.json`, `match_grades.json`, `sample.json`).

## Verdict

**Not ready for a scientist or student to rely on.** Of the 28 findings of audit 1, 10 are fixed, 16 partly and 2 not. What the page copies is right, and no quote is invented. Four things stand in the way:

1. **Forecasts give the deadline as the day to expect them** (247 notices). Anyone who waits for that day misses the call. (N1)
2. **Who may apply is turned round or left out.** Five CERN studentships tell a PhD student "Takes graduate students"; they say "PhD students or holders are not eligible". 233 jobs hide a rule on nationality or
   permission to work. (N2, N3)
3. **It says untrue things about the person,** such as "You have a Bachelor's degree in Example University." (N4)
4. **Years go with the wrong degree.** Where a posting has its own number for a PhD, 45 of 116 tell a PhD holder a higher one. (N5)

On questions the builder had not seen, the search finds no more than a plain text search does.

## The first audit's findings

| | State | On the new list |
|---|---|---|
| C1 "Not stated" is untrue | Mostly fixed | Now "We did not find". Pay is missed on 23 of 1,012 that give it (was 222 of 406), 15 of them CERN's; on site or hybrid on 36 (was 125), 7 being "This position is NOT remote" (`09b685e030edf7`); a needed degree on 41. The checklist still says flatly "No closing date is stated": false on 12 CERN student posts ("Application Deadline: 03/03/2027", `75056ae572437b`) |
| C2 Who may apply for funding | Partly | NSF fellowships, F99, F33, F30, REU, Genesis, EPSCoR and small business are right. Clinician awards, K43 and K22 are not (N8) |
| C3 Résumé reader | Fixed for the level | Six new résumés in six layouts: 5 right, 1 asked. 60 ways to write a degree: 54 right, none makes a student look finished. New fault in the subject (N4) |
| H1 Closing dates | Partly | NIH programme notices say "Notice ends", with the usual dates; the two I checked with NIH are right. Forecasts are worse (N1), dated calls remain (N9) |
| H2 Physicians | Mostly fixed | An MD is kept apart from a PhD. The reverse is now wrong: 22 jobs that name only a PhD give an MD a tick, among them CERN's fellowship in experimental physics (`6f6f94c16b19e9`) |
| H3 Years and degrees | **Not fixed** | N5 |
| H4 Fields of study accepted | Partly | 304 of 815 lists leave out a subject the posting names (was 173 of 239): biology 199 times, engineering 57, statistics 41 |
| H5 Words with a second meaning | Mostly fixed | GCP, MS and proteomics are right. A few "chromatography" are still protein purification (`151c0bb8636a8f`). New ones: N14 |
| H6 Fields on funding | Partly | 19 of 22 right in my sample (was 30 of 52). 303 notices still have no field |
| H7 Narrow words widened in silence | Partly | Leukemia, malaria, epilepsy and "NIH" work. 165 other phrases do not (N10) |
| H8 Citizenship on funding | Partly | F awards and NSF fellowships show it. None of the 34 career awards does, though NIH's K08 page asks for it |
| H9 Subject and years ignored | Partly | Subjects are compared, often wrongly (N7). Matching is no better (numbers below) |
| M4 University filter | Partly | About 48 notices still leave universities out: `8ff677b7565545` (NSF CAREER), `6ec766466431bf` |
| M5 Level of K awards | Partly | "Early-career faculty" is on midcareer awards too: `67d96e17b8ba81` "Midcareer Investigator Award" |
| M7 Notices for one applicant | Partly | N11 |
| M9 Permission to work | **Not fixed, larger** | N3 |
| M10 Skills count | Partly | SAS, HPLC, NMR and GMP are known. The words are still "the skills it names", not "of those we know" |
| M11 Benchmark | Partly | Divides by five now. The plain search it is compared with is scored unfairly (N13) |
| L3 NIH institute named | Partly | Search finds NCI and NIAID; the row still says only "National Institutes of Health" |
| M1, M2, M3, M6, M8, L1, L2, L4, L5 | Fixed | "Job"; asked for or preferred right on 84 of 86; placeholder amounts gone; levels for associate and MD |

## New findings: critical

**N1. A forecast's deadline is shown as its arrival (whole list: 247 of 257).** `005bef86ed57a7`, NIH's P50: the page says "Announced for later, not open yet. Expected around Jan 11, 2027". The source
says it will be posted about Nov 9, 2026 and is *due* Jan 11, 2027. 145 of these days are still ahead, and in the middle case the call opens 89 days before the day shown; 39 should be open by now. The checklist adds "No closing date is stated, so it can close without notice."
**Fix:** `sources.py` reads only `estApplicationResponseDate`. Read `estSynopsisPostingDate` too and say "Expected to open about Nov 9 and to close about Jan 11. Both can change."

**N2. "Not eligible" is read as what is asked for.** `660b05d3f6cc2d`, `75056ae572437b`, `770006b65e2622`, `ba007c597209c5`, `e2cc0c84ee52c8`: "PhD students or holders are not eligible." A PhD student sees green, "Takes graduate
students"; an undergraduate, who can qualify, sees a warning, "For graduate students". `0dd3638bd10e48`: "Applicants with a Bachelor's, Master's or PhD degree are not eligible." The page: "Degree: Bachelor's degree", a tick for a PhD holder,
and the step "Show your Bachelor's degree." 14 CERN posts shut PhD holders out; none says so. **Fix:** in `tagging.py`, a line with "not eligible", "not required", "not encouraged" or "without" never sets a degree or a level; show it as a rule, in its own words.

**N3. 233 jobs hide a rule on nationality or permission to work (38 show one).** 33 at CERN: "You are a national of a CERN Member State or Associate Member State" (`01c6ec0e123b2b`, where a student in the US sees green, "Takes
undergraduates"). 197 at Eurofins: "Authorization to work in the United States indefinitely without restriction or sponsorship" (`56fe7a420ea3db`); `350dbec800e087` names OPT and H1B. `137aad68e9414b` needs a US security clearance.
**Fix:** `_VISA`: add "authorization to work", "eligible to work", "without restriction or sponsorship", "national of" and "security clearance", and look before repeated lines are dropped.

**N4. Untrue statements about the person.**
- *The school becomes the subject.* "B.S. Biology, Example University, 2021" gives "You have a Bachelor's degree in Example University." on 178 jobs. With "College of Arts and Sciences" in the line, 447 jobs compare that instead and
  mark the person down. "Doctor of Medicine, Test School of Medicine, 2013": "You have a professional doctorate in Test School of Medicine."
- *The unfinished degree's subject goes on the finished one.* A PhD candidate in Neuroscience with a B.A. in Psychology reads "You have a Bachelor's degree in Neuroscience." on 179 jobs, and is compared on it on 453 more.
- The page about you does not show the subject, so nobody can see or correct it.
- **Fix:** `degrees.py`: never take a phrase with University, College, School or Institute as the subject; keep one subject for each degree; show it beside the level with a way to change it. When unsure, say only the degree.

## New findings: high

**N5. Years (H3, whole list).** `e7c3e08b77d22a`: "PhD ... typically 6+ years"; the page: "Asks for 14 or more years of experience." `16f05511807cae`: "Ph.D. (6+ yr experience), Master (12+ yr experience)"; the page: "12 or more years of experience with a
PhD". `b51540b37031b8`: 8, told 16. For a PhD 45 of 116 are wrong, all too high (3 told as 8 in the middle case); for a Master's 58 of 198. `98fced72027613` asks 8 of a Bachelor's and says 3. About 50 more are missed ("At least ten years",
`5515ac51ed1b3c`). **Fix:** only the one line that names the lowest degree is read. Read every requirement line, clause by clause; when numbers differ by degree, show all of them or none.

**N6. The degree asked for is wrong on 32 more jobs.** 18 take an associate degree or less and say Bachelor's: `803e0c87e79f1e`, `ca2692ccddfc41`, `d83caef0149bf7`, `e716aeda66ebf7` ("Associate's or Bachelor's degree in Microbiology"), `eeb08cdcdc58b8` (high school
diploma). A technician with that degree is warned off and finds the first four at places 88 to 92. Also `23631c727cfdf5` ("BA degree recommended but not required") and `8cb8c649b3b52e` (doctorate needed, says Master's). Missed: `4c839421df276e` ("Medical degree required").
**Fix:** take the lowest degree named in an "or" list; read "medical degree" in small letters.

**N7. Subjects are compared wrongly (H9, whole list).** For a B.S. in Biology, 196 jobs name biology: 19 say it is another subject (`0c64be27b317c5` asks "degree in biology, chemistry"; the page: "names Chemistry. Yours is in Biology."), 109 say "close. Check
that they accept it", 21 tick it. For a PhD in Statistics, 68 of 81 say "close", and `9cf5fd21098e76` ("Advanced degree in Statistics") "names Biotechnology, Clinical research". **Fix:** the plain words "biology",
"statistics", "engineering" and "food science" are not in `taxonomy.py`; add them, and look for the person's own word in the posting before comparing fields.

**N8. Career awards described for the wrong people.** K08 (`c727e100025db3`, `2ceedaaffa125b`), K23 (`1a4cb7234b4c7f`, `499d440b2d5042`) and K76 (`0dd71a636ab9ad`) say "for new faculty and researchers who have a doctorate". NIH's K08 page wants a "clinical doctoral degree".
K43 (`566417cb989625`) takes only institutions in low and middle income countries; the line on who applies does not say so. Six K22s are for NIH's own fellows (`68f5357bce4082`). KT1, KC1, KR1 and KS1 are unknown (`576f38c7d996fb`). NASA's fellowship for graduate
students (`c3c87c3fa11c34`) is a "Grant" with no level. **Fix:** add these to the table in `awards.py`.

**N9. Dated NIH calls show only the last day.** 55 of 109 have run or will run over 400 days. `bc91e254211804` says "Closes Dec 23, 2027"; NIH lists Feb 11, Jun 17 and Oct 21, 2027, and Dec 23 is no due date. `630685a93c3563` (NASA) says "Closes Jan 15, 2027"; its
required notice of intent was due Nov 16, 2026. **Fix:** say "Notice ends" for these too, and "Check the funder's key dates".

**N10. 165 of the 375 phrases the search knows are still widened in silence.** Fewer than half of the results contain the phrase and no note says so. "heart disease grants" gives 52; none says heart disease, and the first is about liver disease (`fe16dce8338914`).
"microbiome": 5 of 102. "immunotherapy": 2 of 83. "cryo-EM scientist": 5 of 50. Some are plain synonyms, which is fine. **Fix:** treat every phrase narrower than its field as leukemia is treated now.

**N11. "Not open to all" is wrong on about 17 of 55 notices, and missing where it is true.** Wrong: `51c2eeb6ec56a6`, `db3d94cdc9b128`, `4185549fe268dd` (open to a class of institutions). Missing: `0be10c8ac1f8c0`, audit 1's own example: "The only eligible applicant is
the Mississippi State University". **Fix:** "Limited Competition" alone is not one applicant; read "only eligible applicant" and "sole source".

**N12. Science roles are left out (seven employers read; the numbers are the source's own).** CERN: Summer Student Programme (744000159603499), Doctoral Student Programme (744000166237984). AbbVie: mRNA Process Development Intern (3743990017248506), Director I, Nonclinical Safety
(3743990017231016, "PhD or DVM required"), and 11 titles with "MSL" while 15 like them are kept. Eurofins: Materials Science Analyst, TEM (744000167810749), Analyst I, Metals (744000167239479). Arc's were rightly left out. **Fix:** always keep student programmes;
know MSL, analyst and nonclinical; read the text when a title settles nothing.

**N13. The number for a plain text search is unfair, so do not quote it.** The script prints 0.375 for the builder's set. It counts the four questions with no text as zero, and every result nobody graded (54 of 100) as wrong. With all of them graded it is 0.61.
**Fix:** leave those four out, grade what the plain search finds, and print how many are ungraded.

## New findings: medium and low

- **N14 (medium). Fields taken from other people's words.** "Ecosystem" alone makes 12 of 23 jobs and about 10 of 25 notices Environmental science (`d38bcd46553705`, a contact centre; `a0f95ff3cd2678`, open source software). Eurofins' sentence about itself makes 43
  environment labs Pharmacology (`d085c77fcb6a32`). A department's name makes chip design "Toward your goal" of computational neuroscience (`a8c058894bba82`). "Karl Fisher" titration is marine science (`4d1bd2eb4f0a2c`). **Fix:** ask for a second word nearby, and skip lines about the employer.
- **N15 (medium). Years are ticked without what they are years of.** 12 years in insurance get a tick for "9+ years of biostatistics experience in pharmaceutical, biotechnology industries" (`53d9717983c069`). **Fix:** quote the posting's words and never tick.
- **N16 (medium). Old requests for information say "Announced for later, not open yet":** `517ebd48bd8d35` (June 2020, "does not constitute a solicitation"), `0bd1272dd1b38a` ("sources sought"), `32325a919fba79` (answers due 16 May 2025). **Fix:** leave them out.
- **N17 (medium). Ten office or IT jobs are still in:** `7e79d2cd8a3ad2` (security, named in audit 1), `a92d662ca0aa4b`, `f6e37e27ed792c`, `e3cb06f709dda3`. CERN's research fellowship is a "Job", so "physics fellowship" misses it. **Fix:** ask the text for science work; read "fellowship" in a title as one.
- **N18 (medium). When the only word that matters is unknown, everything is shown:** "lupus funding" gives all 851 notices, "Fulbright scholarship" all 2,189. The note is honest, the list is not an answer. **Fix:** show no list, and offer the nearest fields.
- **N19 (low).** "postbac program" says no posting mentions it; `397710234b159b` is a "Postbaccalaureate Research Education Program". "Any health field, yours too" includes one only for people who already hold a grant (`5942c1ed0a3cb7`) and is offered for plant science.
  "Interests: moving into biostatistics and public health" counts as a field the résumé shows. **Fix:** search by word start; skip supplements and lines of interests.

## Numbers

**Sample: 40 jobs and 20 notices, new seed.** Jobs: 697 facts, 61 wrong or missing (9%), about 21 of them false statements. Notices: 168 facts, 21 wrong or missing (13%).

| Jobs | Right | Jobs | Right | Notices | Right |
|---|---|---|---|---|---|
| Title, employer, type, place | 160 of 160 | Years | 18 of 27 | Title, agency, award | 60 of 60 |
| Pay; on site; closing date | 39 of 40 each | Field tags | 62 of 76 | Type; status | 19 of 20 each |
| Degree | 37 of 40 | Skill tags | 86 of 89 | Who may apply | 16 of 20 |
| "Or equivalent" | 26 of 29 | Fields of study, whole list | 16 of 26 | Dates | 14 of 20 |
| Career level | 29 of 30 | Rules on who may apply | 1 of 14 | Fields | 19 of 28 |

**Search, over five places.** Plain means an ordinary text search of the same list, its first five graded too.

| Questions | Page | Right of those shown | Finds nothing | Plain | Plain, right of those shown |
|---|---|---|---|---|---|
| Audit 1's 20 (I graded the 73 missing) | 0.65 (was 0.43) | 0.81 | 1 (was 5) | 0.67 | 0.67 |
| My 15 new ones | 0.35 | 0.53 | 3 | 0.39 | 0.39 |
| The builder's 20 typed ones | 0.83 | 0.94 | 0 | 0.61 | 0.61 |

Good: biology internships, entry level microbiology, fellowships a person applies for alone. Bad: "fellowship for a PhD student in cancer biology" finds nothing, though the F31 (`d664e40f7e325d`) is there; "career award for postdocs moving to a faculty position" gives six
postdoc jobs and no K99; "shared instrumentation grant for a mass spectrometer" finds nothing, and plain puts the right one first (`507692c2556f04`). One extra word empties the list.

**The builder's grades.** Of 25 drawn, one is no longer listed. I agree with 18 of 24 and would lower six, each by one step: `46d37ad8dbf1ec` and `07caaf528b5ac5` (remote bioinformatics, 1 to 0), `588e00bed434ce` (asks for biomedical engineering students, 1 to 0),
`6558903e82f6fc` and `34a5730c01427a` (CRISPR only as an example, 2 to 1), `272c834d88421e` (a first job, for a PhD candidate, 2 to 1). None should be higher.

**Matching, first ten for six people.** "Fits me now": 16 of 60 sound and 12 worth a look. "Toward my goals": 7 and 13. Audit 1 had 27 and 24 for other people. Biologists get chip and electrical engineering internships; a neurologist's first goal is a job for an associate
degree (`8e2fcba58c5df9`). What a person can win alone is far down: F31 71st and F99 70th for the neuroscience student, K99 340th for the postdoc, NSF's undergraduate programme 602nd for the undergraduate.

## What is sound

All 11,434 quotes are word for word (I ran the check). Read pay is right. The 12 organization cards I compared with ror.org all match. Of the 15 notes about relaxed
searches in my 50 trial questions, 14 were true (N19 is the other). NIH's usual due dates are right where I checked. No odds are given, and an unknown fact is mostly called unknown in the match.

## What I could not check

I opened few pages: three at NIH, about a dozen postings. I did not use the page in a browser or run the tests. I read `real4.db` only for faults already found. Whether real applicants would grade as I did, whether the 102 forecasts past their date are dead, and what the other 50 employers' lists leave out, I do not know.
