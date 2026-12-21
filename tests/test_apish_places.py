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
