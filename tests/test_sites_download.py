"""The bounded downloader emits records the existing index builder can consume."""
import importlib.util
from pathlib import Path
import json

import pytest


def test_batches_project_fields_and_feed_the_builder(tmp_path):
    pa = pytest.importorskip("pyarrow")
    import pyarrow.dataset as ds
    import pyarrow.parquet as pq
    from gambit.discovery.website_index import build, info
    script = Path(__file__).resolve().parents[1] / "scripts/download_sites.py"
    spec = importlib.util.spec_from_file_location("sites_download", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = [{"id": f"fictional-{i}", "names": {"primary": "Cedar Shop"},
             "websites": ["https://cedar.test"], "phones": ["+15035550123"],
             "addresses": [{"freeform": "120 Main St", "locality": "Portland", "postcode": "97214"}],
             "bbox": {"xmin": -122.6, "xmax": -122.6, "ymin": 45.5, "ymax": 45.5},
             "unused_large_column": "ignored" * 100} for i in range(1200)]
    source = tmp_path / "places.parquet"
    pq.write_table(pa.Table.from_pylist(rows), source)
    chunks = list(module.batches(ds.dataset(str(source)), ds.field("id") != "fictional-0"))
    assert sum(b.num_rows for b in chunks) == 1199
    assert max(b.num_rows for b in chunks) <= 512
    assert all("unused_large_column" not in b.schema.names for b in chunks)
    target = tmp_path / "sites.sqlite"
    count = build((json.dumps(row) for b in chunks for row in b.to_pylist()), target, meta={"release":"fixture"})
    assert count == 1199 and int(info(target)["row_count"]) == count
