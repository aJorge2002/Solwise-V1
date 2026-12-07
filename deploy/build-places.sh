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

# Low memory on the 1 GB server. 2026-11-28 trials: a plain tags-filter (and getid) was killed for memory (their id
# sets are sized by the largest OSM id); adding locations to every way through an on-disk index needed about 23 hours.
# So: filter without references (-R), keep only named business objects, put them next to all nodes, and add locations
# (on-disk index) to just those ways; the export then needs no index. Multipolygon relations have no geometry this
# way and are left out.
keys="nwr/amenity nwr/shop nwr/office nwr/craft nwr/healthcare nwr/leisure"
# Each osmium step runs in its own fenced group: at most 700 MB of memory counting the disk cache it fills, so the
# app (about 500 MB) is not pushed into swap on the 2 GB server. On 2026-11-28 the build without a fence made
# solwise.org time out on the old 1 GB server; ionice alone did not help.
run() {
  systemd-run --scope --quiet --collect -p MemoryHigh=700M -p MemoryMax=900M -p IOWeight=10 \
    nice -n 19 ionice -c3 osmium "$@"
}
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: filtering"
run tags-filter -R --overwrite -o "$work/businesses.osm.pbf" "$work/extract.osm.pbf" $keys
run tags-filter -R --overwrite -o "$work/named.osm.pbf" "$work/businesses.osm.pbf" nwr/name
rm -f "$work/businesses.osm.pbf"
run cat -t node --overwrite -o "$work/nodes.osm.pbf" "$work/extract.osm.pbf"
rm -f "$work/extract.osm.pbf"
run merge --overwrite -o "$work/mix.osm.pbf" "$work/nodes.osm.pbf" "$work/named.osm.pbf"
rm -f "$work/nodes.osm.pbf" "$work/named.osm.pbf"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: adding locations"
run add-locations-to-ways --overwrite -i "sparse_file_array,$work/nodes.idx" -o "$work/located.osm.pbf" "$work/mix.osm.pbf"
rm -f "$work/mix.osm.pbf" "$work/nodes.idx"
run tags-filter -R --overwrite -f pbf,locations_on_ways=true -o "$work/final.osm.pbf" "$work/located.osm.pbf" $keys
rm -f "$work/located.osm.pbf"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: exporting"
run export --overwrite -i none -f geojsonseq -a type,id -o "$work/businesses.geojsonseq" "$work/final.osm.pbf"
rm -f "$work/final.osm.pbf"
chmod 644 "$work/businesses.geojsonseq"

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: building the file"
$compose exec -T app nice -n 19 python -m gambit.discovery.places_build \
  /data/places/build/businesses.geojsonseq /data/places/places.sqlite \
  --source-url "$url" --extract-date "$extract_date" \
  --probe cafe,45.52,-122.68 --probe restaurant,34.05,-118.24 --probe cafe,47.61,-122.33
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) places: done"
