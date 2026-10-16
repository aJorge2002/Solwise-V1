"""The inline-SVG line chart: accessible, safe, and never divides by zero."""

from __future__ import annotations

from decimal import Decimal

from gambit.web.charts import line_chart


def points(*values, label="Aug"):
    return [(f"{label} {i}", Decimal(v), f"${v}") for i, v in enumerate(values)]


def test_fewer_than_two_points_draw_nothing():
    assert str(line_chart([], title="t")) == "" and str(line_chart(points(5), title="t")) == ""


def test_a_chart_has_a_text_alternative_a_line_and_a_dot_per_point():
    svg = str(line_chart(points(10, 20, 15), title="Net revenue by period"))
    assert svg.startswith("<svg") and 'role="img"' in svg and "<title" in svg and "Net revenue by period" in svg
    assert svg.count("<circle") == 3 and "<polyline" in svg


def test_a_flat_series_does_not_divide_by_zero():
    assert "<polyline" in str(line_chart(points(7, 7, 7), title="flat"))


def test_labels_are_escaped():
    svg = str(line_chart([("<script>x</script>", Decimal(1), "$1"), ("b", Decimal(2), "$2")], title="<b>"))
    assert "<script>" not in svg and "&lt;script&gt;" in svg and "<b>" not in svg


def test_a_flat_series_is_drawn_mid_height_not_on_the_bottom_edge():
    from decimal import Decimal
    from gambit.web.charts import HEIGHT, line_chart
    svg = str(line_chart([("A", Decimal(5), "5"), ("B", Decimal(5), "5")], title="t"))
    assert f'cy="{HEIGHT - 36}.0"' not in svg and 'cy="75.0"' in svg
