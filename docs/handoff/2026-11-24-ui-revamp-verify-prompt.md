# Check the UI revamp session's progress (prompt, 2026-11-24)

Copy everything in the box into a new session. It only reads and reports; it changes nothing.

```text
You are auditing another agent's work in progress, read only. Do not edit, create, delete, commit, push or deploy
anything, and do not run python run.py or any script that writes to the data folder. Running pytest is allowed.

Project: Solwise (code name Gambit), a Flask app in C:\Users\ajorg\Solwise V4, branch feat/white-label. Another agent
(Kiro) is partway through a UI revamp: "make it simpler and much easier to maneuver; a 5 year old should be able to use it
without removing the value of the product." Its brief is docs/handoff/2026-11-24-ui-revamp-prompt.md. The owner thinks it
is looping and wants to know what is really done, whether it is going in circles, and how to get it moving again.

Owner answers already given: Direction A (tiles home with Set up and More); yes to every recommendation on questions 2
to 9; question 6 is a narrow client permission (Send or Skip only "approve each" drafts for their own business, with its
own tests, nothing else widened). The set-agency-stripe.sh loose end is closed.

READ (in this order):
1. git status, git log --oneline -10, and git diff --stat HEAD. HEAD should be 0bba5f5. Note any change under src/ or
   tests/ (the agent was told to build nothing before the spec and plan are approved).
2. .agents/tasks/solwise-ui-revamp/progress.md (the ledger with Ruling: lines), brainstorm.md, design-review.md and
   design-review.json, and the folders capture/, mockups/, screens/ (list them, note the file times).
3. docs/superpowers/specs/2026-11-24-ui-revamp-design.md. At audit start it was about 1,090 lines and 97 KB, had been
   through two design reviews (first pass: 4 HIGH, 13 MEDIUM, 12 NIT; second pass: 1 HIGH, 9 MEDIUM, 11 NIT,
   CHANGES_REQUESTED), and section 19 holds the review responses. Check whether it has changed since.
4. Look for a plan file (docs/superpowers/plans/*ui*) and any new tests or templates (ui.css, _ui.html, agency/home.html,
   agency/setup.html). Note whether each exists.

ANSWER THESE, with file and line evidence for each:
A. What is actually done: the brainstorm, the screenshots and mockups, the spec, the reviews, the plan, any code. One line each.
B. Is it looping? Look for: review passes that keep finding new issues instead of fewer; the spec growing each pass;
   rulings that replace earlier rulings ("replaces the first ..."); the same topic (click counting, main choices
   counting, Undo, sign in landing) decided more than once; time spent on the spec compared with how big phase 1 is.
   Give the trend in numbers (findings per pass, spec size per pass if you can tell from the ledger) and say plainly
   yes, no or at risk.
C. Is the second pass's HIGH finding real? (Task 1: a plain unanswered message with no Sol or agent draft never shows in
   "Needs you", so it is 4 presses from Today, not 2.) Check against the spec text and the code it cites.
D. Sort the open second pass findings into three groups:
   must fix before the plan (it changes what gets built, a test oracle, a permission, or a DONE rule);
   settle while building (the builder decides in the phase that touches it, as a Ruling: line);
   drop or defer (wording or polish).
   Keep the first group as small as you honestly can.
E. Is anything in the spec bigger than the owner asked for, or a risk to the live app: route or endpoint renames,
   permission changes beyond draft.decide, schema changes, deleted features, new dependencies, inline script or style,
   JavaScript that pages need in order to work, or copy with dashes? List each with the section number.
F. Is phase 1 (design system and home screen) small enough to ship alone in about a day of work? If not, say what to cut.
G. Run python -m pytest -q, but only if the tree has changes under src/ or tests/; otherwise say it was skipped and why.

THEN WRITE, in your reply only (no files):
1. A verdict in 5 lines or fewer: on track, looping, or stuck, and why.
2. A ready to paste message for Kiro that breaks any loop. It should list the must fix findings by number, tell it to
   settle the rest as Ruling: lines while building, cap the spec at one more revision with no third review (a self check
   against the must fix list is enough), and then show the owner the spec summary and the before and after click
   counts, and write the phase 1 plan for approval. It should also say: build nothing before the owner approves the
   plan; never commit, push or deploy without the owner's OK.
3. Up to 3 questions only the owner can answer. Include the two rulings marked "for the owner to confirm" in
   progress.md (click counting from both Home and Today with row shortcuts; the main choices counting rule), each with
   your recommendation.

Plain words, short sentences, no dashes. End with a short checklist.
```
