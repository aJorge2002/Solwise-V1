"""Breadcrumb trail for signed-in pages (2026-12-20). The parents come from ui_nav.trail; the links come only from the
member's already resolved menu, so role, plan and feature checks are the menu's own. Never raises: a trail that cannot
be built is left out and the page still renders."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from flask import Flask, request, url_for

from gambit.web import ui_nav

log = logging.getLogger(__name__)


def menu_links(groups: Iterable[Mapping[str, Any]] | None) -> dict[str, tuple[str, str]]:
    """endpoint -> (word, href) from sidebar groups; the first group (daily places) wins over More entries."""
    links: dict[str, tuple[str, str]] = {}
    for group in groups or ():
        for item in group.get("items") or ():
            endpoint = item.get("endpoint") if isinstance(item, Mapping) else None
            if endpoint and item.get("href") and endpoint not in links:
                links[endpoint] = (str(item.get("word") or ""), str(item["href"]))
    return links


def build(groups: Any = None, home: Any = None, extra: Mapping[str, tuple[str, str]] | None = None,
          hrefs: Mapping[str, str] | None = None) -> list[tuple[str, str]]:
    """``extra`` adds parents a page knows about (its own record's parent, same access as the page); ``hrefs`` swaps the
    href of a parent the menu already links, so a page can keep its context (a week, a filter) on the way back."""
    try:
        groups = list(groups or ())
        links = menu_links(groups)
        first = groups[0]["items"][0] if groups and groups[0].get("items") else None
        if first and first.get("endpoint") == "agency_client":
            # Inside a client the daily Home is the client's home; the trail names it by the client.
            links["agency_client"] = (str(groups[0].get("word") or "Client"), str(first["href"]))
            client_id = (request.view_args or {}).get("client_id")
            if client_id:
                links.setdefault("agency_client_more", ("More", url_for("agency_client_more", client_id=client_id)))
        if "agency" in links:   # an agency member's menu (All clients is open to every member): the directory is too
            links.setdefault("agency_more", ("More", url_for("agency_more")))
        if "work_plans" in links:   # saved ideas are a tab of Plans, open to whoever has Plans
            links.setdefault("work_ideas", ("Saved ideas", url_for("work_plans", tab="ideas")))
        if "work_outreach" in links:   # the tabs of Leads, open to whoever has Leads (2026-12-22)
            links.setdefault("work_outreach_leads", ("Your leads", url_for("work_outreach_leads")))
            links.setdefault("work_outreach_proposal_match", ("Proposals", url_for("work_outreach_proposal_match")))
        links.update(extra or {})
        for endpoint, href in (hrefs or {}).items():
            if endpoint in links and href:
                links[endpoint] = (links[endpoint][0], str(href))
        return ui_nav.trail(request.endpoint or "", request.path, links, str(home) if home else None)
    except Exception:   # noqa: BLE001 - the frame must never break a page
        log.exception("Breadcrumb trail failed")
        return []


def register(app: Flask) -> None:
    app.jinja_env.globals.setdefault("ui_trail", build)
