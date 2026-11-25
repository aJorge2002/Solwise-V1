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


GB_WIDTH, GB_HEIGHT = 640, 260
GB_LEFT, GB_RIGHT, GB_TOP, GB_BOTTOM = 56, 12, 24, 40


def _nice_step(span: float) -> float:
    raw = span / 4 or 1.0
    power = 10 ** len(str(int(raw))) / 10 if raw >= 1 else 1.0
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * power:
            return m * power
    return 10 * power


def _short(value: float) -> str:
    sign = "-" if value < 0 else ""
    v = abs(value)
    if v >= 1_000_000:
        return f"{sign}{v / 1_000_000:g}M"
    if v >= 1_000:
        return f"{sign}{v / 1_000:g}K"
    return f"{sign}{v:g}"


def grouped_bar_chart(categories: Sequence[str], series: Sequence[tuple[str, Sequence[Decimal | None]]], *, title: str,
                      value_text, chart_id: str = "ov-chart-title", labels: bool = True) -> Markup:
    """Bars side by side (never stacked) for each category: one bar per series, a zero line, a value axis with round ticks,
    and a <title> on every bar. A missing value draws no bar (it is not zero). ``value_text`` formats a Decimal for display."""
    values = [float(v) for _, vals in series for v in vals if v is not None]
    if not categories or not values:
        return Markup("")
    low, high = min(0.0, min(values)), max(0.0, max(values))
    step = _nice_step(high - low)
    top = step * (int(high / step) + (1 if high % step else 0)) if high > 0 else 0.0
    bottom = -step * (int(-low / step) + (1 if (-low) % step else 0)) if low < 0 else 0.0
    span = (top - bottom) or 1.0
    plot_w, plot_h = GB_WIDTH - GB_LEFT - GB_RIGHT, GB_HEIGHT - GB_TOP - GB_BOTTOM

    def y(v: float) -> float:
        return GB_TOP + plot_h * (top - v) / span

    parts = [f'<svg class="chart chart-bars" viewBox="0 0 {GB_WIDTH} {GB_HEIGHT}" role="img" aria-labelledby="{escape(chart_id)}">',
             f'<title id="{escape(chart_id)}">{escape(title)}</title>']
    tick = bottom
    while tick <= top + step / 1000:
        parts.append(f'<line class="chart-grid" x1="{GB_LEFT}" x2="{GB_WIDTH - GB_RIGHT}" y1="{y(tick):.1f}" y2="{y(tick):.1f}"/>'
                     f'<text class="chart-axis" x="{GB_LEFT - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">{escape(_short(tick))}</text>')
        tick += step
    parts.append(f'<line class="chart-zero" x1="{GB_LEFT}" x2="{GB_WIDTH - GB_RIGHT}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>')
    group_w = plot_w / len(categories)
    bar_w = min(56.0, group_w * 0.7 / len(series))
    for i, category in enumerate(categories):
        start = GB_LEFT + i * group_w + (group_w - bar_w * len(series)) / 2
        for s, (name, vals) in enumerate(series):
            v = vals[i]
            if v is None:
                continue
            fv = float(v)
            x = start + s * bar_w
            y0, y1 = sorted((y(0), y(fv)))
            text = escape(value_text(v))
            parts.append(f'<rect class="chart-bar chart-bar-{s + 1}" x="{x + 2:.1f}" y="{y0:.1f}" width="{bar_w - 4:.1f}" '
                         f'height="{max(y1 - y0, 1):.1f}" rx="3"><title>{escape(name)}, {escape(category)}: {text}</title></rect>')
            if labels and len(categories) <= 6:
                ly = (y0 - 6) if fv >= 0 else (y1 + 14)
                parts.append(f'<text class="chart-value" x="{x + bar_w / 2:.1f}" y="{ly:.1f}" text-anchor="middle">{text}</text>')
        parts.append(f'<text class="chart-axis" x="{GB_LEFT + i * group_w + group_w / 2:.1f}" y="{GB_HEIGHT - 14}" '
                     f'text-anchor="middle">{escape(category)}</text>')
    parts.append("</svg>")
    return Markup("".join(parts))
