# Security, privacy and code review 1 (independent, 2026-12-23)

I did not write this code. It changed many times while I worked, so every finding was proved again on a frozen copy taken at 03:53 PT; line
numbers are from that copy. The copy (`snap4`) and the proof scripts are in `C:/Users/ajorg/AppData/Local/Temp/claude/s/989869091388/scratchpad/sec/`.
"Fix (checked)" means I tried it on a throwaway copy. No outside service was called, and only this file was written in the worktree.

**Verdict.** Access, owner separation, injection, redirects and résumé privacy hold. The weak part is the reader: what it does with a partial,
odd or hostile answer. Fix 1 and 2 before the sync runs on a server. **0 critical, 2 high, 12 medium, 13 low.**

## High
**1. A partial or changed answer closes opportunities that are still open, and the run says "ok".** `sync.py:38-50,120`, `sources.py:333-346`
The page then says "The source no longer lists it", which is false. Only a completely empty answer is caught. Proof (`test_life.py`):
- One posting's link becomes http: `ok=True, listed=3, kept=1, bad=1`, and that posting turns Closed.
- Greenhouse renames one field: `ok=True, listed=3, kept=0, bad=3`, and the whole board turns Closed.
- Grants.gov says 4 notices, sends 1, then an empty page: `ok=True, listed=1`, and the other 3 turn Closed. Same if one of its three lists is empty.

Fix: count unreadable postings as still listed. Fail the source when more than a few are unreadable, or when most of its live records would
close at once. In `list_grants`, an empty page before `hitCount` is an error (as `list_smart` already does), and so is a list that had notices
and now has none.

**2. One line in one posting freezes the whole sync, with no message.** `tagging.py:144` (`_OPENS`)
`(?:\W*|...)*` repeats a part that can match nothing, so each extra mark multiplies the work. `"• " * 12 + "Our team has a PhD or two."` took 7 to
20 s; 14 bullets did not finish in 30 s. One posting with 20 bullets in a four source sync: after 40 s, 0 sources saved and 0 runs recorded, because
no other thread can run meanwhile (`redos3.py`). Anyone who edits a posting at a listed employer can do it, and a divider line could by accident.
Fix (checked): `^\W*(?:(?:an? |the |...)\W*){0,5}...` gives the same answer on all 1,700 saved real lines that name a degree, reads 5,000 bullets in
2 ms, and the tests pass. Also cut a line at about 2,000 characters: `:179` takes 6 s on one line of 128,000 "(".

## Medium
**3. One odd value in one record breaks every page that shows it, for everyone.** `discover_view.py:27,56,93`, `follow.py:70`, `sources.py:119,349`
Proof (`test_edges.py`, `test_say.py`): a posted date of `0000-00-00`, a deadline of 2027-02-30, or Lever pay of "from 100k" or `1e999` is a 500. On the
real list, one small business notice dated 2027-02-30 makes the Business side a 500 for everyone. A 2 MB title makes the page 4 MB (only `body` is cut).
Fix: check once when saving. A date must parse or becomes "", pay must be finite numbers, and title, place and team are cut.

**4. One broken character, or one answer cut off, loses a whole source.** `sources.py:102`, `sync.py:75,114`
Proof: half an emoji (`\ud83e`) in one title gives `ok=False, UnicodeEncodeError` for that board or all of Grants.gov, nothing saved, every day until the
text changes. An answer cut off (`IncompleteRead`) on 1 of 4 notices: Grants.gov fails, 0 saved, no retry.
Fix: `s.encode("utf-8", "replace").decode()` in `unescape`; retry `http.client.HTTPException` and `OSError` like the others in `get_json`.

**5. A job posted in three places on a small board loses its own text.** `sources.py:131`, `catalog.py:160-163`, `sync.py:81`
Lines found in 40% of postings count as company text. In the saved real answers, 3 of Latent Labs' 6 postings lose all 45 lines: its Member of Technical
Staff job (two places) is missing from the list, and its Machine Learning Scientist has no text. For SmartRecruiters the lines are stored for good: 40
days later, with one posting left, it still had no years, skills or text, while a new catalogue reads them (`test_smart.py`). Nine real postings had
also lost "no visa sponsorship"; an edit just before 03:53 fixed that part.
Fix: count a line once per job title, not once per posting, and do not store the lines for good.

