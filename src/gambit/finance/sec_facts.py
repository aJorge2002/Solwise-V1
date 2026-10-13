"""Pure normalisation of SEC company-facts JSON into traceable revenue evidence.

The input is a document in the SEC XBRL company-facts layout (``cik``, ``facts`` -> ``us-gaap`` ->
concept -> ``units`` -> entries with ``val``, ``start``, ``end``, ``fy``, ``fp``, ``form``, ``accn``,
``filed``, ``frame``). The name stays source-specific because that schema is the SEC's: another data
provider would need its own adapter into ``RevenueFact``. Gambit no longer retrieves anything from
the SEC (the EDGAR integration was discontinued); today the documents come from the demo companies
and the synthetic test fixtures.

This module has NO I/O: it takes a parsed company-facts document (a dict) and returns structured
:class:`RevenueFact` records plus a report of what was skipped and which facts conflict. It deliberately does the minimum needed to produce *safe source evidence*:

* It preserves full provenance (tag, period, value, unit, form, accession, filed, frame, fy, fp).
* It keeps raw amounts exactly — no currency conversion, no scaling, no imputation.
* It distinguishes a missing value from zero (a null value is skipped with a reason; 0 is kept).
* It dedupes facts whose identity is demonstrably the same.
* It records *conflicts* (the same period/tag reported with different values across filings — i.e.
  a likely restatement) WITHOUT silently choosing an authoritative value.
* It never assumes two different revenue tags are interchangeable: each fact carries its own tag,
  and tag precedence is only a *preference order* exposed for a later phase, not a merge.

It does NOT calculate annual or quarterly growth, does NOT resolve restatements to a single value,
and does NOT pick a comparable period — those belong to the later financial-validation phase.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Revenue XBRL concepts, in Gambit's preference order (most specific/modern first). This order is
# surfaced for a later phase to choose ONE series; this module never merges across tags.
REVENUE_TAGS: tuple[str, ...] = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
)

_VALID_FISCAL_PERIODS = frozenset({"FY", "Q1", "Q2", "Q3", "Q4"})


@dataclass(frozen=True)
class RevenueFact:
    """One revenue data point from a filing, with enough provenance to trace it back.

    ``value`` is the raw reported amount (kept exactly as filed). ``unit`` is the XBRL unit key
    (e.g. "USD"). Dates are the ISO strings SEC supplies (``start`` may be None for instantaneous
    facts, though revenue is a duration). ``accession`` and ``form`` identify the source filing.
    """

    cik: str
    tag: str
    unit: str
    value: float
    start: str | None
    end: str
    fiscal_year: int | None
    fiscal_period: str | None
    form: str | None
    accession: str | None
    filed: str | None
    frame: str | None

    def identity(self) -> tuple[Any, ...]:
        """What makes two facts "the same" for de-duplication: same source fact, same number."""
        return (self.cik, self.tag, self.unit, self.start, self.end,
                self.fiscal_period, self.accession, self.value)

    def period_key(self) -> tuple[Any, ...]:
        """What makes two facts describe the "same period" (for conflict detection)."""
        return (self.cik, self.tag, self.unit, self.start, self.end, self.fiscal_period)


@dataclass
class FactsOutcome:
    """The result of normalising one company-facts document."""

    cik: str
    facts: list[RevenueFact] = field(default_factory=list)
    tags_present: list[str] = field(default_factory=list)  # revenue tags actually found, in preference order
    skipped: list[dict[str, Any]] = field(default_factory=list)  # {reason, tag, detail}
    conflicts: list[dict[str, Any]] = field(default_factory=list)  # same period, differing values

    @property
    def has_revenue(self) -> bool:
        return bool(self.facts)

    def facts_for_tag(self, tag: str) -> list[RevenueFact]:
        return [fact for fact in self.facts if fact.tag == tag]

    def preferred_tag(self) -> str | None:
        """The highest-precedence revenue tag that actually produced facts, or None.

        This only *names* the preferred series; it does not merge tags or pick values.
        """
        for tag in REVENUE_TAGS:
            if any(fact.tag == tag for fact in self.facts):
                return tag
        return None


def _coerce_cik(document: dict[str, Any]) -> str:
    cik = document.get("cik")
    if isinstance(cik, int) and not isinstance(cik, bool):
        return str(cik).zfill(10)
    if isinstance(cik, str) and cik.strip().isdigit():
        return cik.strip().zfill(10)
    return ""  # unknown; facts still parse, cik stored as-is from the caller when needed


def _valid_value(value: Any) -> bool:
    # Keep 0 (a real reported zero); reject None, bools, and non-numbers. Distinguishing missing
    # from zero is a hard requirement.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def extract_revenue_facts(document: Any, *, cik: str | None = None) -> FactsOutcome:
    """Normalise a parsed company-facts document into revenue evidence.

    ``cik`` overrides the document's own cik when provided (useful for fixtures). The function is
    total: a malformed document yields an empty outcome with a recorded skip reason rather than
    raising, so callers can surface "insufficient evidence" cleanly.
    """
    resolved_cik = (cik or "").strip() or _coerce_cik(document if isinstance(document, dict) else {})
    outcome = FactsOutcome(cik=resolved_cik)

    if not isinstance(document, dict):
        outcome.skipped.append({"reason": "not_an_object", "tag": None, "detail": "document is not a JSON object"})
        return outcome
    facts_block = document.get("facts")
    us_gaap = facts_block.get("us-gaap") if isinstance(facts_block, dict) else None
    if not isinstance(us_gaap, dict):
        outcome.skipped.append({"reason": "no_us_gaap", "tag": None, "detail": "no us-gaap facts present"})
        return outcome

    seen_identities: set[tuple[Any, ...]] = set()
    by_period: dict[tuple[Any, ...], RevenueFact] = {}

    for tag in REVENUE_TAGS:
        concept = us_gaap.get(tag)
        if not isinstance(concept, dict):
            continue
        units = concept.get("units")
        if not isinstance(units, dict):
            outcome.skipped.append({"reason": "no_units", "tag": tag, "detail": "concept has no units"})
            continue
        found_any_for_tag = False
        for unit_key, entries in units.items():
            if not isinstance(entries, list):
                continue
            is_usd = unit_key == "USD"
            for entry in entries:
                if not isinstance(entry, dict):
                    outcome.skipped.append({"reason": "malformed_entry", "tag": tag, "detail": "unit entry not an object"})
                    continue
                value = entry.get("val")
                end = entry.get("end")
                if not _valid_value(value):
                    outcome.skipped.append({"reason": "missing_or_invalid_value", "tag": tag,
                                            "detail": f"val={value!r} end={end!r}"})
                    continue
                if not isinstance(end, str) or not end:
                    outcome.skipped.append({"reason": "missing_end_date", "tag": tag, "detail": f"val={value!r}"})
                    continue
                if not is_usd:
                    # Preserve non-USD facts' existence but flag them; never convert.
                    outcome.skipped.append({"reason": "non_usd_unit", "tag": tag, "detail": f"unit={unit_key}"})
                    continue
                fp = entry.get("fp")
                fact = RevenueFact(
                    cik=resolved_cik,
                    tag=tag,
                    unit=unit_key,
                    value=float(value),
                    start=entry.get("start") if isinstance(entry.get("start"), str) else None,
                    end=end,
                    fiscal_year=entry.get("fy") if isinstance(entry.get("fy"), int) and not isinstance(entry.get("fy"), bool) else None,
                    fiscal_period=fp if isinstance(fp, str) and fp in _VALID_FISCAL_PERIODS else None,
                    form=entry.get("form") if isinstance(entry.get("form"), str) else None,
                    accession=entry.get("accn") if isinstance(entry.get("accn"), str) else None,
                    filed=entry.get("filed") if isinstance(entry.get("filed"), str) else None,
                    frame=entry.get("frame") if isinstance(entry.get("frame"), str) else None,
                )
                identity = fact.identity()
                if identity in seen_identities:
                    outcome.skipped.append({"reason": "duplicate_fact", "tag": tag, "detail": str(identity)})
                    continue
                seen_identities.add(identity)

                # Conflict detection: same period + tag + unit, different value across filings.
                pkey = fact.period_key()
                prior = by_period.get(pkey)
                if prior is not None and prior.value != fact.value:
                    outcome.conflicts.append({
                        "period_key": list(pkey),
                        "values": sorted({prior.value, fact.value}),
                        "accessions": sorted({a for a in (prior.accession, fact.accession) if a}),
                        "detail": "same period reported with different values (possible restatement)",
                    })
                    # Keep BOTH facts as evidence; do not choose an authority here.
                else:
                    by_period[pkey] = fact

                outcome.facts.append(fact)
                found_any_for_tag = True
        if found_any_for_tag:
            outcome.tags_present.append(tag)

    if not outcome.facts and not outcome.skipped:
        outcome.skipped.append({"reason": "no_revenue_tags", "tag": None,
                                "detail": "none of the supported revenue concepts were present"})
    return outcome
