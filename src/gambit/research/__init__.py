"""AI website research: a few public pages of one business, read with care, analysed by Groq,
and checked against the page text before anything is kept. See README, "AI website research"."""

from .store import ReportError, get_research_report, load_report

__all__ = ["ReportError", "get_research_report", "load_report"]
