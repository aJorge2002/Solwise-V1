"""M6 Task 2: contact details are recognised so they are never stored or offered (spec section 3.2)."""
import pytest

from gambit.sales_import.contacts import contact_columns, is_contact_heading, looks_like_contact


@pytest.mark.parametrize("heading", ["Email", "Customer E-mail", "Phone", "Mobile Number", "Telephone",
                                     "Billing Address", "Street", "ZIP", "Postal Code", "Postcode",
                                     "Card Number", "Card Last 4", "Last 4", "PAN Suffix"])
def test_contact_headings(heading):
    assert is_contact_heading(heading)


@pytest.mark.parametrize("heading", ["Gift Card Sales", "Card", "Card Brand", "Customer Name", "Net Sales",
                                     "Location", "Dining Option", "Panini Sales"])
def test_headings_that_are_not_contact(heading):
    assert not is_contact_heading(heading)


@pytest.mark.parametrize("value", ["jane@example.test", "(555) 010-0199", "+1 555 010 0199", "555.010.0199"])
def test_contact_values(value):
    assert looks_like_contact(value)


@pytest.mark.parametrize("value", ["Jane Doe", "Table 4", "12.50", "2024-03-01", "Order 1001", "555"])
def test_values_that_are_not_contact(value):
    assert not looks_like_contact(value)


def test_a_column_is_contact_by_heading_or_when_half_its_values_look_like_contacts():
    headings = ["Customer Name", "Notes", "Phone", "Net Sales"]
    rows = [["Jane Doe", "jane@example.test", "", "12.00"],
            ["Ann Lee", "ann@example.test", "", "8.00"],
            ["Bo Kim", "call back", "", "5.00"]]
    assert contact_columns(headings, rows) == (1, 2)
