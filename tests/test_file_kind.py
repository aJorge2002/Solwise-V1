"""2026-10-12: a file that is neither a profit and loss nor a sales export is refused in plain words that say what it
looks like, from its headings only (no file content is quoted)."""

import pytest

from gambit.web.file_kind import looks_like


@pytest.mark.parametrize("head, words", [
    (b"Scan Time,First Name,Last Name,Company,Job Title,Email,Phone,Country,Interest,Rating", "contacts or leads"),
    (b"Deal ID,Deal Name,Company,Contact Email,Deal Owner,Deal Stage,Amount,Close Date,Probability", "sales pipeline"),
    (b"Invoice No,Supplier,Inv Date,Due Date,Net,VAT,Gross,Currency,Status", "supplier bills"),
    (b"Title row\n\nSKU,Description,Bin Loc,Qty On Hand,Qty Allocated,Unit Cost,Reorder Pt", "stock report"),
    (b"TARGETS\n\nRep,Territory,Start date,Annual Target,Q1 Act,Comm rate,Comm earned", "targets or commission"),
])
def test_what_a_non_financial_file_looks_like(head, words):
    assert words in looks_like(head + b"\nx,y,z\n")


def test_a_statement_or_unknown_file_is_not_named():
    assert looks_like(b"Line item,2024,2025\nSales,1,2\n") is None
    assert looks_like(b"hello\nthis is not a statement\n") is None


import glob
import os

from gambit.web.file_kind import is_balance_sheet

_FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.mark.parametrize("path", sorted(glob.glob(os.path.join(_FIXTURES, "balance_sheet", "*.csv"))))
def test_a_balance_sheet_is_recognised_whatever_the_software_style(path):
    assert is_balance_sheet(open(path, "rb").read())


@pytest.mark.parametrize("path", sorted(glob.glob(os.path.join(_FIXTURES, "books", "owner", "*.csv"))))
def test_a_profit_and_loss_is_never_taken_for_a_balance_sheet(path):
    assert not is_balance_sheet(open(path, "rb").read())


def test_the_words_balance_sheet_alone_are_not_enough():
    assert not is_balance_sheet(b"Balance Sheet notes\nLine item,2024\nSales,1\n")
