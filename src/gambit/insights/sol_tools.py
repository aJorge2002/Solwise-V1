"""Sol's toolbox (spec 2026-10-13, section 3.3): four fixed, read-only tools the model may ask for, one at a time.

* ``get_figures``: the owner's calculated figures for a need in plain words (code picks them; the model never sees a file).
* ``calculate``: exact arithmetic on numbers Sol has already been shown (Decimal, never the model's own arithmetic).
* ``search_businesses``: the existing OpenStreetMap search, at most once per question.
* ``find_help``: the fixed Help guide.

Every result is JSON text that is also added to the question's ``Evidence``, so whatever a tool returned is something Sol may
say, and nothing else is. Tools never raise; a problem is an ``{"error": ...}`` result the model can read.
(The insights package allows no ``/`` operator and no float: division goes through the Decimal context.)"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gambit.insights import chat
from gambit.insights.help_content import find
from gambit.insights.interpret import _years, clean_label
from gambit.insights.patterns import Pattern
from gambit.insights.sol_check import Evidence

log = logging.getLogger(__name__)

MAX_ROWS = 12
MAX_ROWS_WITH_ANALYSIS = 2
MAX_ANALYSIS_ROWS = 17  # the bridge, ranking and margins (13 rows), then the four largest-moving individual lines
MAX_FINDINGS = 3
MAX_EXAMPLES = 5
from gambit.insights.calculations import OPERATIONS



def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "additionalProperties": False, "required": required, "properties": properties}}}


TOOLS: list[dict[str, Any]] = [
    _tool("get_figures", "Fetch more of the owner's calculated figures. Describe what you need in plain words, for example "
          "'revenue for August and September' or 'gross margin trend'. Name two months to get Solwise's exact comparison: "
          "the net profit bridge, the largest individual cost increases and the margin changes.",
          {"need": {"type": "string", "maxLength": 200}}, ["need"]),
    _tool("calculate", "Exact arithmetic on source figures you were already shown. Pass figure ids, for example f1 and f2. "
          "Solwise computes the result, writes its sentence and supplies the source working. Quote that sentence exactly. "
          "Use same-period money. change = second minus first; percent_change = change as a percent of the first; ratio = "
          "first divided by second; share = first as a percent of second; sum and average use every value.",
          {"op": {"type": "string", "enum": list(OPERATIONS)},
           "figures": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6}}, ["op", "figures"]),
    _tool("search_businesses", "Search public listings of local businesses (OpenStreetMap), for example plumbers in Austin. "
          "At most one search per question.",
          {"type": {"type": "string", "maxLength": 60}, "place": {"type": "string", "maxLength": 80}}, ["type", "place"]),
    _tool("find_help", "Look up how Solwise works or what a word means in the Help guide.",
          {"query": {"type": "string", "maxLength": 200}}, ["query"]),
]


@dataclass(slots=True)
class ToolEnv:
    report: dict[str, Any] | None
    patterns: Sequence[Pattern]
    sales: chat.SalesContext | None
    evidence: Evidence
    search: Callable[[str, str], Mapping[str, Any]] | None = None
    searches_left: int = 1
    searched: bool = False
    line_refs: dict[str, str] | None = None


def evidence_for(report: dict[str, Any] | None) -> Evidence:
    """An empty ``Evidence`` that already knows this report's period labels, years and dates (so they are not "numbers")."""
    if not report:
        return Evidence()
    periods = report.get("reporting_periods") or []
    labels = tuple(p["label"] for p in periods if p.get("label")) + tuple(chat.period_words(p) for p in periods)
    dates = tuple(sorted({p[k] for p in periods for k in ("start_date", "end_date") if p.get(k)}))
    return Evidence(labels, _years(report), dates)


def figure_pack(chat_input: chat.ChatInput, evidence: Evidence) -> dict[str, Any]:
    """The part of a chat input Sol uses: figure rows with citable handles, findings, what is missing, sales totals."""
    pack: dict[str, Any] = {}
    rows = []
    handles = {}
    block = chat_input.payload.get("analysis")
    if block:  # first, so its rows are the first figures shown, and in a refusal too
        analysis_rows = []
        for entry in block["rows"]:
            if entry.get("tool") == "line" and len(analysis_rows) >= MAX_ANALYSIS_ROWS:
                continue
            figure = chat_input.figures.get(entry["r"])
            if figure is None:
                continue
            handle = evidence.add_figure(figure["id"], figure)
            handles[entry["r"]] = handle
            analysis_rows.append({"id": handle, **{k: v for k, v in entry.items() if k != "r"}})
        pack["analysis"] = {k: v for k, v in block.items() if k != "rows"} | {"rows": analysis_rows}
        evidence.add_text(json.dumps(pack["analysis"], ensure_ascii=True))
        view = chat.analysis_view(chat_input)
        if view is not None and not evidence.sections:
            evidence.sections.append({"title": f"Calculated by Solwise, {view['from']} (baseline) to {view['to']}",
                                      "lines": view["summary"]})
    # With an analysis, its rows already hold both periods' figures: only a few single-period rows are added beside them.
    for entry in chat_input.payload.get("metrics", [])[:MAX_ROWS_WITH_ANALYSIS if block else MAX_ROWS]:
        figure = chat_input.figures.get(entry["r"])
        if figure is None:
            continue
        handle = evidence.add_figure(figure["id"], figure)
        handles[entry['r']] = handle
        what = f"{entry['l']}" + (f" - {entry['s']}" if "s" in entry else "") + f" ({entry['p']})" \
            + (f" compared with {entry['c']}" if "c" in entry else "")
        rows.append({"id": handle, "what": what, "value": entry["d"]})
    if rows:
        pack["figures"] = rows
        evidence.bind_input(chat_input, handles)
    findings = [p["t"] for p in chat_input.payload.get("patterns", [])[:MAX_FINDINGS]]
    if findings:
        pack["findings"] = findings
        for text in findings:
            evidence.add_text(text)
    for key in ("missing", "not_in_report", "not_available"):
        items = chat_input.payload.get(key)
        if items:
            pack[key] = [str(i) for i in list(items)[:4]]
            evidence.add_text(" ".join(pack[key]))
    block = chat_input.payload.get("sales")
    if block:
        pack["sales"] = block
        evidence.add_text(json.dumps(block, ensure_ascii=True))
    return pack


