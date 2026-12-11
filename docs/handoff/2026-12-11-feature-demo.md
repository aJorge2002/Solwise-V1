# Solwise feature demo: tested in the browser, 11 Dec 2026

**The question:** why would someone use Solwise instead of handling this in a chat window?

**The short answer, from what was tested:** in Solwise the work is attached to a record and keeps going. A lead carries its sources into its email draft. An agent kept answering a real prospect by email without anyone at the keyboard. A deal moved to Won shows up in that client's results report and in the activity log. Each result can be reopened, checked and changed later.

Tested on live solwise.org, signed in as the owner, on 11 Dec 2026. Nothing was deployed or changed in settings, and no real prospect or customer was contacted. The only emails involved went to the owner's own test address, lyre.etx@gmail.com (approved earlier today).

Demo records used:
- **Valley Plumbing (Sample)**: the product's own sample client (Today → "Try it with sample data"). It never sends anything, and one press on Today removes it.
- **"DEMO water heater install"**: a $1,250 deal for the sample customer James Chen.
- **Invoice 1002**: a draft. It was never sent.
- **Client "Solwise", contact "Lyre Prospect"**: the owner's test inbox, the only email recipient used.

Screenshots are in [2026-12-11-demo-evidence/](2026-12-11-demo-evidence/).

---

## A. Readiness verdict

**Reliable enough to show live:**
1. **Leads with sources.** The lead cards are concrete and checkable. I opened two quotes from Izzy Plumbing's brief on their website, and both are there word for word.
2. **The agent's email conversation.** Show the finished thread. It is a real exchange: three replies from the test inbox, each answered from the business's facts within about 4 seconds of arriving. The last answer gives the sign-up link.
3. **Sales analysis.** I recomputed the figures from the original spreadsheet, and every one matches.
4. **Deal to results report to activity log**, on the sample client.

**Needs preparation:**
- **Live replies.** The test agent has used its 3 replies, so a new reply now goes to a person without an AI answer. For a live reply, start a fresh conversation before the demo, or show the existing thread.
- **The invoice step.** The invoice works, but you retype everything from the deal. Fill it in beforehand, or say plainly that it is entered by hand.

**Leave out:**
- **A live lead search.** It works, but takes 2 to 3 minutes and costs money. Show the finished search (runs/4) instead.
- **"Start outreach from an agent".** It is built and tested locally (branch `feat/agent-start-outreach`) but **not live**. On the live site you start an agent through "Run it for a list" with a tag, which is awkward to show.
- **Monthly client reports.** The page says "No reports yet". The first ones are drafted on the 1st.
- **Reply tests C2 to C4.** These are the missing answer, the request for a person, and the request to stop. They are not tested live yet: see the table.

---

## B. Workflow results

