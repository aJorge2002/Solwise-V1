#!/bin/sh
# 2026-11-28 (owner approved, no new cost): weekly rebuild of Solwise's business list for the western United States.
# The public Overpass servers refuse automated use, so the app searches its own SQLite file instead
# (src/gambit/discovery/local_places.py). Runs on the server as root from /etc/cron.d/solwise-places.
#
#   1. download Geofabrik's US West extract (one file a week) and check its md5
#   2. osmium (host package osmium-tool) keeps only named businesses and exports them as GeoJSON lines
#   3. the app container builds, checks and swaps in /data/places/places.sqlite (python -m gambit.discovery.places_build)
#
# The old file stays in place when any step fails. The working files are deleted afterwards (about 4 GB during a build).
# Set GAMBIT_PLACES_DB=/data/places/places.sqlite in .env only after the first build has succeeded.
set -eu
region=${SOLWISE_PLACES_REGION:-north-america/us-west}
url="https://download.geofabrik.de/$region-latest.osm.pbf"
host_dir=/srv/solwise/data/places
work="$host_dir/build"
compose="docker compose -f /opt/solwise/deploy/compose.yml"

command -v osmium >/dev/null || { echo "error: osmium is not installed (apt-get install osmium-tool)" >&2; exit 1; }
mkdir -p "$work"
chown 10001:10001 "$host_dir"           # the app's user writes the finished file
trap 'rm -rf "$work"' EXIT

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: downloading $url"
curl -fsSL --retry 3 -o "$work/extract.osm.pbf" "$url"
curl -fsSL --retry 3 -o "$work/extract.osm.pbf.md5" "$url.md5"
expected=$(cut -d' ' -f1 "$work/extract.osm.pbf.md5")
actual=$(md5sum "$work/extract.osm.pbf" | cut -d' ' -f1)
[ "$expected" = "$actual" ] || { echo "error: md5 mismatch for the extract" >&2; exit 1; }
stamp=$(osmium fileinfo -g header.option.osmosis_replication_timestamp "$work/extract.osm.pbf" 2>/dev/null || true)
extract_date=$(printf '%s' "$stamp" | cut -c1-10)

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: filtering"
nice -n 19 ionice -c3 osmium tags-filter --overwrite -o "$work/businesses.osm.pbf" "$work/extract.osm.pbf" \
  nwr/amenity nwr/shop nwr/office nwr/craft nwr/healthcare nwr/leisure
rm -f "$work/extract.osm.pbf"
nice -n 19 ionice -c3 osmium export --overwrite -f geojsonseq -a type,id -o "$work/businesses.geojsonseq" \
  "$work/businesses.osm.pbf"
rm -f "$work/businesses.osm.pbf"
chmod 644 "$work/businesses.geojsonseq"

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: building the file"
$compose exec -T app nice -n 19 python -m gambit.discovery.places_build \
  /data/places/build/businesses.geojsonseq /data/places/places.sqlite \
  --source-url "$url" --extract-date "$extract_date" \
  --probe cafe,45.52,-122.68 --probe restaurant,34.05,-118.24 --probe cafe,47.61,-122.33
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: done"
