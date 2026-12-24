# Science audit 1: does Discover tell scientists and students the truth? (2026-12-23)

I am an AI model, not a human scientist or grants officer, and I did not build this. One reader made every judgment here; nobody has checked them.
I audited the files as they stood at 02:54 and `real.db` (592 jobs, 851 funding notices). The builder changed files while I worked, so at 03:26 I rebuilt
the same 1,443 records with the new files and ran the main checks again. **Every finding is still there unless it says *fixed since*.**

**Sample:** 35 random jobs and 25 random notices (seed `science-audit-1 / 2026-12-23 / independent`), all 15 fellowships and all 26 training grants:
101 records, each read in full from its live source. "Whole list" means a check over every record, whose hits I then read.

## Verdict

**Not ready for a scientist or student to rely on.** What it copies is right: titles, employers, agencies, places, dates and amounts matched the live source on
all 101 records, and no quote is invented. What it *concludes* is often wrong, and is stated flatly above a quote that contradicts it. The worst errors
are in what people act on: whether they may apply, by when, and what it pays.

## Accuracy in the sample

| Jobs (35) | Right | Wrong | Missed | Funding (66) | Right | Wrong | Missed |
|---|---|---|---|---|---|---|---|
| Employer and title | 35 | 0 | 0 | Agency and title | 66 | 0 | 0 |
| Place | 33 | 2 | 0 | Status: open or forecast | 56 | 10 | 0 |
| Type (26 right if generous) | 19 | 16 | – | Type | 59 | 7 | – |
| Field tags | 50 | 9 | 9 | Field tags | 30 | 22 | 11 |
| Skill tags | 98 | 11 | 2 | Skill tags | 1 | 2 | 0 |
| Required or preferred, of those 98 | 72 | 26 | – | Who can apply | 54 | 6 | 6 |
| Least degree (24 state one) | 23 | 0 | 1 | Career level (18 state one) | 12 | 2 | 4 |
| Firm, or "or equivalent" | 23 | 0 | – | Award (21 state one) | 14 | 3 | 4 |
| Years asked for (21 state it) | 16 | 3 | 2 | Closing date to act on (56 I could check) | 21 | 18 | 17 |
| Pay (24 state it) | 8 | 0 | 16 | | | | |
| On site, hybrid or remote (16 state it) | 11 | 0 | 5 | | | | |
| Career level (20) | 13 | 3 | 4 | | | | |
| Fields of study accepted (11 lists shown) | 5 | 6 | – | | | | |

## Critical

**C1. "Not stated in the posting" is untrue on 328 of 592 jobs (whole list).** *Pay:* 222 of the 406 postings that give an amount are said not to, among them all 10
postdocs and 17 of the 29 internships that give one: `779ce934edb432` "The minimum base salary for this position is $80,000", `cc1dc87773750a` "$35/Hr USD",
`62763c975a4aea` "$228,000—$358,000 USD". The filter "States pay or award" hides them too. *On site or hybrid:* about 125. *Degree:* 34 (`d86b8f3fe73203` asks for a Ph.D.).
Headings and repeated lines are dropped before pay is read, and a single amount is not understood. **Fix today:** say "We did not find: pay". **Then:** ask Greenhouse
for `pay_transparency=true` and read `pay_input_ranges` (about 155 of the 222), and read single amounts. Where pay is read it is right.

**C2. Who may apply to funding is wrong exactly where it matters to a person.**
- The four NSF postdoctoral fellowships (`f40375b950f9a3`, `91d846a6495cfd`, `ab51c9d9675ded`, `884fff2a2d9ca8`) say "Your university or another sponsor submits the application
  with you." The person submits; the first one's text reads "Proposals must be submitted by the individual, not the host institution". The filter "A person" leaves all four out.
- F99/K00 is for PhD students. `cc8eae826ddaba` is labelled Postdoctoral, tells a new PhD "For people with a PhD.", and so the builder's own question "neuroscience
  fellowships for graduate students" finds nothing.
