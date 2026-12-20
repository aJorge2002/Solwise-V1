"""Stream public Overture website records with bounded Arrow read-ahead. Build-time dependencies only."""
import argparse
import json


def batches(dataset, expression):
    import pyarrow.dataset as ds
    columns = [name for name in ("id", "names", "bbox", "websites", "phones", "addresses",
                                "brand", "confidence", "operating_status", "categories")
               if name in dataset.schema.names]
    return dataset.to_batches(columns=columns, filter=expression, batch_size=512,
                              use_threads=False, batch_readahead=0, fragment_readahead=0,
                              fragment_scan_options=ds.ParquetFragmentScanOptions(pre_buffer=False))


def main():
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.fs as fs
    from overturemaps.core import get_latest_release
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bbox", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    west, south, east, north = map(float, args.bbox.split(","))
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        parser.error("invalid bounding box")
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    release = get_latest_release()
    dataset = ds.dataset(f"overturemaps-us-west-2/release/{release}/theme=places/type=place",
                         filesystem=fs.S3FileSystem(anonymous=True, region="us-west-2",
                                                   connect_timeout=15, request_timeout=60),
                         format="parquet")
    expression = ((pc.field("bbox", "xmin") < east) & (pc.field("bbox", "xmax") > west)
                  & (pc.field("bbox", "ymin") < north) & (pc.field("bbox", "ymax") > south))
    count = 0
    with open(args.output, "w", encoding="utf8") as stream:
        for batch in batches(dataset, expression):
            for row in batch.to_pylist():
                if not row.get("websites"):
                    continue
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                count += 1
    print(f"downloaded {count} public website records, release {release}", flush=True)


if __name__ == "__main__":
    main()
