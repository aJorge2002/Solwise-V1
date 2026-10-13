"""The Help page (FAQ and word guide) and Sol, the helper character: routes.

The page and the search are public and use only the fixed guide. The one AI question (``/help/ask``) needs a signed-in account, a
same-origin POST with the CSRF token, and an explicit press of "Ask the AI"; it costs one credit from the shared allowance."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import g, jsonify, make_response, render_template, request

from gambit.insights import help_bot
from gambit.insights.help_content import FAQ, GROUPS, find
from gambit.research import groq

SOL_STARTERS = ("What does Ready mean?", "How do I upload a file?", "What are the two checks?", "Is my data safe and private?")


def register_help_routes(app: Any, *, auth_on: Callable[[], bool], ensure_csrf: Callable[[], str], check_csrf: Callable[[], None],
                         require_same_origin: Callable[[], None], ledger: Callable[[], Any], client_factory: Callable[[], Any],
                         environ: Callable[[], Any], pricing: Any, limits: Any) -> None:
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

    @app.post("/help/ask", endpoint="help_ask")
    def help_ask() -> Any:
        """One metered AI question, only from the guide. Signed-in accounts only (the route is private)."""
        if not auth_on():
            return jsonify({"state": "unavailable", "text": help_bot.MESSAGES["unavailable"]}), 503
        require_same_origin()
        check_csrf()
        key = groq.api_key_from(environ())
        factory = client_factory()
        client = factory(key) if key and factory is not None else (groq.GroqClient(key) if key else None)
        answer = help_bot.ask(request.form.get("question", ""), owner_id=g.user.id, client=client, ledger=ledger(), pricing=pricing, limits=limits)
        response = jsonify({"state": answer.state, "text": answer.text})
        response.headers["Cache-Control"] = "no-store"
        return response
