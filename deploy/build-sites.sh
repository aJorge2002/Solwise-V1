#!/bin/sh
# 2026-12-19 (contact intelligence, no new cost): monthly rebuild of the regional website index, the public Overture
# Maps places that list a website (src/gambit/discovery/website_index.py, docs/website-index.md). Leads looks a
# business up here, locally, when it has no website or its website would not open; findings are suggestions only.
# Runs on the server as root from /etc/cron.d/solwise-sites. NOT installed or run by the app.
#
#   1. a throwaway Python virtualenv with the free overturemaps CLI (deleted afterwards; nothing system-wide)
#   2. download the region's places as GeoJSON lines (one free download from Overture's public release)
#   3. the app container builds, checks and swaps in /data/sites/sites.sqlite (python -m gambit.discovery.website_index)
#
# The old file stays in place when any step fails (wrong row count, a change of more than 30%, integrity check).
# Overture places are CDLA-Permissive-2.0, Apache-2.0 or CC0 by source and contain no OpenStreetMap data, so this file
# is kept apart from the OSM business list (places.sqlite).
# Set GAMBIT_SITES_DB=/data/sites/sites.sqlite in .env only after the first build has succeeded; unset, Leads says
# "Website lookup is not set up" and everything else works as before.
set -eu
# west,south,east,north. Default: the western United States, the same region as the business list.
bbox=${SOLWISE_SITES_BBOX:--125.0,31.0,-102.0,49.1}
min_rows=${SOLWISE_SITES_MIN_ROWS:-50000}
download_timeout=${SOLWISE_SITES_DOWNLOAD_TIMEOUT:-3600}   # seconds; a stalled download fails and the old file stays
host_dir=/srv/solwise/data/sites
work="$host_dir/build"
compose="docker compose -f /opt/solwise/deploy/compose.yml"

command -v python3 >/dev/null || { echo "error: python3 is not installed" >&2; exit 1; }
mkdir -p "$host_dir"
# One build at a time (review, 2026-12-19). Taken before the cleanup trap, so a refused run never deletes the running
# build's folder. The lock is released when this shell exits, however it exits.
exec 9>"$host_dir/.build.lock"
flock -n 9 || { echo "error: another sites build is running" >&2; exit 1; }
mkdir -p "$work"
chown 10001:10001 "$host_dir"           # the app's user writes the finished file
trap 'rm -rf "$work"' EXIT

# Same fence as the business list build: the app (about 500 MB) is never pushed into swap on the 2 GB server.
fenced() {
  systemd-run --scope --quiet --collect -p MemoryHigh=700M -p MemoryMax=900M -p IOWeight=10 nice -n 19 ionice -c3 "$@"
}

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) sites: preparing the overturemaps CLI"
python3 -m venv "$work/venv"
"$work/venv/bin/pip" install --quiet --disable-pip-version-check overturemaps==2.2.0   # pinned (MIT); checked 2026-12-19
release=$("$work/venv/bin/python" -c "import overturemaps.core as c; print(getattr(c, 'get_latest_release', lambda: '')() or '')" 2>/dev/null || true)

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) sites: downloading places for $bbox ${release:+(release $release)}"
fenced timeout --kill-after=60 "$download_timeout" "$work/venv/bin/overturemaps" download --bbox="$bbox" -f geojsonseq --type=place -o "$work/places.geojsonseq"
chmod 644 "$work/places.geojsonseq"

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) sites: building the file"
$compose exec -T app nice -n 19 python -m gambit.discovery.website_index \
  /data/sites/build/places.geojsonseq /data/sites/sites.sqlite \
  --release "${release:-$(date -u +%Y-%m-%d)}" --bbox="$bbox" --min-rows "$min_rows"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) sites: done"
