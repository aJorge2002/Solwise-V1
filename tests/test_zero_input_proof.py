"""Zero-input Task 4: the file's own arithmetic decides which matching is used."""
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType as M

from gambit.sales_import import Field as F, SalesKind, SalesOptions
from gambit.sales_import.ai_suggest import Suggestion
from gambit.sales_import.proof import Candidate, net_reconciles, prove
from gambit.sales_import.reader import import_sales

OPTS = SalesOptions(kind=SalesKind.DETAIL, today=date(2026, 10, 15), placeholders=frozenset())
HEAD = b"Date,Item,Qty,Price,Gross,Disc,Refund,Net,Other\r\n"
ROWS = b"".join(f"2026-01-0{d},Tote,2,10.00,20.00,2.00,0.00,18.00,{d}.00\r\n".encode() for d in range(1, 6))
DATA = HEAD + ROWS


def cand(source, cols):
    return Candidate(source, Suggestion(1, frozenset(), M(cols), None, False))


GOOD = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.GROSS_AMOUNT, 5: F.DISCOUNT, 6: F.REFUND_AMOUNT, 7: F.AMOUNT}


def test_a_matching_that_reconciles_is_proved():
    out = prove(DATA, OPTS, [cand("headings", GOOD)])
    assert out.status == "proved" and out.result.counts.net_sales == Decimal("90.00")


def test_a_matching_with_the_wrong_amount_column_fails_the_proof():
    wrong = {**GOOD, 7: None, 8: F.AMOUNT}
    wrong = {k: v for k, v in wrong.items() if v is not None}
    out = prove(DATA, OPTS, [cand("ai", wrong)])
    assert out.status == "none"


def test_the_proved_candidate_wins_over_an_unproved_one():
    wrong = {k: v for k, v in {**GOOD, 7: None, 8: F.AMOUNT}.items() if v is not None}
    out = prove(DATA, OPTS, [cand("headings", wrong), cand("ai", GOOD)])
    assert out.status == "proved" and out.chosen.source == "ai"


def test_a_proved_candidate_beats_a_disagreeing_unchecked_one_and_the_rival_is_listed():
    # b has no applicable check, so only a is proved; b disagrees (52.00 vs 50.00) and is listed as a rival, not picked.
    data = b"Date,Item,Qty,Price,Line A,Line B\r\n" + b"".join(
        f"2026-01-0{d},Tote,1,10.00,10.00,10.00\r\n".encode() for d in range(1, 5)) + b"2026-01-09,Tote,1,10.00,10.00,12.00\r\n"
    a = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.AMOUNT}
    b = {0: F.SALE_DATE, 1: F.ITEM, 5: F.AMOUNT}
    out = prove(data, OPTS, [cand("headings", a), cand("ai", b)])
    assert out.status == "proved" and out.chosen.source == "headings"
    assert [(c.source, n) for c, n in out.rivals] == [("ai", Decimal("52.00"))]


def test_two_proved_candidates_with_different_net_sales_are_a_doubt():
    a = GOOD                                                                        # net 90.00, reconciles
    b = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.AMOUNT}    # gross as amount: qty x price holds, net 100.00
    out = prove(DATA, OPTS, [cand("headings", a), cand("ai", b)])
    assert out.status == "doubt"
    assert {c.source: n for c, n in out.rivals} == {"headings": Decimal("90.00"), "ai": Decimal("100.00")}


def test_two_proved_candidates_with_the_same_net_sales_take_the_first():
    out = prove(DATA, OPTS, [cand("layout", GOOD), cand("ai", dict(GOOD))])
    assert out.status == "proved" and out.chosen.source == "layout"


def test_two_unchecked_candidates_that_disagree_are_a_doubt():
    data = b"Date,Item,A,B\r\n" + b"".join(f"2026-01-0{d},Tote,{d}.00,{d + 1}.00\r\n".encode() for d in range(1, 5))
    out = prove(data, OPTS, [cand("headings", {0: F.SALE_DATE, 1: F.ITEM, 2: F.AMOUNT}),
                             cand("ai", {0: F.SALE_DATE, 1: F.ITEM, 3: F.AMOUNT})])
    assert out.status == "doubt" and len(out.rivals) == 2


def test_net_reconciles_reports_the_bad_row_by_its_source_row():
    bad = HEAD + b"".join(
        f"2026-01-0{d},Tote,2,10.00,20.00,2.00,0.00,{25 if d == 3 else 18}.00,{d}.00\r\n".encode() for d in range(1, 6))
    result = import_sales(bad, replace(OPTS, columns=M(GOOD), header_row=1))
    check = net_reconciles(bad, result)
    assert check is not None and not check.passed
    assert check.rows == (4,)                      # header is record 1, the third data row is record 4
    assert 4 in result.accepted_source_rows        # the same numbering the reader uses