- `2a63210fe7b809` (Genesis) and `e577e98ccb65a7` (EPSCoR) are awards to universities. A student sees "Fellowship", "Awards up to $25M", "You are the fellow", and in green "Takes graduate students".
- F33 (`30a63a5402fc30`) needs seven years' research after the doctorate; an undergraduate sees no barrier. F30 (`789bbc6c25f670`, `36fcb03e1d982b`) is only for dual-degree
  students such as MD/PhD, yet says "Open to graduate students."
- *Fixed since:* "A person can apply." was shown falsely on 4 of 11 notices, one being NSF's undergraduate programme REU (`8ac82a4c993fc1`). It now tells a student "You would go
  through its research office", which is still wrong: students apply to an REU site.
- *New since:* the checklist turns these errors into steps: "Find a sponsor and talk to its research office early. It submits the application with you."
- **Fix:** one small table by activity code and NSF programme: who it is for, who submits. Read "submitted directly by individuals" and "awards to individuals" as a person.

**C3. The résumé reader gives people degrees they do not have.** Three of my six people were misread. A business junior, whose "Aug 2024 – May 2028" sits on the line above the
degree, became a finished Bachelor's, so "Fits me now" gave ten full jobs and no internship. A technician with an associate degree became a Master's from "high-resolution MS
instruments". An MD ("Doctor of Medicine") became a Master's, from the MPH, and gained Cloud computing from "ICH-GCP certified". Of 37 common ways to write a degree, 15 were read
right; five made a current student look finished. The page then says "You have a Master's degree." **Fix:** look for dates on the line above and two below; take "MS" as a degree
only beside "in", "degree" or a school; read Doctor of Medicine, DVM, DPhil, MBA, MPH, BBA, A.B.; when unsure, ask before matching.

## High

**H1. "Closes" is often not the date to act on.** NIH programme notices (279 of the 389 open ones) have several due dates a year; the page shows the day the notice expires. F31
(`d664e40f7e325d`) says "Closes May 7, 2028"; NIH's own page gives April 8, 2027 as next and April 8, 2028 as last. 19 of the 25 NIH pages I read differ like this, so "Closing: next 30 days"
misses them. Of 257 forecasts, 247 carry an estimated due date in the source but say it is not stated; for 102 that date has passed (`72ffbb72917fc6`, April 2023) and they still read
"Announced for later, not open yet". *Fixed since:* 33 NSF notices said "Closes" in 2076. **Fix:** say "Notice ends" and add NIH's standard dates by activity code; show the estimate; mark forecasts past it.

**H2. All 16 jobs that need a physician mislead.** Ten give a PhD a tick: `9c5be3df27a1a8` wants "MD or MD/PhD, board certified", and a physicist reads "Asks for a PhD. You have a PhD." (the new
checklist adds "Show your PhD."). Six say no degree was found: `f212902bb1dbcd` says "MD required". **Fix:** keep MD, DVM and PharmD apart from PhD.

**H3. Years of experience go with the wrong degree, or mean the reverse.** The first number in the line wins. In 33 of the 95 postings that give years for more than one degree, the lowest degree is shown
with too few years or none: `84b6b50caa3ac4` shows "Bachelor's degree" and "4 or more years"; it asks 14. Three Calico postdocs (`f5fcc8f5c641c9`, `df62304d790161`, `9624e5880e05aa`) want a PhD finished "within the
past 3 years" and show "3 or more years". `cc8c29d3b46556` accepts an associate degree and one year; it shows a Bachelor's and five. `a650776c51539c` takes its 10 years from a colleague's
biography. **Fix:** read the years inside each degree's own clause, show the pair, and skip "within the past", "up to" and "less than".

**H4. The list of accepted fields of study leaves out accepted fields: 173 of 239 lists.** `03a59bcec21ba5`, Head of Investigative Toxicology, lists only "Molecular biology"; the posting says
"PhD in Toxicology, Pharmacology, Molecular Biology". The new heading, "Fields of study it names", is no truer. **Fix:** `tagging.py`, `accepted`: do not drop a field because it also appears elsewhere.