**6. A job in several places changes identity, so a saved one reads Closed while it is open.** `sources.py:291-296`
Proof: a person saved Ashby job bb-1 (Boston). The employer adds New York as aa-9: next run bb-1 is Closed and aa-9 is a new record. The same happens
when the first place is filled. Ashby and Lever ids are random, so it is a coin toss. Fix: when merging, keep the id the catalogue already has.

**7. The day ends at 4 pm in California.** `discover_routes.py:33`, `sync.py:126`
Proof: at 4:30 pm Pacific (7:30 pm Eastern) on Dec 23, a federal notice closing Dec 23 is gone from the results, and one closing Dec 24 reads
"Closes Dec 24, 2026, today". Fix: use the date in `America/Los_Angeles`, as billing does, in both places.

**8. If `outreach.db` cannot be opened, every signed-in page now fails.** `app.py:1706`, called by `base.html:62` and `ui_nav.py:32`
Proof, same damaged file (`robust.py`): on main, Home, Account, Help and Assistant open and only Leads fails. Here all are 500, so Delete all data
cannot be reached. Fix (checked): wrap it in `try` and return False.

**9. Staff of an agency that pays are offered Discover, then sent to the pricing page.** `billing_routes.py:182`
Proof: the menu shows Discover; `/work/outreach` is 200, `/work/discover` is 302 to `/pricing?reason=plan_required`.
Fix (checked): `startswith(("work_outreach", "work_discover"))`.

**10. A catalogue rebuilt in a new file is not noticed until a restart.** `catalog.py:94-97`, `search.py:87`
The version is the number of runs, and a fresh file has the same number. Proof (`test_cache.py`): "8 opportunities", 5 drawn, all "Last seen", three new
jobs not findable; right after a restart. Fix (checked): a random build id written with the file, as part of `version()`.

**11. Saving slows with the size of the list until other sources fail.** `catalog.py:213`, `sync.py:139`
Each changed record scans the whole text index: 3 ms at 1,443 records, 24 ms at 10,000, 292 ms at 100,000. At 10,000, saving 1,000 notices held the
file for 23 s on a quiet machine and about 55 s on a busy one. Past 30 s the others fail as locked: three boards did in the busy run. If `cat.failed`
cannot write either, the whole run dies with a traceback and no report (`test_cache2.py`). Fine today, not after a few more sources.
Fix (checked): `int(oid, 16)` as the text row number (1,000 changes in 0.7 s). Put `cat.failed` in a `try`.

**12. A damaged or older catalogue is a bare error page.** `discover_routes.py:327-335`, `discover_view.py:158,170,179`
Proof: an empty, damaged or cut file, or one renamed column, is a 500 while the menu still offers Discover, and saved items cannot be seen. One field key
renamed in the taxonomy: that grant and the fellowship list are 500. Grants are read again only after 14 days, so reader fixes reach them that late.
Fix: store a version for the shape and the reader. If it differs or SQLite refuses, show the "not set up" page with the saved list; skip unknown
keys; read everything again when the reader changes.

**13. After Show more or opening a row, other buttons still act on the old search.** `discover.js:147,184,191`
Proof in Chrome (`b4.mjs`): open "Manufacturing Intern", press the matching switch, and another job opens while the address names the first, so a person can
save or apply to the wrong one. 75 rows, then Save: the list drops to 25. After each Show more, one arrow key in the tabs skips one more tab.
Fix: fill `back` from the current address when a form is sent; add tab and copy listeners only to a new panel.

**14. Fine today, not ready for 100,000 records.** `search.py:87-113,246-279` (measured with cloned real records, `perf_page.py`)

| Records | Memory added | First page after an update | Page | With matching | Nothing found |
|---|---|---|---|---|---|
| 1,443 (real) | 15 MB | 0.2 s | 0.04 s | 0.06 s | 0.4 s |
| 10,000 | 90 MB | 0.5 s | 0.1 s | 0.2 s | 0.9 s |
| 100,000 | 860 MB | 5 to 12 s | 1.3 s | 3.7 s | 9.2 s |

