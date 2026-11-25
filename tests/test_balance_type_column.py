"""A balance sheet that labels each account (Asset, Liability, Equity) and has no section headings should not be asked 12 times
which part each account belongs to: the Type column, the subtotal rows and plain account names settle it, and every placement
that came from a name is said to the owner and checked against the sheet's own totals."""
from pathlib import Path

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.balance.model import BalanceOptions

MESSY = (Path(__file__).parent / "fixtures" / "harbor" / "Solwise_02_Messy_Balance_Sheet.csv").read_bytes()


def ready():
    return analyze_balance_sheet(MESSY, BalanceOptions(unit_scale=1))


def test_the_units_the_file_never_states_are_an_assumption_not_a_question():
    first = analyze_balance_sheet(MESSY)
    assert [q.id for q in first.questions] == []
    assert [a.id for a in first.assumptions] == ["units"]


def test_with_the_units_answered_the_sheet_is_read_at_three_dates_and_balances():
    result = ready()
    assert result.status == "ready" and [d.as_at for d in result.dates] == ["2026-01-31", "2026-02-28", "2026-03-31"]
    view = to_dict(result)
    assert all(d["balance_check"] == "balanced" for d in view["dates"])


def test_every_account_lands_in_the_part_a_reader_would_put_it():
    from gambit.balance.reader import read_statement
    statement = read_statement(MESSY, BalanceOptions(unit_scale=1))
    placed = {line.label: line.section for line in statement.lines if line.role == "detail"}
    assert placed["Cash and Bank"] == "current_asset" and placed["Prepaid expenses"] == "current_asset"
    assert placed["Equipment at cost"] == "non_current_asset" and placed["Accumulated depreciation"] == "non_current_asset"
    assert placed["Accounts payable"] == "current_liability" and placed["Sales tax payable"] == "current_liability"
    assert placed["Long-term loan"] == "non_current_liability"
    assert placed["Owner capital"] == "equity" and placed["Retained earnings"] == "equity"


def test_the_owner_is_told_which_placements_came_from_names_and_the_sheets_own_totals():
    codes = [i.code for i in analyze_balance_sheet(MESSY, BalanceOptions(unit_scale=1)).issues]
    assert "SECTIONS_FROM_TYPE_AND_NAMES" in codes


def test_an_account_with_a_name_nobody_could_place_is_still_asked_not_guessed():
    data = MESSY.replace(b"Sales tax payable", b"Zorblax holdings")
    result = analyze_balance_sheet(data, BalanceOptions(unit_scale=1))
    assert [q.id for q in result.questions if q.id.startswith("section:")] == ["section:15"]
