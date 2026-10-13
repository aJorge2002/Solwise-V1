"""The second layer of checking (design: .kiro/specs/solwise-two-layer-check/design.md). Layer 1 is the Python importers and
engines; layer 2 is an AI pass over what Python produced, shown the matching masked source rows. The AI may only raise
concerns; Python's figures are never edited by it. Everything here is pure except ``ai_review``, which makes the one metered call."""