def test_net_reconciles_does_not_apply_below_three_rows():
    two = HEAD + b"".join(ROWS.splitlines(keepends=True)[:2])
    result = import_sales(two, replace(OPTS, columns=M(GOOD), header_row=1))
    assert net_reconciles(two, result) is None


def test_a_single_column_file_with_no_check_is_assumed():
    data = b"Date,Item,Amount\r\n" + b"".join(f"2026-01-0{d},Tote,{d}.00\r\n".encode() for d in range(1, 5))
    out = prove(data, OPTS, [cand("headings", {0: F.SALE_DATE, 1: F.ITEM, 2: F.AMOUNT})])
    assert out.status == "assumed"


def test_one_failing_check_is_enough_to_reject():
    bad = DATA.replace(b"2026-01-03,Tote,2,10.00,20.00,2.00,0.00,18.00", b"2026-01-03,Tote,2,10.00,20.00,2.00,0.00,25.00")
    assert prove(bad, OPTS, [cand("headings", GOOD)]).status == "none"


def test_no_candidates_is_none():
    assert prove(DATA, OPTS, []).status == "none"


def test_one_passing_check_does_not_outweigh_a_failing_one():
    # quantity x price = amount holds on every row, but gross - discount - refund = amount fails on every row
    data = b"Date,Item,Qty,Price,Gross,Amount\r\n" + b"".join(
        f"2026-01-0{d},Tote,2,10.00,25.00,20.00\r\n".encode() for d in range(1, 6))
    cols = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.GROSS_AMOUNT, 5: F.AMOUNT}
    assert prove(data, OPTS, [cand("headings", cols)]).status == "none"


QPA = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.AMOUNT}


def test_a_check_on_two_rows_is_not_a_proof():
    data = b"Date,Item,Qty,Price,Amount\r\n" + b"".join(
        f"2026-01-0{d},Tote,{q},10.00,{q * 10}.00\r\n".encode() for d, q in ((1, 2), (2, 3))) + b"".join(
        f"2026-01-0{d},Tote,,,5.00\r\n".encode() for d in (3, 4))
    out = prove(data, OPTS, [cand("headings", QPA)])
    assert out.status == "assumed"       # quantity x price holds on only 2 rows: not evidence, so no check applies


def test_one_mismatched_row_in_many_fails_the_proof():
    rows = [f"2026-01-{d:02d},Tote,2,10.00,{'21.00' if d == 9 else '20.00'}\r\n" for d in range(1, 26)]
    data = b"Date,Item,Qty,Price,Amount\r\n" + "".join(rows).encode()
    assert prove(data, OPTS, [cand("headings", QPA)]).status == "none"


def test_prepare_lets_a_candidate_be_read_with_defaults_applied():
    data = b"Date,Item,Qty,Price,Amount\r\n" + b"".join(
        f"{a:02d}/{a + 1:02d}/2026,Tote,2,10.00,20.00\r\n".encode() for a in (1, 3, 5, 7, 9))   # every date ambiguous
    assert prove(data, OPTS, [cand("headings", QPA)]).status == "none"
    seen = []

    def prepare(raw, options, result):
        seen.append(result)
        return replace(options, date_order="MDY")

    out = prove(data, OPTS, [cand("headings", QPA)], prepare)
    assert out.status == "proved" and len(out.result.lines) == 5 and len(seen) == 1


def test_a_refund_basis_proved_on_one_refund_row_does_not_apply():
    from gambit.sales_import.proof import arithmetic_checks
    data = (b"Date,Item,Gross,Disc,Refund,Net\r\n2026-01-01,Tote,20.00,0.00,5.00,15.00\r\n2026-01-02,Tote,30.00,0.00,0.00,30.00\r\n"
            b"2026-01-03,Tote,,,,12.00\r\n2026-01-04,Tote,,,,13.00\r\n")
    cols = {0: F.SALE_DATE, 1: F.ITEM, 2: F.GROSS_AMOUNT, 3: F.DISCOUNT, 4: F.REFUND_AMOUNT, 5: F.AMOUNT}
    result = import_sales(data, replace(OPTS, columns=M(cols), header_row=1))
    assert "refund_basis" in [c.name for c in result.checks]       # the reader reports it on one refund row
    assert [c.name for c in arithmetic_checks(data, result)] == []           # the proof does not count it
