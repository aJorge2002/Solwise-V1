"""Search and sharing basics for the public site (2026-12-08): canonical addresses, robots.txt, sitemap.xml, social
sharing tags and the structured data on the About and founder pages.

Only the production site on its own address (GAMBIT_PUBLIC_URL, e.g. https://solwise.org) asks to be indexed. Every
other host (a local build, test.solwise.org, www.solwise.org, an agency's own domain) gets ``noindex`` on its pages and a
robots.txt that disallows everything, so a preview never competes with the real site."""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from typing import Any

from flask import Flask, Response, request, url_for

FOUNDER_NAME = "Adrian Jorge"
FOUNDER_LINKEDIN = "https://www.linkedin.com/in/adrianjorge02/"   # owner-provided, 2026-12-09

# Public, indexable pages, by endpoint. Signed-in pages, the free report's results and hidden pages stay out.
SITEMAP_ENDPOINTS = ("home", "about", "founder", "plans", "help_page", "your_data", "accepted_files", "privacy", "terms")


def register_seo(app: Flask, *, production: Callable[[], bool], public_url: Callable[[], str | None]) -> None:
    def site_root() -> str:
        """The canonical scheme://host: GAMBIT_PUBLIC_URL when set, else the address this request came in on."""
        return (public_url() or request.host_url).rstrip("/")

    def indexable() -> bool:
        base = public_url()
        if not (production() and base):
            return False
        return request.host.lower() == urllib.parse.urlsplit(base).netloc.lower()

    def absolute(endpoint: str, **values: Any) -> str:
        return site_root() + url_for(endpoint, **values)

    @app.context_processor
    def seo_helpers() -> dict[str, Any]:
        return {"seo_indexable": indexable(), "site_root": site_root(), "absolute_url": absolute,
                "canonical_url": site_root() + request.path}

    @app.get("/robots.txt")
    def robots_txt() -> Response:
        if indexable():
            body = f"User-agent: *\nAllow: /\n\nSitemap: {absolute('sitemap_xml')}\n"
        else:
            body = "User-agent: *\nDisallow: /\n"
        return Response(body, mimetype="text/plain")

    @app.get("/sitemap.xml")
    def sitemap_xml() -> Response:
        rows = "".join(f"  <url><loc>{absolute(endpoint)}</loc></url>\n" for endpoint in SITEMAP_ENDPOINTS)
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + rows + "</urlset>\n")
        return Response(body, mimetype="application/xml")


def organization_id(root: str) -> str:
    return f"{root}/#organization"


def founder_id(root: str) -> str:
    return f"{root}/about/adrian-jorge#person"


def organization(root: str, *, contact: str = "") -> dict[str, Any]:
    """Solwise as shown on the About page. No founding date, ratings or social profiles: none are published."""
    org: dict[str, Any] = {
        "@type": "Organization",
        "@id": organization_id(root),
        "name": "Solwise",
        "url": root + "/",
        "logo": root + "/static/img/solwise-logo-512.png",
        "description": ("Solwise is software for agencies and consultants who serve local businesses: it finds local "
                        "businesses that need their services, drafts sourced outreach, and helps run client work with AI."),
        "founder": {"@id": founder_id(root)},
        "memberOf": {"@type": "ProgramMembership", "programName": "NVIDIA Inception"},
    }
    if contact:
        org["email"] = contact
    return org


def founder(root: str) -> dict[str, Any]:
    """The founder as shown on his page. No credentials or schools; the one profile is the LinkedIn the owner gave."""
    return {
        "@type": "Person",
        "@id": founder_id(root),
        "name": FOUNDER_NAME,
        "jobTitle": "Founder & CEO",
        "url": root + "/about/adrian-jorge",
        "worksFor": {"@id": organization_id(root)},
        "sameAs": [FOUNDER_LINKEDIN],
        "description": "Adrian Jorge is the founder of Solwise, which he builds to apply AI to practical business work.",
    }


def about_graph(root: str, page_url: str, *, contact: str = "") -> dict[str, Any]:
    return {"@context": "https://schema.org", "@graph": [
        {"@type": "AboutPage", "@id": page_url + "#webpage", "url": page_url, "name": "About Solwise",
         "about": {"@id": organization_id(root)}},
        organization(root, contact=contact),
        {"@type": "Person", "@id": founder_id(root), "name": FOUNDER_NAME, "url": root + "/about/adrian-jorge"},
    ]}


def founder_graph(root: str, page_url: str) -> dict[str, Any]:
    return {"@context": "https://schema.org", "@graph": [
        {"@type": "WebPage", "@id": page_url + "#webpage", "url": page_url, "name": "Adrian Jorge, founder of Solwise",
         "mainEntity": {"@id": founder_id(root)}},
        founder(root),
        {"@type": "Organization", "@id": organization_id(root), "name": "Solwise", "url": root + "/"},
    ]}


def home_graph(root: str) -> dict[str, Any]:
    """2026-12-09: the homepage names the site and the company (same @id as the About page, so search engines join them)."""
    return {"@context": "https://schema.org", "@graph": [
        {"@type": "WebSite", "@id": root + "/#website", "url": root + "/", "name": "Solwise",
         "publisher": {"@id": organization_id(root)}},
        organization(root),
        {"@type": "Person", "@id": founder_id(root), "name": FOUNDER_NAME, "jobTitle": "Founder & CEO",
         "url": root + "/about/adrian-jorge", "sameAs": [FOUNDER_LINKEDIN]},
    ]}
