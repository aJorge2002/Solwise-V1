# Discover: independent design and accessibility audit 1

2026-12-23, 02:54 to 03:17 PT. Chrome 159, both frames, fictional people, real postings. The page's own files did not change while I
tested. Pictures are named by number in `C:/Users/ajorg/AppData/Local/Temp/claude/s/989869091388/scratchpad/ux/shots/`.

## Verdict
**Not ready to show.** The base is good: calm, readable, the same type and colours as Leads, strong contrast. But the two things a
newcomer is most likely to do both fail: the example in the search box finds nothing, and "Add a résumé" leads into the sales pages and
does not come back. The page also says "A person can apply" on grants a person cannot apply for, and its tabs are cut in half on
ordinary laptops. Most fixes are small.

35 findings: 1 critical, 10 high, 15 medium, 9 low.

## Findings
| # | Severity | What | Where, and how to see it again | Why it matters | Smallest good fix |
|---|---|---|---|---|---|
| 1 | Critical | **"A person can apply" is wrong.** The green tick shows on 11 grants; on 4 the page's own quote does not support it. Two are for small businesses only, one for institutions only, one quotes a rule about lead researchers | `?id=1485459d18f87b`, `979c8aac6da419`, `1cceeddf947cc9`, `8ac82a4c993fc1`: compare Overview with Requirements. Pictures 86, 87 | Who may apply is the main promise. A wrong yes can cost someone weeks | Say yes only when the quoted words name individuals as applicants. Otherwise "Not clear, read who may submit". Show the quote under the claim |
| 2 | High | **The panel's tabs are cut in half.** The row gets 20 to 32 px of the 45 it needs, so labels are sliced and the selected underline is gone. In a short window, or with JavaScript off, the tabs vanish | Matching on, window 1366x640, 1440x770, 1536x730 or 1280x665; also 844x390. Pictures 170, 167 | It looks broken on ordinary laptops and hides the proof | `.disc-tabs{flex:none}`. Tried: 45 px at every size |
| 3 | High | **The example in the search box finds nothing.** There are no computational biology internships in the list | New person: type the grey example, Enter: "0 opportunities". Picture 240 | It is the first thing a newcomer will try | Use one that works ("Machine learning jobs in drug discovery" gives 40) and a test that fails when it finds none |
| 4 | High | **"Add a résumé" is a one way trip.** It opens Leads: Find buyers, sender details, Approve, Reject. Its content never mentions Discover, and matching is still off afterwards. 5 presses in all | New person, press Add a résumé, paste, save. Pictures 110, 111 | The main next step feels like the wrong product | Take the résumé on the skills page and return with matching on. At least: a "See what fits you" link back |
| 5 | High | **Fit labels contradict their numbers and the order.** "Strong alignment, 3 of 5" but "Possible stretch, 4 of 4". "Not enough information" above "2 of 2". With Python removed, "Possible stretch" ranks above "Strong alignment". 97 of the first 200 are "Possible stretch", 1 is "Strong" | Matching on, first 40 rows; then remove Python. Pictures 14, 85 | Explaining fit is the reason for the page. If label and count disagree, neither is believed | Say the reason, not a grade: "3 of 5 skills, your field, open to undergraduates" or "Asks for a PhD". Count required and preferred skills apart |
| 6 | High | **Related and Organization items throw the search away.** 2 results become 1,443 while the old words and ticks stay on screen and no row is selected | Search "postdoc in neuroscience", open one, Related, press the first. On a phone, Back to results then shows all 1,443. Picture 12 | The page says one thing and shows another | Build those links from the current search, as the rows do |
| 7 | High | **The page can go dead.** It looks normal, but nothing can be pressed or scrolled. Escape stops working after one press | Open Filters at 1280 wide, then widen to 1440 (or zoom out, or turn an iPad Pro). Picture 41 | Only a reload helps, and nothing says so | On resize, close the filter sheet when it no longer covers the page |
| 8 | High | **Funding a person cannot apply for is not marked unless matching is on.** Of 1,443, only 603 are marked open to a person. The filter for it is closed and off screen | New person, tick Grant. "grants for individuals", "grants I can apply for" and "grant for a person" all lead with grants for organizations. Pictures 70, 68 | More than half the list is not for the person reading it | Put "Organizations only" on the row and in Overview for everyone. Move "Who can apply" to the top, open. Read those phrases as that filter |
| 9 | High | **"Turn on" can do nothing, for ever** | Save a résumé with no skill the page knows, press Turn on: still "Résumé matching is off". Picture 211 | A dead button with no reason given | "We found no skills we know in your résumé. Pick yours", linking to the skills page |
| 10 | High | **"Saved" loses its name.** Under 1,360 px only a bookmark and "0" are left, and a screen reader hears "0" (WCAG 2.4.4, 4.1.2). From 768 to 1040 px it also falls onto a line of its own | 1280, 1024 and 768 px. Pictures 20-on-1280, 20-on-1024 | Saved work is hard to find, and the row looks broken on tablets | Keep the word down to phone width. On a phone, hide it from sight only |
| 11 | High | **On a phone, Back to results goes to the top of the list** | 390 px: Show more, open the 38th result, Back to results. The browser's own Back keeps the place | People open several results in a row; each one loses their place | Add `#o-<id>` to the link |
| 12 | Medium | The panel's main button starts 170 to 190 px below the window | Any laptop or desktop window, on load. Picture 02 | The next step is out of sight | Put View and Save at the top of the panel |
| 13 | Medium | Keyboard: the first result is the 54th Tab stop, and an opened item is about 50 stops from its row | Tab from the top; then Enter on a row | Slow to use without a mouse | A "Skip to results" link. Enter moves focus to the panel title, Escape returns to the row |
| 14 | Medium | Screen readers hear "33 opportunitiesresults" after every change. Saving says the same, not "Saved". Removing a skill drops focus | Tick a filter, save, or remove a skill, and read `#disc-status` | No confirmation, and the place is lost | Read out only the visible words. Say "Saved". Move focus to the next chip |
| 15 | Medium | At 1280 px there is no filter column. Filters covers the whole screen, menu included, with no close button | 1280x800, press Filters. Picture 40 | The three panel idea is missing on a common laptop size | Fit three columns from 1280, or open a side drawer that leaves the results in view |
| 16 | Medium | "Business / Research & Science" looks like a switch but goes to Leads, which has no switch back and is already in the menu | Press Business. Picture 100 | Redundant navigation, and a control that breaks its promise | Hide it until both sides have it |
| 17 | Medium | "Best match" with nothing to match. A new person first sees "Sr. Quality Control Analyst". With only Python and R ticked, "Associate Director or Director, Biostatistics" leads in green | New person; then Pick skills. Pictures 01, 121 | A weak first impression, and false encouragement | Sort by Newest until there is something to match. Ask for level first |
| 18 | Medium | Age is hidden. The top match was posted Sep 30, 2025. "climate research" leads with a 2012 notice. 33 grants "close" in 2076 | Default list; search "climate research"; `?type=grant&n=200` | Old postings look current | Show age on the row when it is old. Far dates become "No fixed closing date" |
| 19 | Medium | Ordinary words break a search. "paid internships that take undergraduates" gives 0, because "take" must appear. "not in California" filters to California | Type them | People type sentences, and the page invites it | Ignore common verbs. If a word empties the list, drop it and say so |
| 20 | Medium | An untrue sentence. "Show them" says postings that do not state pay come "after the ones that do". With matching on they are 2nd and 4th, unmarked | "paid internship for undergraduates", Show them. Picture 241 | The person asked for paid | Keep the promised order, or mark each "Pay not stated" |
| 21 | Medium | Pressing the word SQL, not only the ×, deletes the skill. No undo; 3 presses and a long scroll to get it back | Press the word on a chip in the strip | Easy to do by mistake, and it reorders everything | Only the × removes. Show "SQL removed. Undo" |
| 22 | Medium | Ticking a filter on Saved leaves Saved. Words typed but not searched vanish when a filter is ticked | `?saved=1`, tick Internship; type "protein", tick Internship | Work disappears without a word | Hide filters on Saved. Send the typed words with the filter |
| 23 | Medium | One dropped request replaces the page with the browser's error page | Go offline, tick a filter | The list and the place are lost | Keep the list and show "Could not load. Try again" |
| 24 | Medium | At 320 px the main button reads "ew official notice". At 400% zoom three fixed bars leave 28 px to read in (WCAG 1.4.10) | `?id=cc8eae826ddaba` at 320; any open item at 360x225. Pictures 163, 164 | Unusable at high zoom | Make Save an icon under 360 px. Unfix the bars in windows under 480 px high |
| 25 | Medium | The proof is hidden. Skill pills open the posting's words but do not look pressable. Quotes stop mid sentence with no "…". "43 other openings" lists 5, with no way to the rest | Requirements and Organization tabs. Pictures 194, 193 | Evidence is what sets this page apart | An arrow on the pills, "…" on cut quotes, a "See all 43" link |
| 26 | Medium | Skills page: the title sits 120 px left of its content, Save is 2,565 px down, and level comes after the skills | `/work/discover/you` at 1440, both frames. Picture 103 | Looks misaligned; the strongest signal is easy to miss | One left edge, level first, Save always in view |
| 27 | Low | Finish: the ring's empty part is invisible on desktop, so it looks like a spinner; phone search icon 4 px off centre; Filters touches the line under it; the switch sits 39 px from the edge and alone on a line at 320, where "results" also runs into Filters | Pictures 200, 31-search-390, 31-search-320 | Small things a design eye sees at once | Lighter ring track and `gap:0` on the search button (both tried). Take the form out of the paragraph |
| 28 | Low | Controls differ from Leads: selects are 38 px with 8 px corners against 48 and 14. Sort is a pill in the agency frame and a rectangle in the other. "On" is a switch, "off" is a button | Compare `/work/outreach/profile`; pictures 133 and 20-on-1280 | Feels like two products | Use the shared select. Keep the switch in both states |
| 29 | Low | The grey example text is 4.26:1; it needs 4.5 | Search box | WCAG 1.4.3 | Drop the .85 opacity |
| 30 | Low | Repeated ids when a related item is also in the list; two "Neuroscience" chips for one field; two links behind the phone sheet still take focus; the browser tab never names the open item | Search "neuroscience", tick Neuroscience. Picture 192 | Confusing with assistive technology | Prefix ids in the panel, merge the chips, make the trail inert, set the title |
| 31 | Low | In Windows high contrast the on/off switch disappears, and the selected tab and row are not shown | Forced colours. Picture 195 | The control is lost | Add borders under `forced-colors` |
| 32 | Low | Wording: "Your résumé shows 2 of the 3 skills" to a person who only ticked skills and has no résumé; "Forecast, not open yet. Announced for later, not open yet."; "1 of the 1 skills"; "An organization applies" twice; "Nice to have" does not say you lack them; "Found for you" over "You added this"; "Best match" and "Fits me now" are not explained | Pictures 121, 67, 14, 122 | Small doubts add up | Say "You have" when there is no résumé. Say each thing once. "Nice to have, not on your résumé". One sort by fit |
| 33 | Low | Agency phone: no Discover in the bottom bar. Agency desktop: two buttons called Search | Pictures 134, 130 | Easy to get lost | Mark More as current. Call the top one "Search Solwise" |
| 34 | Low | The honest limits (51 employers, no university jobs) are under the whole list. The 33 internships come from 5 employers | Foot of the page. Picture 201 | A student may think this is everything | One line under the title |
| 35 | Low | Filters scroll away; after about 1,650 px the left column is empty | Scroll at 1440 | Wasted width, and a long way back | Keep them in view with their own scroll |

