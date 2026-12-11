"""The Help page (FAQ and word guide) and Sol, the helper character: routes.

The page and the search are public and use only the fixed guide: nothing is sent anywhere. Sol's AI answers live in
``web/sol_routes.py``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import g, jsonify, make_response, render_template, request

from gambit.insights.help_content import FAQ, GROUPS, find

SOL_STARTERS = ("How does Solwise find leads?", "What plans are there and what do they cost?", "What are AI agents?",
                "How do I upload a file?")   # 2026-12-11: the whole product


def register_help_routes(app: Any, *, auth_on: Callable[[], bool], ensure_csrf: Callable[[], str]) -> None:
    @app.get("/help", endpoint="help_page")
    def help_page() -> Any:
        ensure_csrf()
        groups: dict[str, list[dict[str, str]]] = {}
        for entry in FAQ:
            groups.setdefault(entry["group"], []).append(entry)
        html = render_template("help.html", page="help", faq_groups=groups, word_groups=GROUPS, starters=SOL_STARTERS)
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/help/search", endpoint="help_search")
    def help_search() -> Any:
        """Sol's free answers: the best guide entries for a question. Fixed text only; nothing is sent anywhere."""
        question = request.args.get("q", "")[:300]
        found = find(question, limit=3)
        response = jsonify({"matches": [{"id": e["id"], "q": e["q"], "a": e["a"]} for e in found], "ai": bool(auth_on() and g.get("user") is not None)})
        response.headers["Cache-Control"] = "no-store"
        return response
