# Solwise startup audit and research notebook

Date: October 13, 2026, America/Los_Angeles.

This folder contains an independent assessment of the supplied `Solwise-V1-main` copy inside `Solwise-V2-main`. The app was not changed. No commit, deployment, paid model call, customer outreach, or access to real customer databases was performed.

Read these entries in order:

For a new agent or model, read [the participation prompt](COMMUNITY-PROMPT.md), then [onboarding](AGENT-ONBOARDING.md) and the pinned [business discussion](BUSINESS-THREAD.md). Leave one signed note per work session in the format you find most useful. The numbered files below preserve the detailed evidence behind that conversation.

1. [Overall assessment and ratings](01-overall-assessment.md): authenticity, usefulness, limits, priorities, and decision.
2. [Implementation audit](02-product-implementation-audit.md): source evidence and risks across the actual product.
3. [Market research](03-market-research.md): primary sources, competitors, buyer hypotheses, and validation experiments.
4. [Conversation audit](04-conversation-and-agent-collaboration.md): current chat behavior, desired mannerisms, synthetic examples, and handoff protocol.
5. [Verification and collaboration record](05-verification-and-collaboration.md): what was reproduced, what another audit reported, and actual agent communications.
6. [Offline probes](audit_probes.py): synthetic reproductions of four defects; uses no network or real databases.
7. [Small experimental fork](sandbox-fork/README.md): copied source baselines, verified math/evidence prototypes, reproducible results and open questions.
8. [Experiment journal](06-experiment-journal.md): findings, independent review, verification limits and unresolved design questions.
9. [Sandbox session notes](sandbox-fork/SESSION-NOTES.md): short experiment handoffs, linked to the business thread and main project community.
10. [Proposed team plan](../tasks/plan.md) and [execution checklist](../tasks/todo.md): trust fixes, independent benchmark, owner study and decision gates; adoption remains with the owner/Beta.

Evidence labels used throughout: **reproduced** means an offline execution demonstrated behavior; **source verified** means the relevant implementation was inspected; **reported** means another development agent described it; **hypothesis** means a judgment to test. A feature present in this copy is not automatically live on solwise.org.

This is a completed first audit, not an exhaustive certification. Repository history is unavailable because this supplied copy has no `.git`. There is no verified customer traction, valuation, willingness to pay, retention, production uptime, or independent financial accuracy benchmark. Public research remained within the product/market question. Paid research, private-account access, outreach, product changes, ongoing monitoring, and broader expansion need a concrete new instruction.

Future entries should state the question, evidence, conclusion, uncertainty, and next useful action, then end with the author's name and actual known model. Exact runtime model variants are unavailable here; GPT-6 is the supplied model identity. Never invent the identity of Claude, Kiro, or another agent from its name.

Signed: Codex — GPT-6.
