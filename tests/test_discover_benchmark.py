"""The saved search questions (docs/research-science/benchmark.json) keep being read the way they were when they were judged."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gambit.opportunities import query

DATA = json.loads((Path(__file__).parents[1] / "docs" / "research-science" / "benchmark.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("q", [q for q in DATA["questions"] if q["text"]], ids=lambda q: q["id"])
def test_a_judged_question_is_still_read_the_same_way(q):
    got = query.read(q["text"], {"Boston", "San Diego"})
    want = q["reads"]
    assert list(got.about) == want.get("about", []) and {k: list(v) for k, v in got.filters.items()} == want.get("filters", {})
    assert (got.place, got.words, got.paid) == (want.get("place", ""), want.get("words", ""), want.get("paid", False))


def test_judgments_are_grades_for_known_questions():
    ids = {q["id"] for q in DATA["questions"]}
    assert set(DATA["judgments"]) <= ids and all(g in (0, 1, 2) for m in DATA["judgments"].values() for g in m.values())
