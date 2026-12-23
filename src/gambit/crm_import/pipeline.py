"""A CRM deals export (HubSpot style) read back exactly as stated, then analysed with stated figures only.

A pipeline is hoped-for revenue, not sales: nothing here is ever added to sales or profit. An amount that is "tbc", blank or not a number
is UNKNOWN (never zero); a date that can be read two ways is UNKNOWN unless the owner says which; a probability of "1" is unknown. The
only weighted figure (amount x probability) is labelled an expectation and uses only deals where both are stated."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from gambit.crm_import.headers import find_header, read_rows
from gambit.crm_import.values import Amount, Day, Probability, clean_name, name_key, read_amount, read_day, read_probability

SYNONYMS = {
    "deal_id": ("deal id", "id", "record id", "hs object id"),
    "name": ("deal name", "name", "deal", "opportunity", "opportunity name"),
    "company": ("company", "company name", "account", "account name", "organisation", "organization"),
    "owner": ("deal owner", "owner", "sales rep", "rep", "account owner", "opportunity owner"),
    "stage": ("deal stage", "stage", "pipeline stage", "sales stage"),
    "amount": ("amount", "deal amount", "value", "deal value", "expected revenue"),
    "close": ("close date", "expected close date", "closedate", "expected close"),
    "created": ("create date", "created", "created date", "creation date"),
    "probability": ("probability", "deal probability", "win probability", "forecast probability"),
    "source": ("lead source", "source", "original source"),
}
REQUIRED = ("stage", "amount")
IDENTITY = ("name", "deal_id")
OPEN_WORDS = {"prospecting", "qualification", "qualified", "proposal", "proposal sent", "negotiation", "contract sent", "appointment scheduled",
              "presentation scheduled", "decision maker bought in", "discovery", "demo", "lead", "new"}
STAGE_ORDER = ["prospecting", "qualification", "qualified", "discovery", "proposal", "proposal sent", "negotiation", "on hold",
               "won", "closed won", "lost", "closed lost"]
MAX_DEALS = 5000
_TOTAL_ROW = re.compile(r"(?:grand |sub[ -]?)?totals?\s*:?", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class PipelineOptions:
    date_order: str | None = None   # "DMY" | "MDY": only used for dates that can be read both ways
    today: date | None = None


@dataclass(frozen=True, slots=True)
class Deal:
    row: int
    deal_id: str
    name: str
    company: str
    owner: str
    stage: str          # as written, tidied
    group: str          # "open" | "won" | "lost" | "hold" | "other"
    amount: Amount
    close: Day
    created: Day
    probability: Probability
    source: str


@dataclass(frozen=True, slots=True)
class PipelineResult:
    status: str                              # "ready" | "rejected"
    reject: str = ""
    deals: tuple[Deal, ...] = ()
    columns: dict[str, str] = field(default_factory=dict)         # field -> heading as written
    unread: tuple[str, ...] = ()             # headings not read on purpose (contact email, notes) or not recognised
    notes: tuple[str, ...] = ()              # every interpretation made, in words
    ambiguous_dates: int = 0                 # dates that read two ways and were left unknown
    owner_map: dict[str, str] = field(default_factory=dict)       # as written -> merged name (disclosed)
    header_row: int = 0


def stage_group(stage: str) -> str:
    key = re.sub(r"[^a-z ]", " ", stage.casefold())
    key = re.sub(r"\s+", " ", key).strip()
    if "won" in key.split() or key.endswith("won"):
        return "won"
    if "lost" in key.split() or key.startswith("lost"):
        return "lost"
    if "hold" in key.split():
        return "hold"
    return "open" if key in OPEN_WORDS else "other"


def _merge_owners(names: list[str]) -> tuple[dict[str, str], list[str]]:
    """Map each spelling to one person ONLY when it is unambiguous: same name in another case, or an initial / first name that matches
    exactly one full name in the file. Anything less certain stays as written."""
    counts = Counter(clean_name(n) for n in names if clean_name(n))
    full = {}
    for n in counts:
        parts = n.replace(".", " ").split()
        if len(parts) >= 2 and len(parts[0]) > 1:
            full.setdefault(name_key(n), []).append(n)
    display = {k: max(v, key=lambda s: (counts[s], s[:1].isupper())) for k, v in full.items()}
    display = {k: (v if v != v.lower() else v.title()) for k, v in display.items()}
    mapping: dict[str, str] = {}
    notes: list[str] = []
    for n in counts:
        key = name_key(n)
        if key in display:
            mapping[n] = display[key]
            continue
        parts = n.replace(".", " ").split()
        matches = []
        if len(parts) == 2 and len(parts[0]) == 1:
            matches = [d for d in display.values() if d.split()[0][0].casefold() == parts[0].casefold() and d.split()[-1].casefold() == parts[1].casefold()]
        elif len(parts) == 1:
            matches = [d for d in display.values() if d.split()[0].casefold() == parts[0].casefold()]
        if len(matches) == 1:
            mapping[n] = matches[0]
            notes.append(f"Owner \"{n}\" was read as {matches[0]} (the only matching name in the file).")
        else:
            mapping[n] = n
    return mapping, notes


def read_pipeline(data: bytes, options: PipelineOptions = PipelineOptions()) -> PipelineResult:
    grid = read_rows(data)
    if grid is None:
        return PipelineResult("rejected", "The file could not be read as a table.")
    found = find_header(grid, SYNONYMS, REQUIRED)
    if found is None or not any(f in found[1] for f in IDENTITY):
        return PipelineResult("rejected", "This does not look like a CRM deals export: it needs a deal stage and an amount column.")
    header_index, cols = found
    headings = grid.rows[header_index]
    body = [(n, row) for n, row in enumerate(grid.rows[header_index + 1:], header_index + 2) if any(c.strip() for c in row)]
    if len(body) > MAX_DEALS:
        return PipelineResult("rejected", f"The file has more than {MAX_DEALS:,} deals.")
    notes: list[str] = []
    shorthand: Counter[str] = Counter()

    def cell(row, name):
        index = cols.get(name)
        return row[index].strip() if index is not None and index < len(row) else ""

    # The export's own total row is not a deal: it says "Total", has no stage and no company (2026-12-22)
    totals = [n for n, r in body if not cell(r, "stage") and not cell(r, "company")
              and _TOTAL_ROW.fullmatch(next((c.strip() for c in r if c.strip()), ""))]
    if totals:
        body = [(n, r) for n, r in body if n not in totals]
        notes.append(f"Row {', '.join(map(str, totals))} is the file's own total row, so it was not counted as a deal.")
    owner_map, owner_notes = _merge_owners([cell(r, "owner") for _, r in body])
    notes += owner_notes
    deals: list[Deal] = []
    ambiguous = 0
    for number, row in body:
        amount = read_amount(cell(row, "amount"))
        if amount.note:
            shorthand[amount.note.split(" read as ")[0].lower().rstrip("km0123456789.,").strip() or "shorthand"] += 1
        close, created = read_day(cell(row, "close"), options.date_order), read_day(cell(row, "created"), options.date_order)
        ambiguous += (close.kind == "ambiguous") + (created.kind == "ambiguous")
        if options.date_order:
            close = Day("date", close.both[0 if options.date_order == "DMY" else 1]) if close.kind == "ambiguous" and close.both else close
            created = Day("date", created.both[0 if options.date_order == "DMY" else 1]) if created.kind == "ambiguous" and created.both else created
        stage = clean_name(cell(row, "stage"))
        deals.append(Deal(number, cell(row, "deal_id"), clean_name(cell(row, "name")), clean_name(cell(row, "company")),
                          owner_map.get(clean_name(cell(row, "owner")), clean_name(cell(row, "owner"))), stage, stage_group(stage),
                          amount, close, created, read_probability(cell(row, "probability")), clean_name(cell(row, "source"))))
    if options.date_order:
        ambiguous = 0
    if any(d.amount.note for d in deals):
        count = sum(1 for d in deals if d.amount.note)
        notes.append(f"{count} amount{'s' if count != 1 else ''} written like \"25k\" {'were' if count != 1 else 'was'} read as thousands (25k = 25,000).")
    if any(d.close.note or d.created.note for d in deals):
        notes.append("Dates written with a two-digit year (like 12-Jul-26) were read as 20xx.")
    mapped = {cols[f] for f in cols}
    read_headings = {f: headings[i].strip() for f, i in cols.items()}
    unread = tuple(h.strip() for i, h in enumerate(headings) if i not in mapped and h.strip())
    return PipelineResult("ready", "", tuple(deals), read_headings, unread, tuple(notes), ambiguous, owner_map, header_index + 1)


# ---------------------------------------------------------------- analysis (stated figures only)

def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def analyze_pipeline(result: PipelineResult, today: date) -> dict[str, Any]:
    deals = result.deals
    groups: dict[str, dict[str, Any]] = {}
    for group in ("open", "hold", "won", "lost", "other"):
        subset = [d for d in deals if d.group == group]
        known = [d.amount.value for d in subset if d.amount.kind == "number" and d.amount.value is not None]
        groups[group] = {"count": len(subset), "known_amount": _money(sum(known, Decimal(0))), "known_deals": len(known),
                         "unknown_amount": sum(1 for d in subset if d.amount.kind != "number"),
                         "zero_amount": sum(1 for d in subset if d.amount.kind == "number" and d.amount.value == 0)}
    weighted = [d for d in deals if d.group == "open" and d.amount.kind == "number" and d.probability.kind == "ratio"
                and d.amount.value is not None and d.probability.value is not None]
    open_total = groups["open"]["count"]
    weighted_value = sum((d.amount.value * d.probability.value for d in weighted), Decimal(0))
    won, lost = groups["won"]["count"], groups["lost"]["count"]
    stages: dict[tuple[str, str], list[Deal]] = defaultdict(list)
    for d in deals:
        stages[(d.stage.casefold(), d.stage)].append(d)

    def order(item):
        key = item[0][0]
        return (STAGE_ORDER.index(key) if key in STAGE_ORDER else 50, key)

    stage_rows = []
    for (_k, label), items in sorted(stages.items(), key=order):
        known = [d.amount.value for d in items if d.amount.kind == "number" and d.amount.value is not None]
        stage_rows.append({"stage": label or "(no stage)", "group": items[0].group, "count": len(items),
                           "known_amount": _money(sum(known, Decimal(0))), "unknown": sum(1 for d in items if d.amount.kind != "number")})
    owners: dict[str, list[Deal]] = defaultdict(list)
    for d in deals:
        owners[d.owner or "(no owner)"].append(d)
    owner_rows = []
    for name, items in sorted(owners.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        w = [d for d in items if d.group == "won"]
        l = [d for d in items if d.group == "lost"]
        known = lambda ds: sum((d.amount.value for d in ds if d.amount.kind == "number" and d.amount.value is not None), Decimal(0))
        owner_rows.append({"owner": name, "deals": len(items), "open": sum(1 for d in items if d.group == "open"), "won": len(w), "lost": len(l),
                           "open_known": _money(known([d for d in items if d.group == "open"])), "won_known": _money(known(w)),
                           "win_rate": f"{len(w) / (len(w) + len(l)):.2f}" if w or l else None})
    # ---- data quality, each with the rows behind it
    ids = defaultdict(list)
    for d in deals:
        if d.deal_id:
            ids[d.deal_id].append(d)
    quality = []

    def add(code: str, label: str, rows: list[int]) -> None:
        if rows:
            quality.append({"code": code, "label": label, "count": len(rows), "rows": rows[:50]})

    add("amount_unknown", "Deals with no usable amount (blank, tbc or not a number)", [d.row for d in deals if d.amount.kind != "number"])
    add("won_without_amount", "Won deals with no amount or an amount of 0", [d.row for d in deals if d.group == "won" and (d.amount.kind != "number" or d.amount.value == 0)])
    add("open_past_close", "Open deals whose close date has already passed", [d.row for d in deals if d.group == "open" and d.close.kind == "date" and d.close.value < today])
    add("closed_future", "Won or lost deals with a close date in the future", [d.row for d in deals if d.group in ("won", "lost") and d.close.kind == "date" and d.close.value > today])
    add("id_reused", "A deal id used by more than one deal", [d.row for items in ids.values() if len({(x.name, x.company) for x in items}) > 1 for d in items])
    add("copy_of", "Deals named \"copy of ...\" (possible duplicates, not merged)", [d.row for d in deals if d.name.casefold().startswith("copy of")])
    add("lost_with_probability", "Lost deals still showing a probability above 0", [d.row for d in deals if d.group == "lost" and d.probability.kind == "ratio" and d.probability.value > 0])
    add("won_low_probability", "Won deals showing a probability below 100%", [d.row for d in deals if d.group == "won" and d.probability.kind == "ratio" and d.probability.value < 1])
    add("created_after_close", "Deals created after their close date", [d.row for d in deals if d.created.kind == "date" and d.close.kind == "date" and d.created.value > d.close.value])
    add("date_unclear", "Dates that can be read two ways and were left unknown", [d.row for d in deals if d.close.kind == "ambiguous" or d.created.kind == "ambiguous"])
    add("stage_other", "Stages Solwise does not recognise (not counted as open)", [d.row for d in deals if d.group == "other"])
    findings = _findings(len(deals), groups, quality, won, lost, weighted_value, len(weighted), open_total)
    return {"deal_count": len(deals), "groups": groups, "stages": stage_rows, "owners": owner_rows, "quality": quality, "findings": findings,
            "open_weighted": {"value": _money(weighted_value) if weighted else None, "deals_included": len(weighted),
                              "deals_excluded": open_total - len(weighted)},
            "win_rate": {"won": won, "lost": lost, "rate": f"{won / (won + lost):.4f}" if won + lost else None},
            "notes": list(result.notes), "unread": list(result.unread), "columns": result.columns, "as_of": today.isoformat()}


def _count(quality: list[dict[str, Any]], code: str) -> int:
    return next((q["count"] for q in quality if q["code"] == code), 0)


def _findings(total: int, groups: dict[str, Any], quality: list[dict[str, Any]], won: int, lost: int, weighted: Decimal, weighted_n: int, open_n: int) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    unknown = _count(quality, "amount_unknown")
    if unknown:
        out.append({"finding": f"{unknown} of {total} deals have no usable amount.",
                    "evidence": f"The amount column is blank, \"tbc\" or not a number on {unknown} rows. They are counted as unknown, never as 0.",
                    "impact": "Pipeline and won totals are lower than the true figures, by an amount this file cannot tell you.",
                    "next_action": "Fill in the amounts in your CRM for the deals that matter most, then upload the export again.",
                    "uncertainty": "Some of these may genuinely be worth 0; the file does not say."})
    stale = _count(quality, "open_past_close")
    if stale:
        out.append({"finding": f"{stale} open deals have a close date that has already passed.",
                    "evidence": f"Of {open_n} open deals, {stale} show an expected close date before the date of this analysis.",
                    "impact": "The open pipeline is probably overstated: these deals are either late, lost or dead.",
                    "next_action": "Ask each owner to move the date or close the deal as lost.",
                    "uncertainty": "Only dates that could be read one way were checked."})
    wno = _count(quality, "won_without_amount")
    if wno:
        out.append({"finding": f"{wno} won deals have no amount or 0.", "evidence": f"{wno} rows are at a won stage with a blank, tbc or 0 amount.",
                    "impact": "Won revenue recorded in the CRM is understated or the stage is wrong.",
                    "next_action": "Check each one against the invoice or order, and correct the CRM.",
                    "uncertainty": "A won deal with 0 may be genuine (a free pilot)."})
    dup = _count(quality, "id_reused")
    if dup:
        out.append({"finding": "Some deal ids are shared by different deals.", "evidence": f"{dup} rows share a deal id with another row that has a different name or company.",
                    "impact": "Counts and values may double-count or mix up deals.", "next_action": "Check the export settings or the CRM for duplicate ids.",
                    "uncertainty": "Solwise does not merge them: it only reports them."})
    if won + lost:
        out.append({"finding": f"Of {won + lost} closed deals, {won} were won ({won / (won + lost):.0%}).",
                    "evidence": f"{won} deals are at a won stage and {lost} at a lost stage in this export.",
                    "impact": "This is how often closed deals ended well, by count, in this file.",
                    "next_action": "Compare it with the same figure from an earlier export to see whether it is moving.",
                    "uncertainty": "Deals still open are not counted, and a small number of closed deals can swing this a lot."})
    if weighted_n:
        out.append({"finding": f"Probability-weighted open pipeline: {weighted:,.2f} (an expectation, not sales).",
                    "evidence": f"Amount multiplied by probability for the {weighted_n} of {open_n} open deals that state both.",
                    "impact": "A rough idea of what the open deals are worth if the stated probabilities are right.",
                    "next_action": "Treat it as a planning number only; do not add it to sales.",
                    "uncertainty": "Probabilities set by people are often optimistic, and deals without an amount are left out."})
    return out
