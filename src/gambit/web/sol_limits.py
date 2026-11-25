"""Sol's per-account question cap (spec 2026-10-13, S3): a daily number of questions for each signed-in account, for the
testing period, set by GAMBIT_SOL_USER_DAILY_QUESTIONS (default 30). It reuses the report chat's in-memory limiter: a restart
clears the counts, which owners cannot trigger; one process only. The dollar ceilings in the AI ledger still apply on top."""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping

from gambit.web.chat_limits import HOUR, ChatRateLimit

DEFAULT_DAILY_QUESTIONS = 30
ENV_VAR = "GAMBIT_SOL_USER_DAILY_QUESTIONS"


def daily_questions_from_env(environ: Mapping[str, str] | None = None) -> int:
    source = environ if environ is not None else os.environ
    text = (source.get(ENV_VAR) or "").strip()
    if not text:
        return DEFAULT_DAILY_QUESTIONS
    if not re.fullmatch(r"\d{1,4}", text) or int(text) < 1:
        raise ValueError(f"{ENV_VAR} must be a whole number from 1 to 9999.")
    return int(text)


def make_limit(daily: int) -> ChatRateLimit:
    return ChatRateLimit(per_hour=daily, per_day=daily)


def limit_message(seconds: int, daily: int) -> str:
    hours = max(1, math.ceil(seconds / HOUR))
    return (f"You have asked Sol {daily} questions today, the most it takes while Solwise is being tested. "
            f"Sol can answer again in about {hours} hour{'s' if hours != 1 else ''}. Nothing was charged.")
