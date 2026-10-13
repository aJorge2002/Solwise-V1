# Requirements: Solwise declutter and rebrand

Approved by the owner on 2026-10-11. First step of the Solwise direction: one flow,
find your business -> upload your profit and loss -> review the results.

## R1 Brand
- R1.1 WHEN any page renders THEN it SHALL show the name Solwise and never Gambit.
- R1.2 The logo wordmark SHALL read "solwise." and the collapsed sidebar mark SHALL be "s".
- R1.3 Code, environment variables, the data folder, asset files, browser storage keys, schema ids, docstrings and notes SHALL keep the name gambit.

## R2 Declutter (unlink, never delete)
- R2.1 No kept page SHALL link to: `/start`, `/for/*`, `/analyst`, `/demo/*`, `/companies*`, `/deep-research*`, `/owner*`.
- R2.2 WHEN someone types a hidden page's address THEN it SHALL still work as it does today.
- R2.3 The signed-in sidebar SHALL offer only: Overview, Find your business, Your businesses, Financial analysis (accounts on), Data & attribution, Account (accounts on).
- R2.4 The Live / Sample data switch SHALL be removed. A sample-data page SHALL still say "Sample data." and offer "Use real data".

## R3 Home page (Y Combinator-style: one sentence, one action, real product)
- R3.1 Headline: "Upload your profit and loss. See what your numbers show, and what they can't."
- R3.2 Subline: "Every finding points to the row it came from. Nothing is guessed."
- R3.3 Exactly one primary button, "Find your business", to `/explore`.
- R3.4 "How it works" SHALL show three steps: find your business, upload your profit and loss, review the results.
- R3.5 A static example finding with synthetic figures SHALL show a number, its formula, its source rows and what is not proven, labelled as sample figures.
- R3.6 The home page SHALL have no photos, no Apple example, no role choices and no slogan.

## R4 Safety
- R4.1 No change to routes, the database, the engine, importer logic, authentication or AI behaviour.
- R4.2 A signed-out visitor with accounts on who clicks "Find your business" SHALL be sent to sign in and then returned to `/explore`.
