# Science recheck: do the fixes to audit 2 hold? (2026-12-23)

**Verdict: much better, and still not safe to rely on for who may apply.** Of the 18 findings checked, 10 are fixed, 3 mostly and 5 partly; one of those (N4) is fixed as named but broken in a worse way. The page still turns people round:
a technician who names her supervisor "Mary Roe, PhD" becomes a PhD holder (R1); PhD-only internships tell a Master's student "Open to graduate students" (R3); 57 NSF notices are said to "end" on what the source gives as the next due date, and the 4 I confirmed at NSF recur every year (R4);
12 NIH notices with no due date left say "several due dates a year" (R5). Fix R1 to R8 before a scientist or student uses it. Forecast dates, nationality rules, CERN's "not eligible" rules and subject comparison can now be trusted.

I am an AI model, one reader, and did not build this. `cat.db` (1,350 jobs, 848 notices) was compared with `raw.pkl`. The code changed while I worked, so I used a copy taken at 13:48 (`snap/`); the one later change I saw (`tagging.py`, 13:49, subjects on internships) is not judged. I opened 9 public pages.

## Part A. The findings

| | State | What I found on the whole list |
|---|---|---|
| N1 forecasts | **Fixed** | All 247 match the raw dates by my own parser; none swapped. 99 say the planned closing day has passed, 39 that the opening day has |
| N2 "not eligible" | **Fixed** | 13 CERN posts carry the rule, all right; a PhD student is refused on 5, an undergraduate is welcome. `0dd3638bd10e48` is no longer listed. `6b1f8c8e44150f` "PhDs are not encouraged to apply" is not shown. The same fault lives on in R3 |
| N3 nationality, permission | **Fixed** | 298 jobs show a rule (was 38). I read all 63 distinct lines and every unshown line with such a word: none missed, one false (R14) |
| N4 the person | **Partly, new harm** | School names and unfinished degrees are right, and the subject can be changed. New: R1, R2 |
| N5 years | **Mostly** | Of 174 jobs with a PhD number beside another degree's, 10 are wrong (was 45 of 116). About 47 of 849 jobs with years state a false number (R6) |
| N6 lowest degree | **Partly** | All ids named are right except `23631c727cfdf5` (no record of its own any more). About 8 false for new reasons, 18 MSL posts too strict, about 25 missed (R7) |
| N7 subjects | **Fixed** | 18 subjects tried against every job whose degree line names them: no "another subject", no "close". Slightly too generous now (R12) |
| N8 career awards | **Mostly** | All ids right; 24 texts read. Two wrong rules (R9) |
| N9 dated calls | **Partly** | `bc91e254211804`, `630685a93c3563` right. 9 first steps read, all right, 5 of them past. New: R4, R5 |
| N10 narrow words | **Fixed** | 297 phrases tried. Those left without a note are other names for the whole field. All 60 "does not mention" and "only in passing" lines I tested are true |
| N11 one applicant | **Fixed** | 15 "one", 19 "already in it", 23 "limited": none wrong. `5942c1ed0a3cb7` (supplements, holders of a grant only) still says only "Organizations only" |
| N12 roles left out | **Mostly** | All named ones are in. About 9 science posts of 249 dropped titles I read are still out (R10) |
| N14 fields | **Partly** | "Ecosystem", Karl Fischer and the employer's own words are fixed. `a8c058894bba82` (chip layout) is still computational neuroscience. New ones: R13 |
| N15 years ticked | **Fixed** | "Your résumé says 12. Check that they are of the same kind." |
| N16 old requests | **Fixed** | The three are out |
| N17 office jobs | **Partly** | The four named are out; about 25 like them are in (R11). "physics fellowship" finds CERN's |
| N18 unknown word | **Fixed** | "Fulbright" 0; "lupus" 21 with "None of these mentions lupus" |
| N19 | **Fixed** | "postbac", interests and supplements for plant science are right |

First audit's rows: C1 mostly (pay missed on 9, "On-site" in the place not read on 9, one closing date missed, R14). C2, H4 (4 of about 800 subject mentions left out, was 304), H8, M4, M5, M7, M9, M10 and L3 fixed. C3 broken again by R1.
H2: a PhD-only job no longer ticks an MD; the reverse mix is R8. H3 is N5. H5, H7, H9 fixed. H6 partly: 297 notices and 264 jobs still name no field. M11 I left out.

