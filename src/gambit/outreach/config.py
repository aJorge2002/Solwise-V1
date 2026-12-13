"""Outreach settings from the environment (2026-11-21). Secrets come from the environment only and are never printed.

``GAMBIT_OUTREACH_MODE``: ``demo`` uses fictional fixture candidates and pages and a local outbox; anything else is live
(OpenStreetMap, the business's own website, and Gmail for sending). Paid OpenAI calls are off unless the model and both
prices are set together with ``OPENAI_API_KEY``; a partial set stops startup (fail closed)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from gambit.db.connection import default_db_path
from gambit.insights.ledger import Pricing, usd_to_micro

MODE_VAR = "GAMBIT_OUTREACH_MODE"
KEY_VAR = "OPENAI_API_KEY"
MODEL_VAR = "GAMBIT_OUTREACH_OPENAI_MODEL"
PRICE_IN_VAR = "GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK"
PRICE_OUT_VAR = "GAMBIT_OUTREACH_PRICE_OUTPUT_USD_PER_MTOK"
RUN_MAX_VAR = "GAMBIT_OUTREACH_RUN_MAX_USD"
EFFORT_VAR = "GAMBIT_OUTREACH_OPENAI_EFFORT"   # how much a GPT-5 model thinks first; "off" sends no setting (older models)
EFFORTS = ("none", "minimal", "low", "medium", "high", "off")
DEFAULT_EFFORT = "low"
SECRET_VAR = "GAMBIT_OUTREACH_OPTOUT_SECRET"
# 2026-12-13: the secrets used before the last rotation, comma separated. Unsubscribe links signed with one still work for
# an address the business really emailed; nothing new is signed with them, and lead audit links never use them.
PREVIOUS_SECRET_VAR = "GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS"
OUTBOX_VAR = "GAMBIT_OUTREACH_OUTBOX_DIR"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DEFAULT_RUN_MAX_USD = "1.00"   # 2026-11-22: each prospect now gets one AI fit check


class OutreachConfigError(ValueError):
    """An outreach setting is present but unusable. Startup stops; nothing runs half set up."""


# 2026-11-23 (owner: Outreach on Claude): Claude settings, each provider set fully or not at all
AI_VAR = "GAMBIT_OUTREACH_AI"
CLAUDE_KEY_VAR = "ANTHROPIC_API_KEY"
CLAUDE_MODEL_VAR = "GAMBIT_OUTREACH_CLAUDE_MODEL"
CLAUDE_PRICE_IN_VAR = "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK"
CLAUDE_PRICE_OUT_VAR = "GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK"
SEARCH_PRICE_VAR = "GAMBIT_OUTREACH_SEARCH_USD_PER_1000"
DEFAULT_SEARCH_USD_PER_1000 = "10.00"
# 2026-12-08 (owner: a cheaper model per job): a second Claude model, with its own prices, for the jobs named in
# GAMBIT_OUTREACH_CLAUDE_FAST_FOR (search, brief, details, fit, profile, draft). Set all four together or none.
FAST_MODEL_VAR = "GAMBIT_OUTREACH_CLAUDE_FAST_MODEL"
FAST_PRICE_IN_VAR = "GAMBIT_OUTREACH_CLAUDE_FAST_PRICE_INPUT_USD_PER_MTOK"
FAST_PRICE_OUT_VAR = "GAMBIT_OUTREACH_CLAUDE_FAST_PRICE_OUTPUT_USD_PER_MTOK"
FAST_FOR_VAR = "GAMBIT_OUTREACH_CLAUDE_FAST_FOR"
FAST_JOBS = {"search": "outreach_search", "brief": "outreach_brief", "details": "outreach_details", "fit": "outreach_fit",
             "profile": "outreach_profile", "draft": "outreach_draft"}


@dataclass(frozen=True)
class AIConfig:
    api_key: str
    model: str
    pricing: Pricing
    effort: str | None = DEFAULT_EFFORT   # OpenAI: how much a GPT-5 model thinks (None: no setting). Claude sets effort per job.
    provider: str = "openai"
    search_micro_per_call: int = 0        # Claude web search fee per search, in micro dollars
    routes: tuple[tuple[str, str, Pricing], ...] = ()   # (purpose, model, pricing) for jobs on another model

    def route(self, purpose: str | None) -> tuple[str, Pricing]:
        """The model and prices for one job: its own route when set, else the main model."""
        for job, model, pricing in self.routes:
            if job == purpose:
                return model, pricing
        return self.model, self.pricing


OpenAIConfig = AIConfig   # the name existing code and tests use


@dataclass(frozen=True)
class OutreachConfig:
    mode: str
    ai: AIConfig | None
    run_max_micro: int
    optout_secret: str | None
    outbox_dir: Path
    fixtures_dir: Path = FIXTURES_DIR
    optout_previous: tuple[str, ...] = ()   # secrets from before the last rotation (PREVIOUS_SECRET_VAR)

    @property
    def demo(self) -> bool:
        return self.mode == "demo"

    @property
    def openai(self) -> AIConfig | None:
        """The paid AI settings, whichever provider (kept for existing callers)."""
        return self.ai

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> OutreachConfig:
        env = os.environ if environ is None else environ

        def get(name: str) -> str:
            return str(env.get(name) or "").strip()

        mode = get(MODE_VAR).lower() or "live"
        if mode not in ("demo", "live"):
            raise OutreachConfigError(f"{MODE_VAR} must be demo or live.")
        def pricing_of(price_in: str, price_out: str) -> Pricing:
            try:
                return Pricing(usd_to_micro(get(price_in), price_in), usd_to_micro(get(price_out), price_out))
            except ValueError as error:
                raise OutreachConfigError(str(error)) from None

        openai = None
        switches = [get(MODEL_VAR), get(PRICE_IN_VAR), get(PRICE_OUT_VAR)]
        if any(switches):
            if not all(switches) or not get(KEY_VAR):
                raise OutreachConfigError(f"Set {KEY_VAR}, {MODEL_VAR}, {PRICE_IN_VAR} and {PRICE_OUT_VAR} together, or none of them.")
            effort = get(EFFORT_VAR).lower() or DEFAULT_EFFORT
            if effort not in EFFORTS:
                raise OutreachConfigError(f"{EFFORT_VAR} must be one of {', '.join(EFFORTS)}.")
            openai = AIConfig(get(KEY_VAR), get(MODEL_VAR), pricing_of(PRICE_IN_VAR, PRICE_OUT_VAR),
                              None if effort == "off" else effort, provider="openai")
        claude = None
        claude_switches = [get(CLAUDE_KEY_VAR), get(CLAUDE_MODEL_VAR), get(CLAUDE_PRICE_IN_VAR), get(CLAUDE_PRICE_OUT_VAR)]
        if any(claude_switches):
            if not all(claude_switches):
                raise OutreachConfigError(f"Set {CLAUDE_KEY_VAR}, {CLAUDE_MODEL_VAR}, {CLAUDE_PRICE_IN_VAR} and "
                                          f"{CLAUDE_PRICE_OUT_VAR} together, or none of them.")
            try:
                search = usd_to_micro(get(SEARCH_PRICE_VAR) or DEFAULT_SEARCH_USD_PER_1000, SEARCH_PRICE_VAR) // 1000
            except ValueError as error:
                raise OutreachConfigError(str(error)) from None
            routes: tuple[tuple[str, str, Pricing], ...] = ()
            fast = [get(FAST_MODEL_VAR), get(FAST_PRICE_IN_VAR), get(FAST_PRICE_OUT_VAR), get(FAST_FOR_VAR)]
            if any(fast):
                if not all(fast):
                    raise OutreachConfigError(f"Set {FAST_MODEL_VAR}, {FAST_PRICE_IN_VAR}, {FAST_PRICE_OUT_VAR} and "
                                              f"{FAST_FOR_VAR} together, or none of them.")
                jobs = [j.strip().lower() for j in get(FAST_FOR_VAR).split(",") if j.strip()]
                unknown = [j for j in jobs if j not in FAST_JOBS]
                if unknown or not jobs:
                    raise OutreachConfigError(f"{FAST_FOR_VAR} lists jobs from: {', '.join(FAST_JOBS)}.")
                fast_pricing = pricing_of(FAST_PRICE_IN_VAR, FAST_PRICE_OUT_VAR)
                routes = tuple((FAST_JOBS[j], get(FAST_MODEL_VAR), fast_pricing) for j in dict.fromkeys(jobs))
            claude = AIConfig(get(CLAUDE_KEY_VAR), get(CLAUDE_MODEL_VAR), pricing_of(CLAUDE_PRICE_IN_VAR, CLAUDE_PRICE_OUT_VAR),
                              None, provider="claude", search_micro_per_call=search, routes=routes)
        chosen = get(AI_VAR).lower()
        if chosen and chosen not in ("claude", "openai"):
            raise OutreachConfigError(f"{AI_VAR} must be claude or openai.")
        if not chosen and openai is not None and claude is not None:
            raise OutreachConfigError(f"Both Claude and OpenAI are set up: set {AI_VAR} to claude or openai.")
        ai = {"claude": claude, "openai": openai}[chosen] if chosen else (claude or openai)
        if chosen and ai is None:
            raise OutreachConfigError(f"{AI_VAR} is {chosen}, but that provider's settings are not all set.")
        try:
            run_max = usd_to_micro(get(RUN_MAX_VAR) or DEFAULT_RUN_MAX_USD, RUN_MAX_VAR)
        except ValueError as error:
            raise OutreachConfigError(str(error)) from None
        outbox = Path(get(OUTBOX_VAR)) if get(OUTBOX_VAR) else default_db_path().with_name("outreach_outbox")
        current = get(SECRET_VAR) or None
        previous = tuple(dict.fromkeys(s.strip() for s in get(PREVIOUS_SECRET_VAR).split(",") if s.strip() and s.strip() != current))
        return cls(mode=mode, ai=ai, run_max_micro=run_max, optout_secret=current, outbox_dir=outbox, optout_previous=previous)