def _get_figures(args: Mapping[str, Any], env: ToolEnv) -> dict[str, Any]:
    if env.report is None or not chat.chat_available(env.report):
        return {"error": "There are no calculated figures yet. A profit and loss file would answer this."}
    need = chat.clean_question(args.get("need"))[:200]
    if not need:
        return {"error": "Say what you need, for example 'revenue for August'."}
    built = chat.build_chat_input(env.report, env.patterns, need, (), env.sales, env.line_refs)
    return figure_pack(built, env.evidence) or {"error": "Nothing in the report matches that."}


def summarise_search(outcome: Mapping[str, Any], limit: int = MAX_EXAMPLES) -> dict[str, Any]:
    error = outcome.get("error")
    if error:
        message = error.get("message") if isinstance(error, Mapping) else error
        result: dict[str, Any] = {"error": clean_label(message)[:200] or "The search did not work."}
        candidates = outcome.get("candidates")
        if candidates:
            result["which_place"] = [clean_label(c)[:80] for c in list(candidates)[:4]]
        return result
    run = outcome.get("run")
    if run is None:
        return {"error": "The search did not return anything."}
    examples = [{"name": clean_label(r.name)[:80], "place": clean_label(r.location or "")[:80]} for r in list(run.rows)[:limit]]
    return {"found": int(run.returned), "area": clean_label(run.area_label)[:80], "kind": clean_label(run.category_label)[:60],
            "examples": examples, "note": "Public OpenStreetMap listings; not checked or verified by Solwise."}


def _search(args: Mapping[str, Any], env: ToolEnv) -> dict[str, Any]:
    if env.search is None:
        return {"error": "Business search is not available right now."}
    if env.searches_left < 1:
        return {"error": "Only one business search per question."}
    kind, place = clean_label(args.get("type"))[:60], clean_label(args.get("place"))[:80]
    if not kind or not place:
        return {"error": "Give both a kind of business and a place."}
    env.searches_left -= 1
    env.searched = True
    try:
        outcome = env.search(kind, place)
    except Exception as error:  # never show or log provider text; the type only
        log.error("Sol's business search failed (%s)", type(error).__name__)
        return {"error": "The search did not work this time."}
    return summarise_search(outcome)


def _find_help(args: Mapping[str, Any], env: ToolEnv) -> dict[str, Any]:
    hits = find(chat.clean_question(args.get("query"))[:200], limit=2)
    if not hits:
        return {"error": "The guide has nothing on that."}
    return {"guide": [{"q": h["q"], "a": h["a"]} for h in hits]}


_SIMPLE: dict[str, Callable[[Mapping[str, Any], ToolEnv], dict[str, Any]]] = {
    "get_figures": _get_figures, "search_businesses": _search, "find_help": _find_help,
}


def run_tool(name: str, arguments: str, env: ToolEnv) -> str:
    """Run one tool call; the JSON text of its result. Never raises."""
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        args = None
    if not isinstance(args, dict):
        result: dict[str, Any] = {"error": "The tool arguments were not valid JSON."}
    elif name == "calculate":
        from gambit.insights.calculations import calculate as calculate_refs
        figures = args.get('figures')
        if figures is not None:
            computed = calculate_refs(args.get('op'), figures, env.evidence.operand_figures())
            if 'error' in computed:
                result = computed
            else:
                figure = computed['figure']
                handle = env.evidence.add_figure(figure['id'], figure)
                env.evidence.calculations.append({**computed, 'handle': handle})
                result = {'id': handle, 'op': args.get('op'), 'operands': figures, 'result': figure['value'],
                          'how': figure['formula'], 'text': computed['text']}
        else:
            result = {'error': 'Choose the source figure ids for this calculation, not new values.'}
    elif name in _SIMPLE:
        result = _SIMPLE[name](args, env)
    else:
        result = {"error": "Unknown tool."}
    text = json.dumps(result, ensure_ascii=True, separators=(",", ":"))
    env.evidence.add_text(text)
    return text