## New findings

**R1 (critical). Somebody else's PhD becomes the person's.** Résumé: "BS Biology, 2022 … Lab Technician, 2022 - 2024 / Principal Investigator: Mary Roe, Ph.D." The page: "You have a PhD." on 253 jobs. "Advisor: Dr. Tom Hill, PhD", "PI: Tom Hill, PhD" and "Reported to Tom Hill, MD, PhD" do the same.
If the job runs to the present, she is a graduate student and 56 posts say "Open to … graduate students". A reference "Mary Roe, PhD, Professor of Biology" gives "You have a PhD in Professor of Biology" on 527 jobs. "PhD program in Chemistry, 2018-2020 (withdrew)" and
"M.S. … degree not awarded" count as finished. Laboratory résumés name the supervisor as a rule. **Fix:** a degree straight after a person's name is that person's, unless it is the name in the first line; skip lines with PI, advisor, supervisor, reported to, reference, laboratory of; "withdrew", "not awarded", "not completed" is never finished; count a degree only inside the education section when there is one.

**R2 (high). "You have a PhD in EDUCATION."** A name line "Maria Lopez, PhD", then an e-mail, then the heading "EDUCATION": the heading is read as the subject. It is on 236 jobs for that PhD, 433 for an MD, 200 for an MPH; with "PhD Candidate" they say "are studying Education". The real subject below is not used. **Fix:** never take a section heading as a subject, and prefer the degree that has its own.

**R3 (high). PhD-only internships tell a Master's student they are open.** 25 posts, such as `14bd4f752bd557`, `137d861c7ec333`, `1c13a63dbf2d4b`: "Currently enrolled in university, pursuing a PhD". The page: "Open to graduate students", "Takes graduate students", in green. 7 that want a Master's or undergraduate student say it to a PhD student (`f1b036cfd9b4a7`, `98c901baeb1566`, `304e82d22386ff`).
39 internships also say "Degree: Bachelor's degree" and "Show your Bachelor's degree", over a quote that says PhD or Master's. **Fix:** keep Master's and PhD students apart, and say "A current PhD student".

**R4 (high). NSF's next due date is called the end.** 57 notices, such as `8ff677b7565545` (CAREER), `2ec7bfecc75d0c` (MCA), `8ac82a4c993fc1` (REU), `2dde11ffe6da3a` (Arctic). Page: "Notice ends Jan 15, 2027, with earlier due dates possible" and "The day it ends is only the last one."
nsf.gov on that notice: "January 15, Annually Thereafter … July 15, Annually Thereafter"; the other three are also yearly. The source's day is the next one, and the checklist sends people looking for days before it. **Fix:** for NSF say "Next due date Jan 15, 2027. Most NSF programs repeat." Show the source's `responseDateDesc`.

**R5 (high). NIH notices that are over in practice say "several due dates a year".** 12 end Jan 7, 2027 while the page's own usual dates give nothing before then: `07df6bcc99d8ce`, `1caed77a976723`, `25d01e090e763b`, `3c98e664a8d9f5`, `40194e4492901d`, `4d31581400abdd`, `71893c09e5f532`, `8c186c6356a0ad`, `a0aedb493f97fc`, `b41acdb124bdfb`, `ccbe2651e5af3b`, `eb8dd6ee051aa0`.
NIH's page for the first (PAR-25-069): last due dates October 5 and November 5, 2026, AIDS "Not Applicable". I opened only that one. None is marked as soon. **Fix:** when no usual date is left before the end, say "Its usual due dates have passed"; within 30 days of the end, mark it soon.