| # | Workflow | Result | Evidence | Friction or blocker | For the demo |
|---|---|---|---|---|---|
| A | Prospect to opportunity | **Partly passed** | Run 4: 10 leads, cost $0.55. Izzy Plumbing has a Fit 7/10, a rating, distance, two quotes with links and two "seen here" observations. Both quotes appear word for word on izzyplumbing.com (/contact, /services). The email draft, call opener, text and follow ups use the same facts and link to a private evidence page. Status choices: New / Emailed / Replied / Call booked / Won / Not a fit. "Won, make them a client" says it will carry the website, phone and address over. | Not done on real leads: Won, a status change, or sending (I would not mark a real business as won). The contact page shows a different phone number from the brief, (805) 366-3569. The site's raw HTML has the brief's number, (805) 264-3058, and a script swaps it (probably call tracking). | **Strong.** Show it read only. |
| B | Agent to first outreach | **Passed (live, older flow)** | "Solwise sales" agent: the first email went to the test inbox at 10:37. The inbox thread shows it as "email, sent", from the client's verified domain. The agent page shows "4 sent, 0 skipped" and $0.10 AI cost. | The first email opens with "thanks for your interest" to someone who never asked. There is no screen to review the email before it goes; the new flow fixes this but is not deployed. The inbox says "Not assigned to anyone" and does not name the agent. The agent's description is left over from its template ("past customers"). | **Strong** as a finished thread. |
| C1 | Reply that the facts can answer | **Passed** | Three replies (10:40, 10:41, 10:42). Each agent answer was sent 3 to 4 seconds after the reply was stored, and each answer comes from "What Sol knows". The activity log shows the agent's labels: "Has a question" twice, then "Interested". The last answer gives https://solwise.org/signup. The replies arriving in the test inbox prove the emails were delivered. | Today still lists the conversation under "Needs you" after the agent has answered. | **Strongest segment.** |
| C2 | Reply whose answer is missing | **Partly passed** | Asked "So it reads my site?", the agent did not make something up: "I can't say it reads your own website, so I'll have Adrian confirm". | The answer promises that Adrian will confirm, but the agent did not hand over, so nobody was alerted. | Mention it honestly, or leave it out. |
| C3 | Asks for a person | **Not tested live** | Covered by automated tests only. | Needs the owner to send a reply from Gmail. The test agent's replies are used up, so it would hand over without the AI. | Leave it out, or prepare a fresh thread. |
| C4 | Asks to stop | **Not tested live** | Covered by automated tests only. | As C3. | Leave it out. |
| D | Pipeline to client and invoice | **Partly passed** | Sample client: I added the deal ($1,250, New lead), moved it to Quote sent, then Won, and it stayed after each reload. The draft invoice 1002 shows "Water heater install (demo): 1 at $1,250, total $1,250.00, due 2026-12-25" and "Draft, not sent yet". The activity log lists all four actions with who did them. The client's Results report shows "1 Deals won ($1,250)". | The invoice is not linked to the deal: the customer, email, item and amount were all retyped. James Chen's page shows "Deals 1" but not the invoice. | **Good** for "it adds up", with the invoice filled in beforehand. |
| E | Data to decision | **Passed** | Harbor Pine sales file: 601 rows. I recomputed every figure from `Downloads/02_HarborPine_Sales_Export.xlsx`, and all match: net $45,832.60, refunds $1,330.15, discounts $1,627.25, tax $3,507.51, shipping $931.30, all six monthly totals, top 3 products, 98 repeat customers. Each figure has a "How calculated" note. The report is saved under Reports. | The headline compares May with April (+14.1%), although June is the latest and larger month (+19.9%). | **Strong.** |
| F | Other | Not deeply tested | Agents hub (3 agents, on/off, counts), the sample client's home page, Activity log, Explore, Assistant. Sol's signed-out answers were checked earlier today. | Monthly client reports have no data yet. | Agents hub as a short aside. |

---

## C. 8 to 10 minute live demo: one story

**The story:** an agency owner who sells after-hours call answering to local trades. Solwise finds the trades, writes the outreach from evidence, lets an agent hold the conversation, and keeps the books for the clients they win.

**1. Today (30 s).** Open `/agency`.
- *Say:* "This is where my day starts: what needs me, across every business I run."
- *Notice:* "Needs you", the clients, and this month's numbers.

**2. A lead with its proof (2 min).** Go to Leads → the "AI receptionist… 93405" search → Izzy Plumbing.
- *Say:* "Solwise found ten trades within 25 miles. Every reason has its source. Here's the quote, and here's their own page saying it."
- *Click:* the first **source** link, in a new tab. *Notice:* the sentence is on their contact page.
- *Then:* scroll to the Email draft. *Say:* "The draft uses those facts, and nothing goes out until I accept it."
- *Notice:* the status choices (New → Won) and "Won, make them a client".
- *Fallback:* `1-lead-with-sources.jpg`.

**3. An agent that kept the conversation going (2.5 min).** Go to Agents → "Solwise sales" → its page, then Inbox → Lyre Prospect.
- *Say:* "I gave this agent our facts and rules once. It wrote to a prospect, and each time they replied it answered within seconds, from our facts. When they said 'send me the link', it sent the sign-up page."
- *Point out:* the timestamps (reply at 10:42, answer at 10:42). And the honest moment: asked something not in its facts, it did not invent an answer.
- *Show control:* Turn off / Change its words or rules on the agent page, and "4 sent, 0 skipped, $0.10" as the record of what it did.
- *Fallback:* `2-agent-page.jpg`, `3-agent-conversation.jpg`.