**H5. Terms that mean something else (whole list).** "GCP" is Good Clinical Practice, not Google Cloud, in 14 of 79 Cloud tags: `674a3fc3b9c5b4`, a Clinical Trial Manager, "Asked for: Cloud computing", its only skill.
"MS" is mass spectrometry, not a Master's, in `5622d76a602cdc` and `b4757154b30faf`, which ask for no degree. "Chromatography" is not protein purification in 13 of 33 (`6bebdd3fdc3f34`). "Proteomics" alone
makes 18 of 56 Mass spectrometry tags, some for imaging or spatial proteomics (`62763c975a4aea`). "R" on funding is wrong 8 times of 8 ("15 C.F.R.", "R/R&D"). "Probability" in plain prose ("increase the probability of success") is no maths skill in 7 of 21.
"In vivo" is not animals in brain recording from people (`bf47c8fd8350a6`). "Single cell cloning" is not sequencing (`b717c1cc4721ce`). **Fix:** a word that must, or must not, be near each phrase.

**H6. Fields on funding are right 30 times in 52.** 68 of all 849 tags rest only on an institute's name or a mission sentence: "Environmental Health Sciences (NIEHS)" makes Autism Centers (`79137e431d05f6`) Toxicology, "Helping to
End Addiction" makes joint pain (`9b50ccfd94f778`) Mental health, "Allergy and Infectious Diseases" makes transplant tolerance (`d81ac262cac9c4`) Microbiology. None of the 15 titles about immunity, asthma, allergy,
transplants, inflammation or vaccines has Immunology (`1bca91fe16289e`, "Immune Drivers of Autoimmune Disease"). 300 notices have no field. Jobs do better, but "graduate education" makes a software engineer Science
education (`369facd4ba7f33`). **Fix:** blank out institute and initiative names before tagging; add immune, autoimmun*, allerg*, transplant*, quantum, computing, ocean, antarctic, materials.

**H7. Search swaps a specific word for a broad field in silence, and an agency's short name hides its own notices.** "leukemia" shows 136 results and none mentions it; "malaria" 61, one does; "epilepsy" 116, two do.
"NIH cancer grants" shows 14 of the 67 NIH cancer notices, because the others write the name in full. **Fix:** keep the typed word as a chip, put postings that contain it first and say when none does; index NIH, NSF, NCI and the like.

**H8. No funding notice shows a citizenship rule.** The field is always empty. The four NSF fellowships state it in the text we hold, and NIH requires it for F awards. A student on a visa reads "Open to graduate
students." **Fix:** read it as for jobs, and add it to the table in C2.

**H9. The match ignores the subject of the degree and the years.** A finished business degree is ticked on 204 of 210 postings ("BS in Electrical Engineering", `a0183b63bd14ed`). Of the top ten for six people I judged
27 of 60 sound for "Fits me now" (29 once they corrected their degree) and 24 of 60 for "Toward my goals". The engineer was served well (10 and 8), the MD badly (2 and 2; first result: Director, Biostatistics).
The parent F31 is 83rd for a biology PhD student. **Fix:** name the field beside the tick and tick only when the résumé's field is on the list; rank by years for everyone.

## Medium

- **M1. "Research position" labels about 190 of 549 jobs that are not research:** software, medical liaison, field service, clinical lab, quality, product (`7e79d2cd8a3ad2` security engineer, `0b052278890e81` product designer),
  while the page says "Business and office roles are left out." **Fix:** call the type "Job".
- **M2. Required or preferred is right 72 times in 98.** "Essential", "What you should have" and "Education and Experience" are not seen as requirements; "X; Y is a plus" makes X optional (`c26dd528bdfdab`); "plus 5 years"
  is read as "a plus" and loses the degree on nine jobs (`25bd786a32dcb2`). **Fix:** judge each clause; match "a plus", not "plus".
- **M3. "An organization applies, such as a university. You would go through its research office."** is wrong on the 9 notices only a small business may answer (`6b6845731785d3`), and misleads students on T32, T34 and R25, who
  join a programme that already has the grant. **Fix:** the table in C2.
