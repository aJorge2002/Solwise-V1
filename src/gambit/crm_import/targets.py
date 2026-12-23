"""A sales targets and commission sheet read back as stated, then re-calculated independently to check the sheet's own arithmetic.

Staff privacy (owner decision 2026-10-13): rep names stay in the owner's account only; the Notes and Start date columns are NOT read at
all (so text such as "on PIP" is never stored or sent anywhere). Commission is a payout, not sales or profit, and is never added to either.
Nothing is guessed: a missing quarter is unknown, a missing commission is "not stated", and an adjustment written as text is shown as
read and flagged."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from typing import Any

from gambit.crm_import.headers import find_header, norm, read_rows
from gambit.crm_import.values import Amount, clean_name, read_amount

SYNONYMS = {
    "rep": ("rep", "sales rep", "salesperson", "name", "employee", "account manager", "owner"),
    "territory": ("territory", "region", "patch", "area"),
    "target": ("annual target", "target", "annual quota", "quota", "fy target", "annual sales target"),
    "stated_attainment": ("% to ytd target", "% to target", "attainment", "% attainment", "% of target", "% to quota", "% of quota"),
    "rate": ("comm rate", "commission rate", "commission %", "comm %"),
    "earned": ("comm earned", "commission earned", "commission paid", "commission due", "commission"),
    "override": ("override", "adjustment", "manual adjustment", "adj", "manual adj"),
}
NOT_READ = ("notes", "comments", "note", "start date", "start", "joined", "hire date")   # on purpose: personal or free text
QUARTER = re.compile(r"^q([1-4])(?: act| actual| actuals| sales| achieved| actual sales)?$")
TOTAL_WORDS = ("team total", "total", "grand total", "all reps")
MAX_REPS = 200


@dataclass(frozen=True, slots=True)
class Rep:
    row: int
    label: str
    territory: str
    target: Amount
    actuals: dict[int, Amount]
    stated_attainment: Decimal | None
    rate: Decimal | None
    earned: Amount
    override: Amount
    override_text: str


@dataclass(frozen=True, slots=True)
class Tier:
    name: str
    lower: Decimal           # attainment ratio where the tier starts (1.00 = 100%)
    rate: Decimal | None
    pending: bool            # the rate is written as pending approval: not applied


@dataclass(frozen=True, slots=True)
class TargetsResult:
    status: str
    reject: str = ""
    reps: tuple[Rep, ...] = ()
    quarters: tuple[int, ...] = ()
    team_row: dict[str, Amount] = field(default_factory=dict)      # as stated: "target", "q1".. -> Amount
    team_label: str = ""
    tiers: tuple[Tier, ...] = ()
    unread: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    header_row: int = 0


def _ratio(text: str) -> Decimal | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        if raw.endswith("%"):
            return Decimal(raw[:-1].strip().replace(",", "")) / 100
        number = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None
    return number / 100 if number > 10 else number


def _rate(text: str) -> Decimal | None:
    value = _ratio(text)
    return None if value is None else (value / 100 if value > 1 else value)


def _override(text: str) -> tuple[Amount, str]:
    raw = clean_name(text)
    if not raw:
        return Amount("unknown"), ""
    plain = read_amount(raw)
    if plain.kind == "number":
        return plain, raw
    m = re.search(r"([-+−])?\s*[£$€�]?\s*(\d[\d,]*(?:\.\d+)?)", raw)
    if not m:
        return Amount("unknown"), raw
    sign = -1 if m.group(1) in ("-", "−") else 1
    value = Decimal(m.group(2).replace(",", "")) * sign
    return Amount("number", value, f"adjustment written as text and read as {value:,.2f}"), raw[:60]


def read_tiers(data: bytes) -> tuple[Tier, ...]:
    """The accelerator sheet: Tier, % attainment, Rate. A rate marked as pending approval is read but never applied."""
    grid = read_rows(data)
    if grid is None:
        return ()
    found = find_header(grid, {"tier": ("tier", "level", "band"), "range": ("% attainment", "attainment", "% of target", "range"), "rate": ("rate", "commission rate", "comm rate")},
                        ("range", "rate"))
    if found is None:
        return ()
    index, cols = found
    tiers = []
    for row in grid.rows[index + 1:]:
        text = row[cols["range"]].strip() if cols["range"] < len(row) else ""
        rate_text = row[cols["rate"]].strip() if cols["rate"] < len(row) else ""
        nums = re.findall(r"\d+(?:\.\d+)?", text)
        if not nums:
            continue
        lower = Decimal(nums[0]) / 100 if not text.strip().startswith(">") else Decimal(nums[0]) / 100
        first = re.search(r"\d+(?:\.\d+)?", rate_text)
        name = row[cols["tier"]].strip() if "tier" in cols and cols["tier"] < len(row) else f"Tier {len(tiers) + 1}"
        tiers.append(Tier(name, lower, Decimal(first.group(0)) / 100 if first else None, "pending" in rate_text.casefold() or "approval" in rate_text.casefold()))
    return tuple(tiers)


def read_targets(data: bytes, accelerators: bytes | None = None) -> TargetsResult:
    grid = read_rows(data)
    if grid is None:
        return TargetsResult("rejected", "The file could not be read as a table.")
    found = find_header(grid, SYNONYMS, ("rep", "target"))
    if found is None:
        return TargetsResult("rejected", "This does not look like a targets and commission sheet: it needs a rep and a target column.")
    header_index, cols = found
    headings = grid.rows[header_index]
    quarters = {int(QUARTER.match(norm(h)).group(1)): i for i, h in enumerate(headings) if QUARTER.match(norm(h))}
    if not quarters:
        return TargetsResult("rejected", "This sheet has no quarterly actuals columns (like Q1 Act, Q2 Act).")
    reps: list[Rep] = []
    team: dict[str, Amount] = {}
    team_label = ""

    def cell(row, name):
        index = cols.get(name)
        return row[index].strip() if index is not None and index < len(row) else ""

    for number, row in enumerate(grid.rows[header_index + 1:], header_index + 2):
        if not any(c.strip() for c in row):
            continue
        label = clean_name(cell(row, "rep"))
        if label.casefold() in TOTAL_WORDS or label.casefold().startswith("team total"):
            team_label = label
            team["target"] = read_amount(cell(row, "target"))
            for q, i in quarters.items():
                team[f"q{q}"] = read_amount(row[i] if i < len(row) else "")
            continue
        if not label:
            continue
        if len(reps) >= MAX_REPS:
            return TargetsResult("rejected", f"The sheet has more than {MAX_REPS} reps.")
        override, override_text = _override(cell(row, "override"))
        reps.append(Rep(number, label, clean_name(cell(row, "territory")), read_amount(cell(row, "target")),
                        {q: read_amount(row[i] if i < len(row) else "") for q, i in sorted(quarters.items())},
                        _ratio(cell(row, "stated_attainment")), _rate(cell(row, "rate")), read_amount(cell(row, "earned")), override, override_text))
    # A quarter column with no figure on any row has not happened yet: it is no part of the target to date (2026-12-22)
    ahead = [q for q in sorted(quarters) if all(r.actuals[q].kind == "unknown" for r in reps)
             and team.get(f"q{q}", Amount("unknown")).kind == "unknown"]
    ahead = ahead if reps and len(ahead) < len(quarters) and min(ahead, default=0) > max((q for q in quarters if q not in ahead), default=0) else []
    if ahead:
        reps = [replace(r, actuals={q: a for q, a in r.actuals.items() if q not in ahead}) for r in reps]
        quarters = {q: i for q, i in quarters.items() if q not in ahead}
        for q in ahead:
            team.pop(f"q{q}", None)
    if not reps:
        return TargetsResult("rejected", "No reps were found under the headings.")
    mapped = set(cols.values()) | set(quarters.values())
    unread = tuple(h.strip() for i, h in enumerate(headings) if i not in mapped and h.strip())
    not_read = tuple(h.strip() for h in headings if norm(h) in NOT_READ)
    notes = ["The Notes and Start date columns were not read at all (they can hold personal information); nothing from them appears in your report or goes to anyone."] if not_read else []
    if ahead:
        notes.append(f"No one has a figure for {' or '.join(f'Q{q}' for q in ahead)}, so the target to date does not include "
                     f"{'them' if len(ahead) > 1 else 'it'}.")
    if any(r.override.note for r in reps):
        notes.append("Adjustments written as text (like \"manual adj -£450\") were read as the amount in the text.")
    tiers = read_tiers(accelerators) if accelerators else ()
    return TargetsResult("ready", "", tuple(reps), tuple(sorted(quarters)), team, team_label, tiers, tuple(h for h in unread if h not in not_read), tuple(notes), header_index + 1)


# ---------------------------------------------------------------- analysis: re-calculate the sheet's own arithmetic

def _m(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Decimal("0.01")), "f")


def analyze_targets(result: TargetsResult) -> dict[str, Any]:
    q_count = len(result.quarters)
    reps_out: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []
    for rep in result.reps:
        known = [a.value for a in rep.actuals.values() if a.kind == "number" and a.value is not None]
        missing_q = [q for q, a in rep.actuals.items() if a.kind != "number"]
        actual = sum(known, Decimal(0)) if known else None
        target = rep.target.value if rep.target.kind == "number" else None
        ytd_target = target * q_count / 4 if target is not None else None
        attainment = actual / ytd_target if actual is not None and ytd_target else None
        earned = rep.earned.value if rep.earned.kind == "number" else None
        calc_comm = rep.rate * actual if rep.rate is not None and actual is not None else None
        row = {"row": rep.row, "rep": rep.label, "territory": rep.territory, "annual_target": _m(target), "ytd_target": _m(ytd_target),
               "actuals": {f"Q{q}": (_m(a.value) if a.kind == "number" else None) for q, a in rep.actuals.items()}, "actual_ytd": _m(actual),
               "attainment": f"{attainment:.4f}" if attainment is not None else None,
               "stated_attainment": f"{rep.stated_attainment:.4f}" if rep.stated_attainment is not None else None,
               "rate": f"{rep.rate:.4f}" if rep.rate is not None else None, "commission_calculated": _m(calc_comm), "commission_stated": _m(earned),
               "override": _m(rep.override.value) if rep.override.kind == "number" else None, "missing_quarters": missing_q, "flags": []}

        def flag(code: str, text: str) -> None:
            row["flags"].append({"code": code, "text": text})
            flags.append({"row": rep.row, "rep": rep.label, "code": code, "text": text})

        if missing_q:
            flag("missing_quarter", f"No figure for Q{', Q'.join(str(q) for q in missing_q)}; the year-to-date total uses only the quarters that are stated.")
        if attainment is not None and rep.stated_attainment is not None and abs(attainment - rep.stated_attainment) > Decimal("0.001"):
            flag("attainment_differs", f"The sheet says {rep.stated_attainment:.1%} of target but the actuals give {attainment:.1%}.")
        if earned is None and calc_comm is not None:
            flag("commission_not_stated", f"No commission is stated; rate x actuals would be {calc_comm:,.2f}. Whether it is owed is a decision for you, not something the file says.")
        elif earned is not None and calc_comm is not None:
            adj = rep.override.value if rep.override.kind == "number" and rep.override.value is not None else Decimal(0)
            if abs(earned - calc_comm) <= Decimal("0.01"):
                if adj:
                    flag("override_not_in_commission", f"Commission earned equals rate x actuals ({calc_comm:,.2f}), so the stated adjustment of {adj:,.2f} is not included in it.")
            elif abs(earned - (calc_comm + adj)) <= Decimal("0.01"):
                pass  # the stated adjustment is included: consistent
            else:
                flag("commission_differs", f"Commission earned is {earned:,.2f} but rate x actuals is {calc_comm:,.2f}" + (f" and the stated adjustment is {adj:,.2f}." if adj else "."))
        reps_out.append(row)
    team = _team(result, reps_out)
    tiers = [{"name": t.name, "from": f"{t.lower:.2f}", "rate": f"{t.rate:.4f}" if t.rate is not None else None, "pending": t.pending} for t in result.tiers]
    base = next((t for t in result.tiers if not t.pending and t.rate is not None), None)
    for row, rep in zip(reps_out, result.reps):
        if base is not None and rep.rate is not None and row["attainment"] is not None:
            applicable = [t for t in result.tiers if not t.pending and t.rate is not None and Decimal(row["attainment"]) >= t.lower]
            top = max(applicable, key=lambda t: t.lower) if applicable else base
            if top.rate != rep.rate:
                text = (f"The accelerator table says {top.name} ({top.rate:.1%}) at {Decimal(row['attainment']):.1%} attainment, but this rep's rate is {rep.rate:.1%}. "
                        "Whether the table applies is for you to confirm.")
                row["flags"].append({"code": "rate_vs_tier", "text": text})
                flags.append({"row": rep.row, "rep": rep.label, "code": "rate_vs_tier", "text": text})
    return {"reps": reps_out, "team": team, "tiers": tiers, "quarters": list(result.quarters), "flags": flags,
            "findings": _findings(reps_out, team, flags), "notes": list(result.notes), "unread": list(result.unread)}


def _team(result: TargetsResult, reps: list[dict[str, Any]]) -> dict[str, Any]:
    def total(key: str) -> Decimal | None:
        values = [Decimal(r[key]) for r in reps if r[key] is not None]
        return sum(values, Decimal(0)) if values else None

    out: dict[str, Any] = {"label": result.team_label, "stated": {}, "calculated": {}, "mismatches": []}
    pairs = [("target", total("annual_target"))] + [(f"q{q}", (sum((Decimal(r["actuals"][f"Q{q}"]) for r in reps if r["actuals"].get(f"Q{q}") is not None), Decimal(0)))) for q in result.quarters]
    for key, calc in pairs:
        stated = result.team_row.get(key)
        out["calculated"][key] = _m(calc)
        out["stated"][key] = _m(stated.value) if stated is not None and stated.kind == "number" else None
        if stated is not None and stated.kind == "number" and calc is not None and stated.value != calc:
            out["mismatches"].append({"field": key, "stated": _m(stated.value), "calculated": _m(calc), "difference": _m(calc - stated.value)})
    actual = sum((Decimal(r["actual_ytd"]) for r in reps if r["actual_ytd"] is not None), Decimal(0))
    target = total("ytd_target")
    out["actual_ytd"], out["ytd_target"] = _m(actual), _m(target)
    out["attainment"] = f"{actual / target:.4f}" if target else None
    return out


def _findings(reps: list[dict[str, Any]], team: dict[str, Any], flags: list[dict[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in team["mismatches"]:
        label = "annual target" if m["field"] == "target" else m["field"].upper() + " actuals"
        out.append({"finding": f"The team total for {label} on the sheet ({m['stated']}) does not match the reps listed ({m['calculated']}).",
                    "evidence": f"Adding the rep rows gives {m['calculated']}; the total row says {m['stated']}; the difference is {m['difference']}.",
                    "impact": "Anything built on the team total (team attainment, budgets) uses a different figure from the individual rows.",
                    "next_action": "Find which row the total leaves out or double-counts, and decide which figure is right.",
                    "uncertainty": "A rep who left may be left out of one total on purpose; the sheet does not say."})
    at = [r for r in reps if r["attainment"] is not None]
    if at:
        met = [r for r in at if Decimal(r["attainment"]) >= 1]
        out.append({"finding": f"{len(met)} of {len(at)} reps are at or above their year-to-date target.",
                    "evidence": "Actuals for the quarters stated, divided by the annual target for the same share of the year.",
                    "impact": "Shows who is ahead of plan and who is behind at this point in the year.",
                    "next_action": "Look first at the reps furthest below target and at what the remaining quarters need.",
                    "uncertainty": "Seasonality and deals closing late in a quarter are not visible in a quarterly sheet."})
    for code, title, action in (
            ("attainment_differs", "A rep's stated percentage to target differs from the actuals", "Check the formula behind the percentage column."),
            ("commission_differs", "A rep's commission differs from rate x actuals", "Check how the commission was worked out before paying it."),
            ("override_not_in_commission", "A stated adjustment is not included in the commission earned", "Decide whether the adjustment should be applied before payment."),
            ("commission_not_stated", "A rep has actuals but no commission is stated", "Decide whether commission is owed and record it."),
            ("rate_vs_tier", "A rep's rate differs from the accelerator table", "Confirm which rate applies to each rep."),
            ("missing_quarter", "A rep has a quarter with no figure", "Fill in the missing quarter or confirm that it is zero.")):
        hit = [f for f in flags if f["code"] == code]
        if hit:
            out.append({"finding": f"{title} ({len(hit)} rep{'s' if len(hit) != 1 else ''}).",
                        "evidence": " ".join(f["text"] for f in hit[:3]) + (" ..." if len(hit) > 3 else ""),
                        "impact": "Commission and attainment figures built on the sheet may be wrong or may need a decision.",
                        "next_action": action, "uncertainty": "Solwise re-calculates only what the sheet states; it cannot know your commission plan."})
    return out
