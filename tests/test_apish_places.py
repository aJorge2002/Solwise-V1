from types import SimpleNamespace

from gambit.outreach import apish_places


def test_only_short_opted_in_local_searches(tmp_path, monkeypatch):
    args = SimpleNamespace(count=3, anywhere=False, nationwide=False, exclude_orgs=(), plan=(),
                           buyer_kind="trades", cities=("Fresno",), zips=(), research_budget=0,
                           kind=SimpleNamespace(label="Plumbers"))
    monkeypatch.setattr(apish_places, "lookup", lambda key, query: [query])
    path = tmp_path / "quota.db"
    assert not apish_places.supplement(args, 0, "test", path)
    args.research_budget = 100
    assert not apish_places.supplement(args, 3, "test", path)
    assert apish_places.supplement(args, 1, "test", path) == ["Plumbers in Fresno"]


def test_business_profile_plan_searches_its_own_category(tmp_path, monkeypatch):
    from gambit.outreach.sources import Candidate
    args = SimpleNamespace(count=3, anywhere=False, nationwide=False, exclude_orgs=("Acme",), buyer_kind="profile",
                           cities=("Fresno",), zips=(), research_budget=100, kind=SimpleNamespace(label="x"),
                           plan=(("Fresno", (), ("dental office",)),))
    args.plan_for = lambda place: (((), ("dental office",)) if place == "Fresno" else ((), ()))
    seen = []
    monkeypatch.setattr(apish_places, "lookup", lambda key, query: seen.append(query) or [
        Candidate("Acme Dental", "https://a.example", "apish"), Candidate("Bright Smiles", "https://b.example", "apish")])
    found = apish_places.supplement(args, 0, "test", tmp_path / "q.db")
    assert seen == ["dental office in Fresno"]
    assert [c.name for c in found] == ["Bright Smiles"]
