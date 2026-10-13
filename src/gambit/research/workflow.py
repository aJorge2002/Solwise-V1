"""Research Business: the whole automatic workflow behind one click.

    OpenStreetMap website known?  yes -> skip the search
                                  no  -> one Groq browser-search request (cached), then every
                                         candidate is safety-checked and identity-checked
    website established?          no  -> stop safely and say why (nothing is researched)
                                  yes -> read up to 3 pages, one separate Groq analysis request
                                         (cached), validate, store

Websites in effect, strongest first: analyst-confirmed, OpenStreetMap, and only when neither
exists, one selected by the search. A website is never replaced by a search result. At most one
search request and one analysis request are made per click, and none when the cached results for
the same inputs exist. Nothing here retries.
"""

from __future__ import annotations

import dataclasses
import os
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from gambit.discovery.service import BusinessRow

from . import discovery, service, websites
from .safe_fetch import SiteFetcher

STOP_MESSAGES = {
    "not_found": (
        "No official website could be found for this business, so nothing was researched. "
        "If you know its website you can add it with Add website."
    ),
    "needs_review": (
        "Several plausible websites were found and they could not be told apart, so none was chosen "
        "and nothing was researched. Review them below."
    ),
    "no_verifiable_candidate": (
        "Websites were suggested, but none could be matched to this business, so none was used and "
        "nothing was researched. See what was checked below."
    ),
}


class ResearchStopped(service.ResearchError):
    """The workflow stopped before research because no website could be established."""

    def __init__(self, code: str, message: str, record: dict[str, Any] | None = None):
        super().__init__(code, message)
        self.record = record


@dataclass
class WorkflowOutcome:
    research: service.ResearchOutcome
    discovery: dict[str, Any] | None  # the website search record, when the website came from one
    searched: bool  # a Groq browser-search request was made during this run
    api_calls: int  # Groq requests made in total (search + analysis)


def run_business_research(
    conn: sqlite3.Connection,
    business: BusinessRow,
    *,
    research_dir: str | os.PathLike[str],
    discovery_dir: str | os.PathLike[str],
    websites_dir: str | os.PathLike[str],
    fetcher_factory: Callable[[str], SiteFetcher] = SiteFetcher,
    client_factory: service.ClientFactory | None = None,
    environ: Mapping[str, str] | None = None,
    search_again: bool = False,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> WorkflowOutcome:
    """Research one business, finding its website first if none is saved.

    ``business`` is the plain database row. Raises ResearchStopped (no website established) or
    ResearchError (anything else), both with messages that are safe to show."""
    if not service.is_eligible(business, "live"):
        raise service.ResearchError("not_eligible", "Only saved, real businesses can be researched.")
    working = dataclasses.replace(business)
    websites.apply_confirmed([working], websites_dir)
    discovery.apply_discovered([working], discovery_dir)

    record: dict[str, Any] | None = None
    searched = False
    if not working.website_url:
        try:
            record, from_cache = discovery.discover_website(
                conn, business, directory=discovery_dir, websites_directory=websites_dir,
                fetcher_factory=fetcher_factory, client_factory=client_factory, environ=environ,
                refresh=search_again, now=now,
            )
        except discovery.DiscoveryError as error:
            raise service.ResearchError(error.code, error.message) from None
        searched = not from_cache
        if record["outcome"] != "selected":
            raise ResearchStopped(record["outcome"], STOP_MESSAGES[record["outcome"]], record)
        discovery.apply_discovered([working], discovery_dir)
    elif working.website_source == discovery.SOURCE:
        record = discovery.load_discovery(working.business_id or "", discovery_dir)

    outcome = service.run_research(
        working, research_dir=research_dir, fetcher_factory=fetcher_factory,
        client_factory=client_factory, environ=environ, now=now,
        discovery=discovery.summary(record) if record and working.website_source == discovery.SOURCE else None,
    )
    return WorkflowOutcome(outcome, record, searched, int(searched) + outcome.api_calls)
