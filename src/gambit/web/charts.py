"""A small inline-SVG line chart for the dashboard (spec section 4.4): no library, readable in light and dark, with a text
alternative; the same figures are also listed as a table by the template. Pixel positions are floats here (this is presentation,
not money); every displayed amount is the engine's own pre-formatted text."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from markupsafe import Markup, escape

WIDTH, HEIGHT = 600, 170
PAD_X, PAD_TOP, PAD_BOTTOM = 28, 16, 36


def line_chart(points: Sequence[tuple[str, Decimal, str]], *, title: str, chart_id: str = "chart-title") -> Markup:
    """``points`` are (label, value, value text). Fewer than two points draw nothing."""
    if len(points) < 2:
        return Markup("")
    values = [float(p[1]) for p in points]
    low, high = min(values), max(values)
    span = (high - low) or 1.0
    flat = high == low  # one repeated value: draw it mid-height, not on the bottom edge as if it were zero
    step = (WIDTH - 2 * PAD_X) / (len(points) - 1)

    def x(i: int) -> float:
        return PAD_X + i * step

    def y(v: float) -> float:
        return PAD_TOP + (HEIGHT - PAD_TOP - PAD_BOTTOM) * (0.5 if flat else 1 - (v - low) / span)

    coords = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
    dots = "".join(
        f'<circle class="chart-dot" cx="{x(i):.1f}" cy="{y(v):.1f}" r="4"><title>{escape(points[i][0])}: {escape(points[i][2])}</title></circle>'
        for i, v in enumerate(values))
    first, last = escape(points[0][0]), escape(points[-1][0])
    return Markup(
        f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="{escape(chart_id)}">'
        f'<title id="{escape(chart_id)}">{escape(title)}</title>'
        f'<polyline class="chart-line" points="{coords}" fill="none"/>{dots}'
        f'<text class="chart-axis" x="{PAD_X}" y="{HEIGHT - 10}" text-anchor="start">{first}</text>'
        f'<text class="chart-axis" x="{WIDTH - PAD_X}" y="{HEIGHT - 10}" text-anchor="end">{last}</text></svg>')
