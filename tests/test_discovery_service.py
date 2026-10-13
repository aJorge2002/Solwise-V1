"""Discovery-to-ingestion integration tests. Mocked API data, temporary databases, no network."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from gambit.db.connection import connect, init_db
from gambit.discovery import overpass, service

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "overpass" / "cafes.json"
TABLES = ("businesses", "business_identifiers", "import_observations", "import_review_items")


def fixture_elements():
    return copy.deepcopy(json.loads(FIXTURE.read_text(encoding="utf-8"))["elements"])


def serving(elements):
    """A stand-in for the live API call."""
    return lambda category, area: elements


def search(db, elements, mode="live", category="cafe"):
    return service.run_discovery(
        db, mode=mode, category_key=category, area_key="san-luis-obispo", fetch=serving(elements)
    )


def count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path / "discovery-test.db")
    init_db(conn)
    yield conn
    conn.close()


def test_first_search_saves_businesses_through_ingestion_and_reads_them_back(db):
    run = search(db, fixture_elements())
    assert (run.returned, run.skipped, run.new, run.known, run.needs_review, run.not_saved) == (4, 1, 4, 0, 0, 0)
    assert run.report["reconciles"] and run.report["inserted"] == 4

    assert count(db, "businesses") == 4
    assert [row.status for row in run.rows] == ["new"] * 4
    # With no distance to go by, results are in a fixed alphabetical order, not the order the provider sent them.
    assert [row.name for row in run.rows] == [
        "Test Café Alpha", "Test Café Beta", "Test Café Delta", "Test Café Gamma",
    ]
    assert all(row.business_id and row.provider == "openstreetmap" for row in run.rows)

    identifiers = db.execute("SELECT provider, external_id FROM business_identifiers ORDER BY external_id").fetchall()
    assert [tuple(row) for row in identifiers] == [
        ("openstreetmap", "node/9000001"),
        ("openstreetmap", "node/9000002"),
        ("openstreetmap", "node/9000004"),
        ("openstreetmap", "way/9000003"),
    ]
    raw = json.loads(db.execute(
        "SELECT raw_json FROM import_observations WHERE external_id = 'node/9000001'"
    ).fetchone()[0])
    assert raw["attribution"] == "© OpenStreetMap contributors" and raw["license"] == "ODbL-1.0"
    assert raw["source_url"] == "https://www.openstreetmap.org/node/9000001"


def test_rows_show_what_sqlite_holds(db):
    run = search(db, fixture_elements())
    alpha, beta, _delta, gamma = run.rows  # alphabetical: Alpha, Beta, Delta, Gamma
    assert alpha.industry == "Café" and alpha.location == "100 Example Street, Testville, ZZ 00000"
    assert alpha.domain == "www.testcafealpha.example"
    assert alpha.website_url == "https://www.testcafealpha.example/menu"
    assert (alpha.lat, alpha.lon) == (35.2801, -120.6601)
    assert beta.location is None and beta.website_url is None  # never invented
    assert gamma.website_url == "https://testgamma.example"  # scheme added only to make a link

    assert service.overview(db) == {"total": 4, "with_website": 2, "pending_review": 0}
    saved = service.saved_businesses(db)
    assert len(saved) == 4 and {row.name for row in saved} == {row.name for row in run.rows}


def test_repeating_a_search_creates_no_duplicates(db):
    search(db, fixture_elements())
    before = {table: count(db, table) for table in TABLES}
    again = search(db, fixture_elements())
    assert (again.new, again.known, again.needs_review) == (0, 4, 0)
    assert [row.status for row in again.rows] == ["known"] * 4
    assert {table: count(db, table) for table in TABLES} == before


def test_changed_provider_data_is_kept_for_review_and_the_saved_record_is_preserved(db):
    search(db, fixture_elements())
    changed = fixture_elements()
    changed[0]["tags"]["addr:street"] = "Renamed Boulevard"
    run = search(db, changed)

    assert (run.new, run.known, run.needs_review) == (0, 4, 1)
    alpha = run.rows[0]
    assert alpha.status == "known_changed"
    assert alpha.location == "100 Example Street, Testville, ZZ 00000"  # saved value kept
    item = db.execute("SELECT field, existing_value, incoming_value, status FROM import_review_items").fetchone()
    assert tuple(item) == (
        "location", "100 Example Street, Testville, ZZ 00000",
        "100 Renamed Boulevard, Testville, ZZ 00000", "pending_review",
    )
    assert count(db, "businesses") == 4

    repeat = search(db, changed)  # the same change again must not open a second case
    assert repeat.rows[0].status == "known" and count(db, "import_review_items") == 1


def test_businesses_sharing_a_website_are_flagged_not_merged(db):
    search(db, fixture_elements())
    elements = fixture_elements()
    elements.append({
        "type": "node", "id": 9000006, "lat": 35.29, "lon": -120.67,
        "tags": {"amenity": "cafe", "name": "Alpha Annex", "website": "https://www.testcafealpha.example/"},
    })
    run = search(db, elements)
    annex = next(row for row in run.rows if row.name == "Alpha Annex")
    assert annex.status == "new" and annex.possible_duplicate
    assert count(db, "businesses") == 5
    assert run.needs_review == 1


def test_a_failed_search_changes_nothing(db):
    def failing(category, area):
        raise overpass.DiscoveryError("unreachable", "Gambit could not reach the Overpass service.")

    with pytest.raises(overpass.DiscoveryError):
        service.run_discovery(db, mode="live", category_key="cafe", area_key="san-luis-obispo", fetch=failing)
    assert all(count(db, table) == 0 for table in TABLES)


def test_unapproved_choices_are_rejected_before_any_request(db):
    def must_not_run(category, area):
        raise AssertionError("the network would have been used")

    for kwargs in (
        {"mode": "live", "category_key": "bakery", "area_key": "san-luis-obispo"},
        {"mode": "live", "category_key": "cafe", "area_key": "elsewhere"},
        {"mode": "other", "category_key": "cafe", "area_key": "san-luis-obispo"},
    ):
        with pytest.raises(ValueError):
            service.run_discovery(db, fetch=must_not_run, **kwargs)


def test_demo_mode_uses_fictional_data_and_never_the_network(db):
    def must_not_run(category, area):
        raise AssertionError("demo mode must not use the network")

    run = service.run_discovery(
        db, mode="demo", category_key="fitness", area_key="san-luis-obispo", fetch=must_not_run
    )
    assert (run.returned, run.new) == (10, 10) and run.provider == "gambit_demo"
    assert all(row.is_demo and row.name.endswith("(demo)") for row in run.rows)
    assert all(row.domain.endswith(".example") for row in run.rows if row.domain)
    assert all(row.source_label == "Demo (fictional)" for row in run.rows)

    again = service.run_discovery(
        db, mode="demo", category_key="fitness", area_key="san-luis-obispo", fetch=must_not_run
    )
    assert (again.new, again.known) == (0, 10) and count(db, "businesses") == 10


def test_saved_business_filters_and_industry_menu_come_from_the_database(db):
    assert service.industries(db) == [] and service.saved_businesses(db) == []
    search(db, fixture_elements())
    names = lambda **kw: sorted(row.name for row in service.saved_businesses(db, **kw))  # noqa: E731

    assert service.industries(db) == ["Café"]
    assert names(query="alpha") == ["Test Café Alpha"]
    assert names(query="%") == []  # a typed wildcard is searched for literally
    assert names(query="_") == []
    assert names(with_website=True) == ["Test Café Alpha", "Test Café Gamma"]
    assert names(industry="Fitness facility") == []
    assert names(industry="Café", with_website=True, query="test") == ["Test Café Alpha", "Test Café Gamma"]
    assert len(service.saved_businesses(db, limit=2)) == 2
