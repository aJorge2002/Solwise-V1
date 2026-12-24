# Recheck of the search box (2026-12-23)

I ran functions only, opened no page and changed no project file. Grades and user shares are my judgement.

**Release the search box as a first version? Yes.** If you can, first fix the "don't require a bachelor's" wording, a leftover of must-fix 1.

## The three must-fix points
1. **No degree: mostly.** "I lack a degree", "do not hold", "no bachelors yet" and "left university without graduating" work.
   - **Still turned round:** "jobs that don't require a bachelors", "jobs not requiring a bachelor's degree" and "jobs that dont ask for a bachelors" list jobs asking for one (about 1%).
   - **Nothing useful:** "i quit college", "people who arent phds", "nonphd".
   - **Traps:** people who have the degree are read correctly. But "no visa sponsorship needed" and "i don't need sponsorship" filter for jobs that *offer* sponsorship (about 1%).
2. **Unknown subject: mostly.** Geography, fine arts, theater and mycology are named as unused.
   - "i studied philosophy, want a lab job": all 1,324 jobs, no word.
   - "majored in microbiology, jobs in wisconsin" (no "i"): 0, though five exist.
   - "bachelors in neuroscience and python skills": neuroscience is set aside, with a note.
3. **LA: mostly.** "la area", "around la", "greater la", "la county" and "la internships" work. Louisiana towns are right.
   - "scientist, la" still shows San Diego and New York; other "..., la" searches find 0.
   - "la nina climate grants" becomes Los Angeles (rare).

## 30 new sentences: 16 right, 11 partly, 3 wrong

**Wrong**
| Sentence (users) | Came | Should have |
|---|---|---|
| work from home data jobs in health (4%) | Medical liaisons and directors; a note says "data" was not used | 9 remote data jobs |
| equipment grants for small colleges (2%) | Tribal colleges, engineering education | NSF MRI, NIH small instruments |
| ai safety research jobs (1%) | Chemistry and statistics jobs | Lila's "AI Safety" jobs, not in the list at all |

**Partly**
- can i get a lab job with a biology degree and no experience (5%): level II jobs first
- lab jobs that pay 30 an hour (4%): 859, not only lab jobs
- entry level chemist indiana (3%): misses "Biochemist - Entry-Level"
- just finished my masters in public health (3%): eight senior jobs, mostly directors
- evening shift lab jobs pennsylvania (3%): 0; "2nd shift" jobs only as close
- project manager clinical trials boston (3%): 0; unrelated close ones
- sr scientist crispr boston (2%): 0; Cambridge jobs not offered
- alzheimers in minority communities (2%): 0; NIA's two training notices not offered
- internship for masters students in statistics (2%): PhD-only ones mixed in
- neurotech startups hiring (2%): 2; no Neuralink
- veterinarian research jobs (1%): a firmware engineer among the first ten

## Regressions
None in my first 40. The first ten results are the same for 37. Chemistry internships and the pharmacist search improved, the bachelor's cancer search is about the same, and the NSF graduate fellowship now has an honest note.

## Must fix before release
Nothing misleads many people. The two reversed wordings (bachelor's not required, sponsorship not needed) are the first to fix.
