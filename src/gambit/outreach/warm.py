"""Read businesses' websites ahead of time, so a first Leads search is as quick as a repeat (2026-12-21).

    python -m gambit.outreach.warm "marketing agencies, consultants" --sites 300

Reads the business list's websites for these buyer types through the same safe reader as a search (robots.txt, public
addresses, size and time limits, at most three pages a site) into the shared page cache. No AI, no cost, no contact
with anyone. Sites read this week are skipped."""

from __future__ import annotations

import argparse
import os
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from gambit.outreach.page_cache import DB_FILENAME, PageCache, read_site
from gambit.outreach.sources import MAP_PAGE_SIZE, MAX_MAP_PAGES, Candidate, dedupe, has_site
from gambit.research.safe_fetch import FetchBlocked


def warm(cands: Iterable[Candidate], *, fetcher_factory: Callable[[str], object], pages: PageCache, workers: int = 6
         ) -> dict[str, int]:
    def one(cand: Candidate) -> str:
        if pages.get(cand.website):
            return "saved_already"
        try:
            read_site(fetcher_factory, cand.website, pages)
            return "read"
        except FetchBlocked:
            return "could_not_read"
        except Exception:   # one odd page never stops the rest
            return "could_not_read"
    with ThreadPoolExecutor(max(1, workers)) as pool:
        got = Counter(pool.map(one, [c for c in cands if has_site(c)]))
    return {k: got[k] for k in ("read", "saved_already", "could_not_read")}


def main(argv: list[str] | None = None) -> int:
    from gambit.outreach import own_words, sources
    from gambit.outreach.buyers import RunInputs
    from gambit.outreach.store import OutreachStore
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("buyers", help="kinds of buyer, comma separated")
    ap.add_argument("--sites", type=int, default=300, help="the most websites to read")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args(argv)
    pages = PageCache.from_env(os.environ, OutreachStore().path.with_name(DB_FILENAME))
    if pages is None:
        print("The page cache is off.")
        return 1
    inputs = own_words.resolve(RunInputs.parse({"service": "x", "scope": "nationwide", "buyer_kind": "other",
                                                "extra_words": args.buyers, "next_step": "x", "count": "1"}))
    last = min(MAX_MAP_PAGES, args.sites // MAP_PAGE_SIZE * 2 + 1) - 1   # about half the listings have a website
    found = dedupe(list(sources.osm_candidates(inputs, geocoder=None, page=last)))
    print(warm([c for c in found if has_site(c)][:args.sites], fetcher_factory=sources.live_fetcher(), pages=pages,
               workers=args.workers))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
