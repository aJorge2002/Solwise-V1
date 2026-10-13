"""A guarded smoke test of the real AI provider, on the bundled SYNTHETIC statement.

    python -m gambit.insights.smoke --max-usd 0.01 --approve-spend

It makes at most ONE real request, and only when a person has said how much they are willing to spend
(``--max-usd``) and confirmed it (``--approve-spend``). The ceiling is enforced by the same ledger
the application uses: the request's worst-case cost is reserved first, so a ceiling below the worst
case makes no call at all. The key comes from GROQ_API_KEY and is never printed. No real customer data
is involved: the input is Gambit's own sample statement.
"""

from __future__ import annotations

import argparse
import os
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from gambit.books.demo import SAMPLE_CSV
from gambit.books.report import analyze_to_report
from gambit.insights.interpret import interpret_report
from gambit.insights.ledger import MICRO, AiLedger, Limits, Pricing, pricing_from_env, usd_to_micro
from gambit.insights.patterns import notable_patterns
from gambit.research import groq

MAX_ALLOWED_CEILING_MICRO = 5 * MICRO  # a smoke test never needs more than a few dollars


def _usd(micro: int) -> str:
    return f"${micro // MICRO}.{micro % MICRO:06d}"


def main(
    argv: list[str] | None = None, *, environ: Mapping[str, str] | None = None,
    client_factory: Callable[[str], object] | None = None, out: Callable[[str], None] = print,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.insights.smoke", description=__doc__.splitlines()[0])
    parser.add_argument("--max-usd", help="the most you approve spending on this test, in USD (for example 0.01)")
    parser.add_argument("--approve-spend", action="store_true", help="confirm that you approve spending up to --max-usd")
    args = parser.parse_args(argv)
    env = environ if environ is not None else os.environ

    if not args.max_usd or not args.approve_spend:
        out("Refusing to run: a real request costs real money. Give a ceiling with --max-usd (for example 0.01) and "
            "confirm it with --approve-spend.")
        return 2
    try:
        ceiling = usd_to_micro(args.max_usd, "--max-usd")
    except ValueError as error:
        out(f"Refusing to run: {error}")
        return 2
    if not 0 < ceiling <= MAX_ALLOWED_CEILING_MICRO:
        out("Refusing to run: --max-usd must be greater than 0 and at most 5.")
        return 2
    api_key = groq.api_key_from(env)
    if not api_key:
        out("Refusing to run: set the GROQ_API_KEY environment variable first. The key is never printed or stored.")
        return 2
    try:
        pricing: Pricing = pricing_from_env(env)
    except ValueError as error:
        out(f"Refusing to run: {error}")
        return 2

    report = analyze_to_report(SAMPLE_CSV.read_bytes(), business_label="Synthetic sample", generated_at="2026-01-01T00:00:00+00:00")
    with tempfile.TemporaryDirectory(prefix="gambit-smoke-") as folder:
        ledger = AiLedger(Path(folder) / "ai_usage.db")
        limits = Limits(user_daily_micro=ceiling, user_total_micro=ceiling, user_credits=1, app_daily_micro=ceiling, app_monthly_micro=ceiling)
        outcome = interpret_report(
            ledger=ledger, owner_id="smoke-test", report_id="smoke-report", report=report, patterns=notable_patterns(report),
            client_factory=client_factory, api_key=api_key, pricing=pricing, limits=limits,
        )
        summary, latest = ledger.summary(), ledger.latest_request()
    out("Smoke test of the real provider on the bundled synthetic statement (no customer data).")
    out(f"status: {outcome.status}")
    if latest and latest["input_tokens"] is not None:
        out(f"tokens: {latest['input_tokens']} in, {latest['output_tokens']} out")
    out(f"estimated cost: {_usd(int(summary['cost_micro']))}")
    out(f"ceiling: {_usd(ceiling)}")
    if outcome.interpretation:
        out(f"items accepted: {len(outcome.interpretation['items'])}, rejected by the evidence checks: "
            f"{outcome.interpretation['rejected_items']}")
    if outcome.status not in ("ok", "rejected"):
        out(outcome.message)
    return 0 if outcome.status in ("ok", "rejected") else 1


if __name__ == "__main__":
    raise SystemExit(main())
