"""Fictional records for demo mode, so the app can be shown without internet access.

Every name carries "(demo)", every website ends in .example and every record uses its own
provider, so demo data can never be mistaken for a real business. Demo mode also uses a
separate database file, so these rows never mix with real saved businesses.
"""

from __future__ import annotations

from typing import Any

from .overpass import Category

DEMO_PROVIDER = "gambit_demo"
DEMO_NOTICE = "Fictional sample data created by Solwise. These are not real businesses."

# (name, has a website, has an address)
_FICTIONAL = {
    "cafe": [
        ("Daybreak Café", True, True),
        ("Harbor Roasters", True, True),
        ("Corner Crumb", False, True),
        ("Little Lantern Café", True, False),
        ("Oak & Steam", True, True),
        ("Maple Street Coffee", False, True),
        ("Sunrise Grounds", True, True),
        ("Quiet Cup", False, False),
        ("Copper Kettle Café", True, True),
        ("Pebble Brews", True, True),
    ],
    "fitness": [
        ("Summit Strength", True, True),
        ("Harbor Yoga Loft", True, True),
        ("Iron Orchard Gym", False, True),
        ("Ridgeline Fitness", True, False),
        ("Evergreen Pilates", True, True),
        ("Basecamp Boxing", False, True),
        ("Tidewater Training", True, True),
        ("Open Door Wellness", False, False),
        ("Pulse Cycle Studio", True, True),
        ("Anchor CrossFit", True, True),
    ],
    "restaurant": [
        ("Lantern & Larder", True, True),
        ("The Copper Spoon", True, True),
        ("Harbor Table", False, True),
        ("Maple & Main Kitchen", True, False),
        ("Olive Branch Bistro", True, True),
        ("Sunset Taqueria", False, True),
        ("Cedar Fork Grill", True, True),
        ("The Daily Plate", False, False),
        ("Riverstone Diner", True, True),
        ("Golden Fig Eatery", True, True),
    ],
    "retail": [
        ("Willow & Pine Goods", True, True),
        ("Harbor General Store", True, True),
        ("The Tidy Shelf", False, True),
        ("Maple Street Market", True, False),
        ("Everyday Threads", True, True),
        ("Corner Pantry", False, True),
        ("Lark Gift Shop", True, True),
        ("Open Basket Grocers", False, False),
        ("Northside Supply Co.", True, True),
        ("Clover & Co.", True, True),
    ],
    "beauty": [
        ("Luster Hair Studio", True, True),
        ("Harbor Beauty Bar", True, True),
        ("The Trim Room", False, True),
        ("Serene Day Spa", True, False),
        ("Petal & Polish", True, True),
        ("Cedar Barbers", False, True),
        ("Glow Skincare Studio", True, True),
        ("Still Water Spa", False, False),
        ("Ember Salon", True, True),
        ("Rosewood Grooming", True, True),
    ],
}


def demo_records(category: Category) -> list[dict[str, Any]]:
    """Ten fictional ingestion records for the chosen category, or none for a category the sample data does not cover
    (the service categories): sample mode never invents trades."""
    records = []
    for number, (name, has_website, has_address) in enumerate(_FICTIONAL.get(category.key, ()), start=1):
        record: dict[str, Any] = {
            "external_id": f"demo/{category.key}-{number:02d}",
            "name": f"{name} (demo)",
            "industry": category.industry,
            "attribution": DEMO_NOTICE,
            "license": "none (fictional)",
        }
        if has_website:
            domain = f"demo-{category.key}-{number:02d}.example"
            record["primary_domain"] = domain
            record["website"] = f"https://{domain}"
        if has_address:
            record["location"] = f"{100 + number} Example Street, Demoville"
        records.append(record)
    return records
