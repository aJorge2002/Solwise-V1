"""Generated files, every figure recounted without Solwise's own arithmetic (tests/analytics_oracle.py): a fixed sample in the
suite. The long run is ``python scripts/accuracy_oracle.py``."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from analytics_oracle import FAMILIES, Checks, half_even, pct, run
from fractions import Fraction

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from accuracy_oracle import at_least  # noqa: E402


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_every_figure_agrees_with_an_independent_recount(family):
    checks = run(20261222, 25, (family,))
    assert sum(checks.total.values()) >= 50
    assert not checks.wrong, "\n".join(f"{f} / {g}: expected {e[:200]}, got {o[:200]}\n{s[:900]}" for f, g, e, o, s in checks.wrong[:3])


def test_the_oracle_itself_rounds_half_even_and_reports_what_differs():
    assert [str(half_even(Fraction(n, 200), 2)) for n in (1, 3, -1, -3)] == ["0.00", "0.02", "0.00", "-0.02"]
    assert pct(Fraction(1506504, 10_000_000)) == "15.07%"
    checks = Checks()
    checks.same("x", "y", 1, 2)
    assert checks.wrong and checks.total["x"] == 1


def test_the_claimed_rate_is_the_exact_binomial_bound():
    assert at_least(29_957, 29_957) == pytest.approx(0.9999, abs=1e-6)       # no error in 29,957: 99.99%
    assert at_least(99, 100) == pytest.approx(0.95344, abs=1e-4)              # one error in 100