**R6 (high). Years, about 47 jobs.**
- 9 Eurofins: "two years of directly related industry experience is equivalent to one full-time year of college" becomes "2 or more years" (`0c64be27b317c5`, which asks "1-2 years").
- 9 Eurofins: "3 years … may substitute for degree" becomes "Asks for 3 or more years" (`07f9fe1286fcf6`, `2257f5fc4516d2`, `5238b4d73711e1`).
- 5: "PhD, or 5+ years of equivalent industry experience" becomes "5 or more years with a PhD" (`989cfad66216d4`, `9a6bc6f5df698a`, `69f20cc515c0ae`, `d0c4c4fa3458e6`, `da618ae5bcf1bc`).
- The number goes to the wrong degree: `c79612555fc048` ("6+ years with a PhD", told 8), `30c3bd89e73db5` ("8+ with a Masters", told 10), `ec99f2a02224fe` (M.S. 10, told 8), `c5ebc502034dcc` (10, told 5), `48aec0d02ce243` ("With bachelor's degree no experience is required", told 4), `ecd1ad67cf9dc3` ("Non-PhD … 2 years", told 2 for a PhD), `609ec6b5d0e040`, `e3637f411a1a40`,
  `9be73fa4bf92de`, `bc48ce9a098d1a`, `8703731980fcbd`, `92795f9aba1da8`, `0a65e36332e0fc`, `e4ccd821c53eb0`, `fb3aea0b680dae`.
- 7 AbbVie MSL posts say 3 where an MSL needs 0-2 (`09bfad801cf1c4`). `f06005c15717a1`: "At least 8 years … preferably within", told 4. `3a44cd126d55b0`: a degree or 2 years, told both.
- **Fix:** drop lines with "equivalent to", "substitute", "in lieu"; "PhD or N years" gives the PhD no number; read "(or N with a PhD)" as the PhD's; read "non-" and "without"; "preferably" after the number does not cancel it.

**R7 (high). The degree asked for.**
- False: `7fa69ec3a7220a` ("PhD in a relevant area", told Master's because of "HDX-MS"); `5622d76a602cdc`, `b4757154b30faf` (no degree named, Master's from "MS-DIAL"); `2c69afb180b8b6` ("a related field plus 7 years" is read as "a plus", so the Bachelor's is lost); `d1faa9e7e7cfda` (Bachelor's and 4 years is enough, told Master's); `16c6e5de07db20` (high
  school or Associate, OR Bachelor's: told Bachelor's); `3336ab4efed5f9`, `96805b80862505` ("(preferred)" told as required). 18 MSL posts take a nurse practitioner or physician associate and say "PhD or a medical degree". `e9d19caf796640` takes a degree in computer science and says PhD.
- Missed, about 25: `096fd9446ee99e` ("minimum of a Master's degree required"), `f990571958eb83`, `98b7b64c0eddb2`, `aa74ba934def2d`, `47054a1495cd86`, `542314de674b65`, `380cbd219bdb2a` (MD), `15f716ce5e2bef`, `39290bfd94c25d`, `cc43bbbf4cf9b0` ("AA in Chemistry"), `09036d3ee6e318`, `6e81aec0f0defd`.
- **Fix:** blank any "MS-" or "-MS" name; "a plus" only at the end of a clause; "preferred" cancels only the words it stands beside; read "OR" between lines; read headings.

**R8 (high). A pharmacist or vet is ticked for physicians' jobs.** Résumé with a PharmD, 36 posts such as `0ddf4449c9e8d3` ("MD / DO … required"): "Asks for an MD or other medical degree. You have a professional doctorate.", ticked. The other way, 4 posts for vets (`185074357f2ea7`, `d65c6946756f07`, `efcd254b21393a`, `f88e928dd5c5fe`: "Doctor of Veterinary Medicine") say "MD or other medical degree" and tick a physician. **Fix:** keep MD/DO, DVM and PharmD apart.

**R9 (medium). Two award rules.** 11 clinical award notices tell a PhD "A PhD alone does not count." NIH's K23 page (`1a4cb7234b4c7f`): "Individuals with the PhD … in clinical disciplines such as clinical psychology, nursing … are also eligible." I checked the K23 only. And `1605698344da2a`, `f8314964848ab5` (audiologists only) say "Open to graduate students" to a neuroscience student. **Fix:** "A PhD counts only in a clinical field"; give the audiologists the one-profession rule.

**R10 (medium). Science posts still left out:** `ffb533c69ef875` (CERN, Technical Studentship, Material & Surface Science; its five sisters are in), `03d1e1f983648a` (Computational Biology, Natera, lost to a team called Business Development), `e4630bad67c139` (Translational Science), `0c7536d8d244f8` (preclinical Study Director), `876378ecfddd59` (in vivo technician), `3c977217309263` (Clinical Imaging), `61536ec18cfe8b` (sequencing lab), `db961edb897d74`, `62a2e9711dd10e` (CERN detector and accelerator electronics). **Fix:** always keep studentships; "science" in a role is science; the title before the team's name.

