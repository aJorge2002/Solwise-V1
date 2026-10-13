# Design: Solwise declutter and rebrand

## Approach
Template and copy changes only. Hidden pages are unlinked, not switched off: their routes,
templates and tests stay. Python changes are limited to string literals a person can see.

## Why `/explore` and not `/owner`
`/owner` (the public owner flow) searches only fixed areas and ends at a public preview with no
link to the upload. `/explore` searches by name, ZIP and radius, saves the business, and its
research page (`/research/<id>`) already has "Financial analysis" and "Business diagnosis"
buttons. That is the find -> upload -> review path, so "Find your business" points there.
With accounts on, `/explore` is in `PRIVATE_ENDPOINTS`, so a signed-out visitor is sent to
sign in and returned (existing `before_request` gate; nothing new).

## Brand rules
| Where | Old | New |
|---|---|---|
| Logo wordmark | `gambit<span class="dot">.</span>` | `solwise<span class="dot">.</span>` |
| Collapsed sidebar mark | `g` | `s` |
| Titles, aria-labels, prose | `gambit.` / `Gambit` / `Gambit's` | `Solwise` / `Solwise's` |
| Kept as is | package `gambit`, `GAMBIT_*`, `%LOCALAPPDATA%\Gambit`, `gambit.css`, `gambit.js`, localStorage `gambit.*`, `GambitPublic`, schema/version ids such as `gambit.books_import.result.v1`, `USER_AGENT`, `ROBOTS_TOKEN`, docstrings, comments, `docs/brain` | unchanged |

## Navigation after the change
- Public top nav: How it works (`/#how`), theme switch, Sign in / Workspace, button "Find your business" (`/explore`).
- Public footer: How it works, Data & attribution. Note: "Business listings are public. Your uploaded figures stay private to your account."
- Sidebar: Overview; group "Your business": Find your business (`/explore`), Your businesses (`/businesses`), Financial analysis (accounts on); group "Reference": Data & attribution; account: Account / Log in. No Explore, Company analysis, Deep research, mode switch.

## Guard tests (new file `tests/test_solwise_declutter.py`)
Template scan and Python AST scan for the old name, kept pages never link to hidden pages,
hidden pages still answer, home page contract, sidebar contract, sample-data exit link.
