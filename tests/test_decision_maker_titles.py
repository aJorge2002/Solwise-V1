from gambit.outreach.qualify import _name_title


def test_more_decision_maker_forms():
    assert _name_title("Maria Lopez - Owner") == ("Maria Lopez", "Owner")
    assert _name_title("Sam Reed | CEO") == ("Sam Reed", "CEO")
    assert _name_title("Ana Diaz (Head of Operations)") == ("Ana Diaz", "Head of Operations")
    assert _name_title("Facilities Director: Tom Hale") == ("Tom Hale", "Facilities Director")
    assert _name_title("Jo Park, Office Manager") == ("Jo Park", "Office Manager")
    assert _name_title("Call us today") == (None, None)