- **M4. The filter "University or college" misses 85 notices whose text names universities** (60 are NSF's); they say only "Others, see the posting". **Fix:** read the text; drop "Others" as a filter.
- **M5. 23 mentored K awards for postdocs and new faculty carry no level** (`85165773c80ad8`), and "Early career" mixes new graduates with awards for professors (`8ff677b7565545`). **Fix:** by activity code; add "Early-career faculty".
- **M6. Award amounts.** "Awards up to $1000M" is a placeholder (`2c171e3a073dde`) and "Awards up to $6" a slip (`bb2e3d265b688c`). The NSF fellowships' $110,000 to $220,000 is not shown, because it is given as a floor. **Fix:** ignore
  amounts under $1,000 or all nines; show a floor as "at least".
- **M7. One-applicant notices look open to all.** 16 name a single winner (`0be10c8ac1f8c0`: only Mississippi State University may apply); 36 more are limited competitions. **Fix:** label them and rank them last.
- **M8. No level for an associate degree or an MD:** a technician is told "You have no finished degree yet.", a physician "You have a PhD." **Fix:** add both.
- **M9. Work authorization is read on 8 jobs and missed on 12**, as repeated company text (`37e71238a194fa`: no sponsorship, now or later). **Fix:** look for it before repeated lines are dropped.
- **M10. "3 of the 5 skills it names" counts only the 49 the product knows.** SAS is not one (8 of 15 statistics jobs name it), nor HPLC, NMR, X-ray diffraction, histology or GMP. "Python or R" counts as two. **Fix:** say "of the skills we know"; count a choice once.
- **M11. The benchmark flatters the search.** One result counts as a perfect five, and only what the search returned was ever judged. Over five places its 20 typed questions score 0.70, not 0.89. **Fix:** divide by five, and judge
  what a plain text search finds as well.

## Low

- **L1. Fields lumped under the wrong name:** synthetic under Systems biology, protein engineering under Structural, cell under Molecular, HIV and vaccines under Microbiology, heart and lung under "Physiology and metabolic disease".
- **L2. "Research notices on Grants.gov" leaves out** CDC and NIOSH (59), EPA (13), USDA NIFA (4) and IES (2). **Fix:** say so.
- **L3. NIH notices never name the institute,** and "Office of Science" does not say Department of Energy.
- **L4.** Where a job has two levels, only the first level's pay is shown (`3dea3eca3dda21`).
- **L5.** A posting in Japanese (`7a01a593d0246b`) is not marked as such, nor as outside the US. "MD" typed in the search box is read as Maryland.

## Search: my 20 questions

Counting as the builder does: **P@5 0.62, P@10 0.58.** Over five and ten places: 0.43 and 0.29. Counting only full answers: 0.39 and 0.35. The new files give the same first ten for all 20.
Good (0.8 or more): postdoc in neuroscience, K99, flow cytometry associate Bay Area, toxicologist, patch clamp, histology technician, RNA-seq in R, thin film or X-ray diffraction, undergraduate training, DMPK, medical director oncology.
Five of those return only one or two results. Weaker: Alzheimer's trials 0.6, medicinal chemist 0.6 (grants mixed in), vaccine 0.4.
- **Nothing found (5):** "NSF postdoctoral fellowship in biology" (it is in the list, but its text never says "NSF"), "immunology grants for early stage investigators" (H6), "SBIR phase I funding for medical devices" and "funding for climate change
  and ocean research" (every word must match), "summer internship microbiology undergraduate" (none in the list).
- **Wrong:** "quantum computing research funding" gives only a tribal colleges programme; the Qubit Science and Quantum Virtual Laboratory notices are in the list.
- **Against Grants.gov:** its free search puts that NSF fellowship first, lists five quantum programmes in its first seven, and finds 18 for immunology (here 5). **NIH's pages** give every due date, the institute and
  the citizenship rule. **Nature Careers** lists 310 neuroscience postdoctoral jobs; here there are 10 postdocs in all, from three employers, and no university.

## What is sound

All 5,504 quotes are word for word (I ran it again). Read pay matched the employers' own figures 30 times of 30. Git, JAX, Rust and Java had no false hits, and "R" was right on all 64 jobs. K99, F31 and F32 are found by code.
"Unrestricted" is rightly not read as "a person can apply". Unknown facts are mostly called unknown in the match, no odds are given, and the page tells people to check their level.

## What I could not judge

Ten NIH closing dates, because NIH's own site has no page with dates for them and I did not open the attached files; whether late forecasts are dead or only late; how real applicants would grade my 20 questions or the
rankings; and the newer list `real2.db` (AbbVie, CERN, Eurofins). In a glance at 46 of its jobs, sample receivers and publication managers are also "Research position".