Each waiting visitor builds a separate copy after an update: three at once took 28 s and 2.7 GB. The server has 2 GB.
Fix: one build at a time while others use the last one; let `wider()` stop after a few tries. Look again before about 20,000.

## Low
15. When a plan ends, a person cannot switch matching off, unsave or drop a search (`FREE_POSTS`, `billing_routes.py:65`), though removing is meant to stay free. The script only reloads the page and says nothing (`discover.js:119`).
16. With more than 200 saved, the rest read "No longer in the list" (60 of 260) (`discover_routes.py:121-124`).
17. "See all 51 from National Institutes of Health" opens 620 (`catalog.py:132`, limit 50).
18. An employer that empties or leaves its board stays in results as "Last seen" for good (still there a year later). Close after about 60 days.
19. If a notice's closing date moves but its page cannot be read, the old date shows as "Listed there on" today (`sync.py:112-120`). Take dates from the list.
20. With "Show them" on, counts beside filters are not what pressing gives: 305 wrong in 1,500 random searches, none with it off (`search.py:206`).
21. "Four requests at once at most" (`sync.py:22`): I counted 7, and 16 to SmartRecruiters. Retries, and no cap on requests, also need an entry in the Architecture Rules.
22. Two skill presses at the same moment lose one (58 of 60) (`discover_routes.py:229-241`). Change it in one transaction.
23. A `back` of more than 120 parts is a 500 after the save went through (`place.py:53`). Catch `ValueError`.
24. `_link` takes any https address, `https://192.168.1.1/reboot` too. `https://evil.example\@boards.greenhouse.io/job` is shown as boards.greenhouse.io and opens evil.example (`sources.py:109`). Refuse backslash, "@" and IP addresses. The redirect check reads such an address the same way (not followed, since that would call out).
25. Script: after one tick on a narrow page, Tab leaves the open filters (`:241`). Back with the cursor in the box keeps the newer words over older results (`:151`). "Skip to content" reloads (`:219`). Save, then a quick press, shows an empty bookmark though it was saved.
26. One "nothing found" address can cost 121 searches (`search.py:276`), and a 20,000 character résumé without spaces costs 0.4 s on every page.
27. Claims not kept: `sync.py:3` "closes nothing" (1, 4, 11); `discover_routes.py:4` "Every change is a POST" (a GET, even from another site, marks a kept search as looked at, `:131`); `own.py:4` saved ones "can still be shown" (12, 16). `count_wider` and `LINK_HOSTS` do nothing.

**Missing tests:** short and malformed answers, a time limit on patterns, the day edge, access code, paywall, agency plan, accounts off, a damaged or older
catalogue, over 200 saved, a sync during reads, and anything at all for the script. The link test tries only `javascript:`.
**Suspected, not proved:** the index reads records and tags in two steps (`search.py:95,105`), so during a sync it can hold a tag without its record (71 or
more of 335 reads) and "Similar" could fail; no page failed in 247 tries. The 40 s limit is per read, so a source that drips could hold a worker for hours.

## Checked and sound
- Accounts off (404), signed out, access code and no plan: nothing got through on any address, GET or POST. With accounts on, every answer and redirect is `no-store`.
- Every POST refuses a missing token, another origin, and cross-site or same-site requests. `back` never leaves the page (eight hostile values).
- Network: https to the five named hosts only; redirects to http, other hosts, 169.254.169.254 or a file are refused. Pages never called out.
- A hostile posting, drawn by the server and swapped in by the script in Chrome: no element, handler or script got in.
- SQL and text search: values are parameters, words are quoted. 2,600 junk addresses gave no error. Search box and résumé patterns never ran away.
- One person cannot see or change another's. The shared index holds public rows only, and each request gets fresh copies.
- No skill, goal or résumé word in any address, log or other person's page. Delete all data clears both files down to the bytes.
- Four writers at once: 160 saves, no error, file intact. Default counts, paging and addresses agreed in 1,500 random searches.

## Could not check
- Live sources, so not how often short or odd answers happen. Linux, Docker, Waitress, Cloudflare (I used Windows and Flask's own server).
- Business side, kept searches, stages, notes and résumé upload arrived while I worked: I tested access, tokens, owners and junk input, not their rules.
- The full suite (told not to run it). The feature's own 297 tests passed at 03:26, and none of them catches the findings above.
