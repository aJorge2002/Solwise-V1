# UI revamp phase 3e: AI agents and Set up pages (short plan, written with the build)

Spec 8.11, 10, 13, 14, 15 (paths 4a, 4b), 16 (row 3e), R12, R19. Branch `ui-revamp/phase3` after 3d (`5d7a7e8`).

- 3e.1 AI agents: `agents.start_agent` (R12: a press within 60 seconds returns the agent it made), `agents.turn_off`
  (R19: off, active runs stopped, waiting messages cancelled; returns stopped and held), route ops `start`, `on`,
  `off` with the notice action "Turn back on"; the page: drafts waiting, your agents (On or Off, Turn off or Turn on),
  "Pick a job for an agent" with Start. The `?card=` form (`op=make`) stays.
- 3e.2 Set up pages restyled with every word, field and op kept: chat, Sol answers, brand, booking (and its type
  fields), forms, messaging.
- 3e.3 Click paths 4a (Set up > AI agents step > Start) and 4b (> Turn off), 3 presses each; scans; screens.
- 3e.4 Full suite alone (shard runner), one review, one fix pass, full suite, status line, owner OK.