## The three tasks
- **Paid internship that takes undergraduates:** typing "paid internship for undergraduates" works in 2 presses: 4 results, all with pay.
  By filters, 3 ticks, but pay is the last group, about 1,500 px down. Typed in the task's own words, it finds 0.
- **May I apply to this grant:** 1 press with matching on. Without a résumé, 2, and only if you think to open Requirements.
  Finding grants open to a person takes 2 presses and lists 11, of which 4 are wrong (finding 1).
- **Save two and come back:** 4 presses. Works well.

## What holds up
- Type sizes match Leads. Contrast is high (lowest real text 6.9:1). Every control has a clear focus ring, and nearly all have a true name.
- No sideways scrolling from 320 to 1920 px. The phone filter sheet and the opened item on a phone are the best parts.
- Back, forward and reload keep the search. Two quick presses never show the wrong item. A press answers in 50 to 100 ms here.
- Loading dims the list and keeps it readable. Reduced motion is respected. Without JavaScript everything but the tabs works.
- "23 more do not state pay. Show them", counted suggestions when nothing matches, and closed items kept and marked: honest and useful.
- Lighthouse gives accessibility 100 on desktop and phone. It caught none of the above, so do not rely on it.

## Scores
| Area | /10 | Why |
|---|---|---|
| Simplicity | 5 | Clean layout, but both first steps fail and the labels need decoding |
| Hierarchy | 6 | Rows scan well; the main button, eligibility and pay are out of sight |
| Consistency with Solwise | 7 | Same type, colour and buttons; selects, the switch and the skills page differ |
| States | 5 | Loading, empty and closed are thoughtful; stale, dead and offline states are not handled |
| Accessibility | 5 | Strong contrast and focus; a link called "0", wrong announcements, 54 stops, unusable at 400% |
| Responsive | 5 | Nothing overflows; tabs cut on laptops, no filter column at 1280, tablet row breaks |
| Wording | 5 | Plain and short; one false claim, one false promise, labels that contradict |
| Overall, against Linear, Stripe, Attio, Ramp and Vercel | 5 | The look is close. They would not ship cut tabs, an example that fails or a page that freezes. With 1 to 11 fixed I would expect about 7 |

## Not tested
Real screen readers (I read the accessibility tree), Safari and Firefox, real phones and tablets (emulated), a résumé sent as a file,
real server errors, and real users. The data has no closed postings, so I viewed those on a private copy with altered rows.
