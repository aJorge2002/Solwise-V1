"""CRM pipeline exports (HubSpot-style deals) and sales targets and commission sheets (design: .kiro/specs/solwise-crm-documents/design.md).

Pure and offline: bytes in, a read-back of exactly what the file says out, plus analysis that uses only stated figures. Money and
probabilities that are not stated ("tbc", blank) are unknown, never zero; a date that can be read two ways is unknown, never guessed.
These are NOT sales or profit: a pipeline is hoped-for revenue and commission is a payout, so neither is ever added to sales figures."""
