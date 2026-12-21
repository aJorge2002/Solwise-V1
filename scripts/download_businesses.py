"""Stream US businesses with a website and a type from the public Overture release, as JSON lines for
``python -m gambit.discovery.business_list``. Build-time dependencies only (overturemaps, pyarrow)."""
import argparse
import json

BOXES = ((-125.0, 24.4, -66.9, 49.5), (-179.9, 51.0, -129.0, 71.6), (-160.6, 18.8, -154.7, 22.4))   # west,south,east,north
COLUMNS = ("id", "names", "bbox", "websites", "emails", "phones", "addresses", "confidence", "operating_status", "taxonomy")


def main():
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.fs as fs
    from overturemaps.core import get_latest_release
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--threads", type=int, default=1, help="1 on the small server; more on a workstation")
    args = parser.parse_args()
    pa.set_cpu_count(args.threads)
    pa.set_io_thread_count(args.threads)
    release = get_latest_release()
    dataset = ds.dataset(f"overturemaps-us-west-2/release/{release}/theme=places/type=place", format="parquet",
                         filesystem=fs.S3FileSystem(anonymous=True, region="us-west-2", connect_timeout=15, request_timeout=60))
    missing = {"taxonomy", "websites", "bbox"} - set(dataset.schema.names)
    if missing:   # 2026-12: the old "categories" column vanished without an error and left every record untyped
        parser.error(f"release {release} has no {', '.join(sorted(missing))} column")
    box = None
    for west, south, east, north in BOXES:
        one = ((pc.field("bbox", "xmin") < east) & (pc.field("bbox", "xmax") > west)
               & (pc.field("bbox", "ymin") < north) & (pc.field("bbox", "ymax") > south))
        box = one if box is None else box | one
    wide = args.threads > 1
    batches = dataset.to_batches(
        columns=[c for c in COLUMNS if c in dataset.schema.names], batch_size=8192 if wide else 512, use_threads=wide,
        filter=box & pc.field("websites").is_valid() & (pc.field("confidence") >= 0.5),
        batch_readahead=8 if wide else 0, fragment_readahead=4 if wide else 0,
        fragment_scan_options=ds.ParquetFragmentScanOptions(pre_buffer=wide))
    count = 0
    with open(args.output, "w", encoding="utf8") as stream:
        for batch in batches:
            for row in batch.to_pylist():
                where = (row.get("addresses") or [{}])[0] or {}
                if not row["websites"] or not row.get("taxonomy") or where.get("country") != "US":
                    continue
                row["names"] = {"primary": (row["names"] or {}).get("primary")}
                row["taxonomy"] = {"hierarchy": row["taxonomy"].get("hierarchy")}
                stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                count += 1
    print(f"downloaded {count} businesses, release {release}", flush=True)


if __name__ == "__main__":
    main()
