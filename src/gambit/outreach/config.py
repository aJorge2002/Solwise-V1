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
OUTBOX_VAR = "GAMBIT_OUTREACH_OUTBOX_DIR"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DEFAULT_RUN_MAX_USD = "1.00"   # 2026-11-22: each prospect now gets one AI fit check


class OutreachConfigError(ValueError):
    """An outreach setting is present but unusable. Startup stops; nothing runs half set up."""


@dataclass(frozen=True)
class OpenAIConfig:
    api_key: str
    model: str
    pricing: Pricing
    effort: str | None = DEFAULT_EFFORT   # None: no thinking setting is sent


@dataclass(frozen=True)
class OutreachConfig:
    mode: str
    openai: OpenAIConfig | None
    run_max_micro: int
    optout_secret: str | None
    outbox_dir: Path
    fixtures_dir: Path = FIXTURES_DIR

    @property
    def demo(self) -> bool:
        return self.mode == "demo"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> OutreachConfig:
        env = os.environ if environ is None else environ

        def get(name: str) -> str:
            return str(env.get(name) or "").strip()

        mode = get(MODE_VAR).lower() or "live"
        if mode not in ("demo", "live"):
            raise OutreachConfigError(f"{MODE_VAR} must be demo or live.")
        switches = [get(MODEL_VAR), get(PRICE_IN_VAR), get(PRICE_OUT_VAR)]
        openai = None
        if any(switches):
            if not all(switches) or not get(KEY_VAR):
                raise OutreachConfigError(f"Set {KEY_VAR}, {MODEL_VAR}, {PRICE_IN_VAR} and {PRICE_OUT_VAR} together, or none of them.")
            try:
                pricing = Pricing(usd_to_micro(get(PRICE_IN_VAR), PRICE_IN_VAR), usd_to_micro(get(PRICE_OUT_VAR), PRICE_OUT_VAR))
            except ValueError as error:
                raise OutreachConfigError(str(error)) from None
            effort = get(EFFORT_VAR).lower() or DEFAULT_EFFORT
            if effort not in EFFORTS:
                raise OutreachConfigError(f"{EFFORT_VAR} must be one of {', '.join(EFFORTS)}.")
            openai = OpenAIConfig(get(KEY_VAR), get(MODEL_VAR), pricing, None if effort == "off" else effort)
        try:
            run_max = usd_to_micro(get(RUN_MAX_VAR) or DEFAULT_RUN_MAX_USD, RUN_MAX_VAR)
        except ValueError as error:
            raise OutreachConfigError(str(error)) from None
        outbox = Path(get(OUTBOX_VAR)) if get(OUTBOX_VAR) else default_db_path().with_name("outreach_outbox")
        return cls(mode=mode, openai=openai, run_max_micro=run_max, optout_secret=get(SECRET_VAR) or None, outbox_dir=outbox)
