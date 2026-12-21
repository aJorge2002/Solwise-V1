#!/bin/sh
# 2026-12-21: monthly rebuild of Solwise's list of US businesses by type (src/gambit/discovery/business_list.py), from the
# free public Overture Maps release. Leads searches it before the map. Runs on the server as root from
# /etc/cron.d/solwise-businesses. NOT installed or run by the app. No cost.
#
# The old file stays in place when any step fails (too few rows, a change of more than 30%, integrity check). It holds no
# OpenStreetMap data and is kept apart from places.sqlite for licence reasons.
# Set GAMBIT_BUSINESSES_DB=/data/businesses/businesses.sqlite in .env only after the first build has succeeded.
set -eu
downloader=${SOLWISE_BUSINESSES_DOWNLOADER:-/opt/solwise/scripts/download_businesses.py}
download_timeout=${SOLWISE_BUSINESSES_DOWNLOAD_TIMEOUT:-7200}   # seconds; a stalled download fails and the old file stays
min_rows=${SOLWISE_BUSINESSES_MIN_ROWS:-500000}
host_dir=/srv/solwise/data/businesses
work="$host_dir/build"
compose="docker compose -f /opt/solwise/deploy/compose.yml"

mkdir -p "$host_dir"
exec 9>"$host_dir/.build.lock"
flock -n 9 || { echo "error: another business list build is running" >&2; exit 1; }
mkdir -p "$work"
chown 10001:10001 "$host_dir" "$work"   # the app's user writes the finished file
trap 'rm -rf "$work"' EXIT

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) businesses: downloading in a disposable container"
docker run --rm --memory 900m --memory-swap 900m --cpus 1 --user 10001 \
  -v "$work:/work" -v "$downloader:/download.py:ro" --entrypoint sh solwise:latest -c '
    set -eu
    python -m venv /tmp/venv
    /tmp/venv/bin/pip install --quiet --disable-pip-version-check overturemaps==2.2.0
    /tmp/venv/bin/python -c "import overturemaps.core as c; print(c.get_latest_release())" > /work/release.txt
    timeout --kill-after=60 "$1" /tmp/venv/bin/python /download.py --output=/work/places.jsonl
  ' businesses-download "$download_timeout"

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) businesses: building the file"
$compose exec -T app nice -n 19 python -m gambit.discovery.business_list \
  /data/businesses/build/places.jsonl /data/businesses/businesses.sqlite \
  --release "$(cat "$work/release.txt")" --min-rows "$min_rows"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) businesses: done"
