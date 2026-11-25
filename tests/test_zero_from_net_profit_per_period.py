"""Step 17 (2026-10-14): the file's own printed net profit proves that a category it never lists is zero in a period when that
period's net profit equals revenue minus refunds plus other income minus every listed cost. Until now this applied only if EVERY
period proved it; one period that did not (an incomplete month) left all periods unknown. It now applies to the periods that
prove it, and the question is asked only for the rest. Owner live test: April to July proved, August had a mistyped subtotal and
September a blank, so no month had a net profit. Synthetic fixture."""
from decimal import Decimal

from gambit.books.report import analyze_csv
from gambit.books_import.importer import ImportOptions, import_statement

HEAD = "Account,Apr 2026,May 2026,Jun 2026\n"


def sheet(profit="Net profit,700,800,900\n", rent="Rent,200,200,200\n"):
    return (HEAD + "Sales,1000,1100,1200\nCost of goods sold,100,100,100\n" + rent + "Interest expense,0,0,0\n" + profit).encode()


def read(data, **o):
    return import_statement(data, ImportOptions(unit_scale=1, currency="USD", calendar_periods=True, **o))


def net(result):
    metrics = analyze_csv(result.canonical_csv).metrics
    return [None if m.value is None else Decimal(m.value.minor) / 100
            for m in sorted((m for m in metrics if m.formula_id.startswith("net_profit.") and m.metric_id.count(":") == 1),
                            key=lambda m: m.metric_id)]


def questions(result):
    return {c.id: c for c in result.clarifications if c.kind == "missing_category"}


def test_every_period_proving_it_still_needs_no_question():
    result = read(sheet())
    assert not [q for q in questions(result) if "other_income" in q] and net(result) == [Decimal("700"), Decimal("800"), Decimal("900")]


def test_a_period_that_contradicts_the_printed_profit_keeps_the_earlier_rule_nothing_is_proved_anywhere():
    """June's printed profit (950) does not equal revenue minus costs (900): the file contradicts itself, so (owner, 2026-10-12)
    it proves nothing and every month is asked about."""
    result = read(sheet(profit="Net profit,700,800,950\n"))
    assert net(result) == [None, None, None] and not any(i.code == "ZERO_FROM_NET_PROFIT" for i in result.issues)
    asked = questions(result)["missing:other_income"].question
    assert all(month in asked for month in ("2026-04", "2026-05", "2026-06"))


def test_periods_that_prove_it_get_a_net_profit_when_another_period_is_merely_unprovable():
    result = read(sheet(profit="Net profit,700,800,\n"))          # June has no printed profit: unprovable, not contradictory
    values = net(result)
    assert values[:2] == [Decimal("700"), Decimal("800")] and values[2] is None
    asked = questions(result)["missing:other_income"].question
    assert "2026-06" in asked and "2026-04" not in asked and "2026-05" not in asked
    assert any(i.code == "ZERO_FROM_NET_PROFIT" and "periods where it does" in i.message for i in result.issues)


def test_a_period_with_no_printed_profit_is_never_assumed():
    result = read(sheet(profit="Net profit,700,800,\n"))
    assert net(result)[2] is None and "2026-06" in questions(result)["missing:other_income"].question


def test_declaring_zero_for_the_rest_completes_the_report():
    result = read(sheet(profit="Net profit,700,800,\n"), declared_zero_categories=frozenset({"other_income"}))
    assert net(result)[:2] == [Decimal("700"), Decimal("800")]


def test_no_period_proving_it_asks_for_all_of_them_as_before():
    result = read(sheet(profit="Net profit,1,2,3\n"))
    asked = questions(result)["missing:other_income"].question
    assert all(month in asked for month in ("2026-04", "2026-05", "2026-06")) and net(result) == [None, None, None]
