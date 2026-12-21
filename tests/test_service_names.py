"""The services Solwise knows by name (2026-12-21): 1,700 more, each of which must lead to its own kind of buyer."""

from __future__ import annotations

import pytest

from gambit.outreach import buyer_recommend as rec


def test_there_are_at_least_a_thousand_more_service_names():
    words = [w for f in rec.families() for w in f.words]
    assert len(set(words)) >= 557 + 1000
    assert all(w == " ".join(w.split()).lower() for w in words)


def test_every_service_name_is_read_as_its_own_kind_of_service():
    wrong = []
    for f in rec.families():
        for w in f.words:
            found = rec.read_service(w)
            if f.key not in [x.key for x, _, how in found if how == "words"]:
                wrong.append((f.key, w, [x.key for x, _, _ in found]))
    assert not wrong


def test_every_service_name_gives_buyers_to_look_for():
    nothing = [w for f in rec.families() for w in f.words
               if not any(s.strength in ("strong", "related", "named") for s in rec.suggest("", w).items)]
    assert not nothing


@pytest.mark.parametrize("service,buyer", [
    ("CRM software", "marketing_agencies"), ("cold email outreach", "consultancies"), ("wholesale coffee", "cafes"),
    ("grease trap pumping", "restaurants"), ("forklift certification", "warehouses"), ("CNC machining", "manufacturers"),
    ("land surveying", "builders"), ("tenant screening", "property_managers"), ("salon supplies", "beauty_salons"),
    ("playground installation", "schools"), ("dental lab services", "dental_offices"), ("veterinary supplies", "veterinary_clinics"),
    ("prescription delivery", "pharmacies"), ("title search", "law_firms"), ("yoga classes", "fitness_studios"),
    ("commercial solar", "warehouses"), ("SBA loans", "restaurants"), ("dental billing", "dental_offices"),
])
def test_a_service_leads_to_the_buyers_a_person_would_name(service, buyer):
    assert buyer in [s.category for s in rec.suggest("", service).items[:6]]
