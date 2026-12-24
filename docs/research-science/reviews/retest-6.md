# Independent test 9 of Discover (2026-12-23)

I ran functions only and opened no page. Grades and user shares are my judgement. I changed no project file.

**Release? Search box: no, not until must-fix 1 to 3 are done; they are small. Toward my goals: no, hide it.**

## A. The four fixes
1. **uk, usa, us, la: mostly.** uk, usa, us and "tell us" / "let us" are not misread. "la" works only after "in" or "near". "science jobs la", "research jobs la area" and "biotech la" show San Diego or New York jobs as matches. "lab tech la" and "jobs around la" wordings give 0.
2. **Towns without postings: fixed.** 28 town searches; none listed a job elsewhere as a match.
3. **No degree / no PhD: mostly.** The usual wordings work. Failures:
   - "i don't have a bachelors, lab jobs": read as *having* one (66 jobs)
   - "jobs for someone without a bachelors": 169, the first ones asking for a bachelor's
   - "non phd scientist jobs": 266, PhD jobs among the first five
   - "without a masters or phd": 71, bachelor's jobs
   - "haven't got a degree yet", "dropped out of college": nothing useful
4. **Subject dropped silently: mostly.** Data science, biotechnology and public health are used. "i have a bachelors in zoology", "...in botany" and "ba in history" list all 678 bachelor's jobs without a word. "i majored in marine biology" searches for "majored".

## B. 40 new sentences: 20 right, 15 partly, 5 wrong

**Wrong** (user share)
| Sentence | Came | Should have | Cause |
|---|---|---|---|
| regulatory affairs entry level (3%) | 2 LC-MS scientists as matches | The 2 regulatory jobs, shown only as close | Words matched in the body |
| i am a pharmacist wanting to work in industry (2%) | 1, a process engineering director | About 50; "jobs for a pharmacist" finds 51 | "wanting" became a search word |
| phd fellowship for minority students in biomedical science (2%) | 2 audiology fellowships as close | NIH F31 | "biomedical" required in the text |
| early career faculty grants computer science (2%) | 0; 10 unrelated close ones | NSF CAREER, which is in the list | It names no field, so it is never offered |
| nsf graduate research fellowship (3%) | 4 postdoc fellowships, no note | "Not here" | "graduate research" dropped unsaid |

**Partly**
- **Poor order:**
  - summer 2027 internship for chemistry major (5%): PhD-only first
  - cancer research, only a bachelors (5%): directors in the first ten
  - weekend lab shifts (2%): weekday jobs from 7th
- **Good ones missing:**
  - computer science undergrad internship biotech (4%): 0; Ginkgo's not offered
  - data analyst healthcare no phd (4%): 1, in London
  - bioinformatics internship phd (3%): Calico's missing
  - nih opioid addiction (3%): only 4; HEAL notices left among the close ones
  - process engineer bioreactor (2%)
  - biochemist in canada (2%): two Canadian chemist jobs not offered
- **Words misread:**
  - nurse into clinical trials (3%): 0, though the right job is first among the close ones
  - imunology research associate (3%): a clinical trial monitor first
  - community college research (3%)
  - temporary or contract (2%): "or" read as "and"
  - conference travel grants (1%): searches "go"
  - rare disease, february (2%): one unrelated notice

## C. Toward my goals: 40 steps, 12 people
**10 sound, 16 worth a look, 14 wrong.**

**Wrong**
- **Master's student (both steps):** `75a35f1e8a69d6` F99/K00 and `d664e40f7e325d` F31 are for PhD students.
- **Industry chemist (all three):** `cc704514059842` F32, `85165773c80ad8` K01 and `fe0bc19e114206` K99 are for trainees, not a senior scientist of seven years.
- **New environmental graduate:** `9de2586e454f82` and `e74a8e62490368` need asbestos or mold experience; `a6fcafa27146ba` is a supervisor with 3 years.
- **Postdoc:** `8b863b84d06716` Senior Director; `3eeea2b4724129` wants macaque fMRI; `5999a318808f7e` wants a machine learning researcher.
- **Software engineer:** `e211b9a11263f0` is in England, though the page says "In the US". `is_step` reads `states`, which index rows lack, so its foreign-job rule never fires.
- **Nurse:** `60ba05782df327`, a telemetry technician.
- **Physician:** `67d96e17b8ba81` K24 is for mid-career; she started in 2023.

**Clear misses**
- **Nurse:** `330b6cc4573c63` Sr. Clinical Research Nurse (5+ years' nursing; she has 8)
- **Chemist:** `cc8746508d7361` DMPK Scientist, his exact work; pharmacology is only "mentioned"
- **Postdoc:** `cb83d32c33ac7b` and `77a08bd5f6e149`, rodent electrophysiology and optical work, PhD-level; neuroscience is only "preferred"
- **Technician:** `75655fccf5ddf5` (associate degree, PCR), `354bcaf0cbf908`
- **PhD student finishing in June:** `67140c54bb282a`, T cell postdoc
- **Environmental graduate:** `adc6f7490a976e`, field technician
- **Chemistry student:** `253d1f3f121e92`, internship naming chemistry
- **Software engineer:** `752e23d25ffd08`, lab software

**Zero steps:** two people. Right for the teacher, wrong for the technician.

Only 4 of 12 people get any step I graded sound. For the master's student, chemist and nurse, every step is wrong.

## Must fix before release
1. "Don't have / without a bachelor's (or master's)" and "non phd" must never list jobs that require it (about 2%).
2. A subject the app does not know after "bachelors in ..." must be searched or named as unused (about 2%).
3. "la" anywhere as a place is Los Angeles; never show New York as a match (about 1%).
4. Hide Toward my goals. If kept: fix the foreign-job rule, take training awards away from master's students and industry scientists, and read the job's own work (DMPK, nursing, electrophysiology) as the field.

## Can wait
Everything in B. Start with "wanting", NSF CAREER, the graduate fellowship note, and PhD-only internships shown to undergraduates.

## What decides it
The three search faults are narrow, but each shows the opposite of what was asked or hides what was ignored. With them fixed and rechecked: yes to the search box.