**R11 (medium). About 25 IT, service and design jobs are in:** `5f1ce26af4d9b4` (cloud, tagged Social science for "unit economics"), `b1ca2425e482d3`, `3b884fe69a8c0e`, `0b052278890e81` (product designer), `73d6286e421db8`, `6d3fd9cf7bbec9`, `4d1e8d9ab665bd`, `d13b9f817e15b1`, `96a87a4c434f54`, `9a4aa2a283f6d2`, `6cad9715d427e3`, `4e9904c14556b6`, `0f34274c4cbb20`, `47bc2c2582973a`, `ad0f7847827d4c`. **Fix:** for these titles ask for a science degree or method.

**R12 (medium). "Or a related scientific discipline" takes any science.** About 40 jobs whose list is mostly life science or chemistry tick a mechanical engineer with no word on the subject (`46e8da6f5d08de`, `59071ed4bd8563`). **Fix:** "related" means near the subjects named.

**R13 (medium). Fields.** "Medical device" in a list of industries makes 26 of 61 jobs Biomedical engineering (`48a8378933e413`); a California licence makes 5 Genetics (`b4509c7286b62e`); NASA's standard text makes heliophysics and astrophysics calls Earth sciences (`56fdb219c1ecd2`, `72555c2606fc80`, `58ab144a626bba`, `83f9a62d948ed1`). **Fix:** skip lines of industries, licences and NASA's standard paragraph.

**R14 (low, but false or missed).** `18fb70b4c912a1` says "Asks for a US security clearance" from a heading; the post asks for none. `5d694de705c2dc`: "January 3 at 11:59 PM PST - Application Deadline", 11 days away, and the page finds no closing date. 43 high school posts say "or equivalent experience" for "or equivalent". 10 posts asking 5 to 8 years are "Early career"
(`0d1de07a87d5e5`). Pay missed on 9 (`3a44cd126d55b0`, CAD; `905e0c4b66d1f7`). "Not about Materials science" on `e5a7c701e9e86d`, which is about materials discovery. 36 NSF notices say "No fixed closing date" and also "The day it ends is only the last one."

## Part B. A fresh sample (my seed)

| 30 jobs | Right | | Right | 15 notices | Right |
|---|---|---|---|---|---|
| Title, employer, type, place | 120 of 120 | Years | 13 of 17 | Title, agency, award | 45 of 45 |
| Pay; on site; closing date | 29, 29, 30 of 30 | Rules on who may apply | 11 of 11 | Type; status | 30 of 30 |
| Degree | 23 of 30 | Fields | 36 of 44 | Who may apply | 15 of 15 |
| "Or equivalent" | 20 of 21 | Skills | 76 of 79 | Dates | 15 of 15 |
| Career level | 28 of 30 | Fields of study | 18 of 19 | Fields | 9 of 17 |
| | | | | Level, citizenship, amount | 4 of 4 |

**Jobs:** 461 facts, 433 right, 28 wrong or missing (6%, was 9%): 15 missing and **13 false** (degree 4, years 4, fields 2, level 1, "equivalent" 1, study 1). **Notices:** 126 facts, 118 right, 8 wrong or missing (6%, was 13%): 6 missing and **2 false** (fields), and 3 with the contradictory line in R14. No NSF notice with a yearly date was drawn, so R4 is not in these numbers.
Résumés: 20 of my own in different layouts; 13 right, 2 left for the person to say, 5 wrong (R1, R2). A second set of 20 short ones was written to probe R1 and R2 and is not counted.

## Part C

Graded: `grades_questions.json` (242: 37 answer, 73 partly, 132 wrong) and `grades_people.json` (75: 23 sound, 14 worth a look, 38 wrong). A wrong place, level or kind that the question states firmly is 0; remote work counted as 1 for a named region. These are only the ungraded results, so they say nothing by themselves about how good the search is.

## What I could not check

- Whether the other 11 notices in R5 have dates of their own; whether the other 53 NSF notices in R4 are all yearly. NSF's pages for three (`7c8e4bba9d0454`, `4ab12db7f31cef`, `c25500c25c2513`) say no due date is coming at all, while the page gives January days.
- The other clinical awards in R9. The page in a browser, the tests, and `tagging.py` after 13:49. Counts marked "about" are my reading of filtered lists. My grades are one reader's.