**4. From deal to money to results (2 min).** Go to the client switcher → Valley Plumbing (Sample).
- *Click:* More for this client → Deals. Show the DEMO deal in Won.
- *Click:* Money → Invoice 1002 (a draft; do not press Send).
- *Click:* Results. *Notice:* "1 Deals won ($1,250)", the same deal.
- *Say:* "Moving the deal updated the client's results report, and every step is in the activity log with who did it."
- *Fallback:* `4-deal-won.jpg`, `5-draft-invoice.jpg`, `6-results-report.jpg`.

**5. Numbers you can check (1.5 min).** Go to Reports → Sales export.
- *Say:* "Upload a sales export and get totals with a 'How calculated' on each. I checked these against the spreadsheet, and every figure matches."
- *Click:* one "How calculated".
- *Fallback:* `7-sales-analysis.jpg`.

**6. Close (30 s).** Go back to Today.

---

## D. Opening and closing

**Opening (about 30 s):** "A chat window can help me write one email. What I need is for the lead, the email, the reply, the deal and the invoice to stay in one place, and for some of that work to carry on when I'm not there. I'll show you four things running on our live product today, and I'll show the evidence for each one."

**Closing (about 30 s):** "Everything you saw is a record you can open later. The lead keeps its sources. The conversation keeps every message the agent sent and why. The deal updated the client's results. The numbers trace back to the file. You can turn the agent off, change its rules or take over at any point. That's the difference: not a better answer in a chat, but work that is done, saved and checkable."

(Fair wording: some chat products have tools and memory. The claim is about this connected record, not that chat can't do anything.)

---

## E. Issues, most important first

**Could hurt the demo**
1. **The test agent has no AI replies left.** A live reply now goes straight to a person. *Smallest fix:* show the existing thread. Or, before the demo, start a fresh conversation (the new "Start outreach" flow once it is deployed, or take over and re-run the current one).
2. **"I'll have Adrian confirm" without a hand-over (C2).** The agent promises a person, but nobody is alerted. *Smallest fix:* add an agent rule, "if you say someone will confirm, hand over", or check for that phrase.
3. **The first email says "thanks for your interest" to a cold contact.** *Fixed* in the outreach branch (first-message writing rule 11), not deployed. *For today:* add "This is a first contact; never thank them for interest" to the agent's instructions.

**Minor friction**
4. Today shows "Needs you" for a conversation the agent has already answered.
5. The inbox shows "Not assigned to anyone" and doesn't name the agent that owns the thread.
6. The invoice isn't linked to the deal: everything is retyped.
7. The agent page describes the sales agent as "past customers to bring them back", left over from its template.
8. Agent history shows the raw word "listening".
9. The sales headline compares May with April, not the latest month, June.
10. The activity log only says "Email queued", with no "sent". The inbox does show "sent".

**Found and fixed while building "Start outreach" (local branch, not deployed)**
- On the server's Python version, an empty Cc header made the address parser drop every recipient. Replies were therefore matched by the sender's address, not the conversation's Reply-To token. The fix and its tests are on `feat/agent-start-outreach`.

---

## F. Preparation checklist

- [ ] Signed in as the owner on solwise.org, one browser tab per segment.
- [ ] **Valley Plumbing (Sample)** present, with the DEMO deal in Won and **Invoice 1002 as a draft**. Do not press "Send to james.chen@example.com".
- [ ] Leads → `/work/outreach/runs/4` (Izzy Plumbing first), plus izzyplumbing.com/contact ready in a second tab.
- [ ] Agent page `/agency/agents-hub/3/8` and inbox `/agency/c/3/inbox/3` (Lyre Prospect thread).
- [ ] Reports → Sales export `/sales/zpEc8bFrK7vEv5a9XC9uqQ`.
- [ ] Only approved inbox: **lyre.etx@gmail.com**. No other recipients.
- [ ] Decide: keep the "Solwise sales" agent on or turn it off before the audience (it is listening until 14 Dec).
- [ ] Fallback screenshots open: `docs/handoff/2026-12-11-demo-evidence/`.
- [ ] Afterwards: remove the sample data from Today. That also removes the demo deal and invoice.
