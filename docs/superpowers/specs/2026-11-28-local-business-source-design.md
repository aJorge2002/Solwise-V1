# Finding businesses without the public Overpass servers (design, 2026-11-28)

Status: **approved 2026-11-28** (owner: "approve the design and build it"; "Approve whatever doesn't cost money").
Built on branch `feat/local-places`: option C, US West only, no new monthly cost. Server changes still wait for the
owner's yes. See "As built" at the end for where the build differs from the plan below.

## The problem

Solwise finds local businesses by sending one Overpass query per search to public OpenStreetMap servers
(`src/gambit/discovery/overpass.py` `fetch_elements`). Three paths use it: the free client report
(`src/gambit/leadreport/`, `web/report_routes.py`), Leads (`outreach/sources.py` `osm_candidates`) and the
discovery search. On 2026-11-28:

- `overpass.kumi.systems` (the mirror the report asks first) stopped answering;
- `overpass-api.de` replies 502 with a notice that its public endpoint is for browser and human use, and that
  automated users should run their own Overpass instance.

So on solwise.org every report ends on the "map is busy" page and Leads finds nothing from OpenStreetMap. This is a
policy change, not an outage: retrying or adding another public mirror (private.coffee, mail.ru) breaks the same rule
and would fail the same way.

What Solwise actually asks is small and fixed: places **with a name** and one of six keys (`amenity`, `shop`,
`office`, `craft`, `healthcare`, `leisure`), inside a box, filtered either by an exact tag (25 known tag pairs, for
example `craft=plumber`) or by the strict name pattern from `clean_name_query`. Results then go through
`nearest_within` / `elements_to_records`, which only read `type`, `id`, `tags`, `lat`/`lon` or `center`.

## Options (USD, US West)

Prices checked 2026-11-28 (Lightsail from AWS's bundle table; Google from its pricing page; re-check before paying).

| | A. Own Overpass server | B. Google Places (New) only | C. Own business list file (recommended) | D. Overture Maps places |
|---|---|---|---|---|
| What it is | Full Overpass API on its own Lightsail box, loaded with Geofabrik's US West extract, kept fresh with minutely diffs | Use the Text Search client we already have (`outreach/places.py`) for every search | A weekly job turns Geofabrik's US West extract into one SQLite file of named businesses; the app answers the same queries from it | Free open places data (Meta, Microsoft, others) as GeoParquet in S3 us-west-2 |
| Monthly cost | Large 8 GB, 160 GB disk: **$44** (Medium 4 GB at $24 is tight for the import); plus snapshots ~$2 to $8 | First 1,000 Enterprise calls a month free, then **$35 per 1,000** (our field mask asks for phone, website and rating, so every call is Enterprise). 3,000 calls a month = about $70 | **$0 extra** on the current $7 server (about 1 GB more disk); optional build elsewhere also $0 | $0 data; the reader needs DuckDB or pyarrow (new dependency) |
| Work to set up | High: Docker image, 2 to 6 h import, diff updates, monitoring, a second server to back up and patch | Low: code exists, but billing is not funded (Status 2026-11-27) and the 30 a day limit would need raising | Medium: one build script, one reader, tests; `osmium-tool` in the image | Medium to high: new dependency, new data shape, a second set of tags to map |
| Data | All OSM, near real time | Best coverage, phones and websites; Google terms forbid storing results beyond short caching and require showing them with Google attribution | Same OSM data as before, up to 7 days old | Wider coverage than OSM, phones and websites; mixed licences per record |
| Risk | Second server to run; overkill for 25 fixed tag searches | Cost grows with every free report, which anyone can start; a cost surface on a public page | Western states only (outside: an honest "not covered yet" message) | Different source and licence to explain on reports |

Notes on A: Overpass without history and without metadata needs roughly 5 to 10 times the `.pbf` size on disk and
several GB of RAM for the first load. US West (Geofabrik: CA, OR, WA, NV, AZ, UT, ID, MT, WY, CO, NM, AK, HI) is
estimated at 3 to 4 GB of `.pbf` (Geofabrik's size page did not answer an automated request; check it in a browser),
so 20 to 40 GB of database. It works, but Solwise would be running a general map query engine to answer one query
shape.

Notes on B: Google Places stays as it is today, an add on to Leads behind its key and daily limit. Making it the
only source would put an uncapped, per-visitor bill behind the free report.

## Recommendation: C, a weekly business list file

Same data, same query shapes, no third party at search time, no extra monthly cost, and searches answer in
milliseconds instead of 5 to 30 seconds.

### Build (weekly, Sunday 10:30 UTC, after the 03:15 backup and 03:45 export)

`deploy/build-places.sh` (cron `deploy/solwise-places.cron`, root, `nice -n 19 ionice -c3`):

1. Download `https://download.geofabrik.de/north-america/us-west-latest.osm.pbf` (one file a week, within Geofabrik's
   terms) to `/data/places/build/`, and check it against Geofabrik's `.md5`.
2. `osmium tags-filter` keep `nwr/name` that also have one of the six keys, then `osmium export` to GeoJSON lines with
   way and relation centres (`--geometry-types=point,polygon`, centre computed in Python). Expected: under 1 million
   rows, under 200 MB.
3. `python -m gambit.discovery.places_build` (standard library) writes `places-new.sqlite`:
   - `place(id TEXT PRIMARY KEY  -- "node/123", name, name_fold, lat, lon, tags_json)`
   - `place_tag(key, value, place_id)` with an index on `(key, value)`, only for the six keys
   - an R*Tree `place_box(rowid, min_lat, max_lat, min_lon, max_lon)`
   - `meta(source_url, extract_timestamp, built_at, row_count)`
4. Check it: row count within 20% of last week's, `PRAGMA integrity_check`, and a fixed probe (plumbers near ZIP
   93401 and cafes in Portland return results). Only then `mv` it over `/data/places/places.sqlite` (atomic). A failed
   build keeps last week's file and writes one line to the log `ops_check` reads.

Before switching on: one rehearsal on the server to measure time, CPU and memory on the 1 GB Micro. If it starves the
site (burstable CPU), build the file on the owner's PC or in a GitHub Actions job instead and copy only the SQLite file
up; the reader is the same.

### Read (in the app)

New `src/gambit/discovery/local_places.py` with `fetch_elements(category, area) -> list[dict]` that returns the same
element shape Overpass returns (`type`, `id`, `tags`, `lat`/`lon`), so `nearest_within`, `elements_to_records`,
`osm_candidates`, the report engine and their tests are unchanged:

- tag category: `place_tag` join on the category's pairs, inside the box from `place_box`;
- name search: rows inside the box, then the `clean_name_query` pattern applied in Python (the same `re` the result
  check already uses), keeping only rows with one of the six keys;
- the same `MAX_RESULTS` / `RADIUS_QUERY_LIMIT` caps, nearest first.

`overpass.fetch_elements` becomes the router: when `GAMBIT_PLACES_DB` points to a readable file and the box is inside
its coverage box, read locally; otherwise raise `DiscoveryError("not_covered", ...)` with "Solwise covers the western
United States for now" (never a silent empty list). The public Overpass call stays in the code only for local
development, off unless `GAMBIT_OVERPASS_PUBLIC=1`; the kumi mirror is removed.

Reports and Leads keep "© OpenStreetMap contributors" and the ODbL link, and add "data as of <extract date>". The
file is used inside Solwise and not handed out, so ODbL share-alike on the database does not apply to our pages; the
attribution does.

### Tests

No `.pbf` in tests: a fixture GeoJSON lines file built into a temp SQLite in pytest (no writes to the real
data folder), checking tag search, name search with accents, box edges, caps, out of coverage, missing or corrupt
file, and that `osm_candidates` and the report engine give the same records as from the existing Overpass fixtures.

### What changes on the server (each with the owner's yes)

`osmium-tool` added to the Docker image; `/data/places/` (about 1 GB during a build, about 300 MB kept); one new cron
file; `GAMBIT_PLACES_DB=/data/places/places.sqlite` in `.env`. The nightly backup skips `/data/places/` (it can be
rebuilt). No new monthly cost.

## Owner decisions

1. Approve C (or pick A, B or D).
2. Coverage: US West only to start (as asked), or the whole US (about 10 GB `.pbf`, same design, the build takes
   longer and may need to run off the server).
3. Where the weekly build runs if the rehearsal shows the $7 server is too small: owner's PC or GitHub Actions.

## As built (2026-11-28)

- `discovery/local_places.py` (reader), `discovery/places_build.py` (builder and checks, standard library),
  `overpass.fetch_elements` routes to the file when `GAMBIT_PLACES_DB` is set and no test `opener` is passed.
- Coverage is the set of 1 x 1 degree cells that hold at least one business (table `cell`), not one box: US West's
  box would also cover Texas. A search centred in an empty cell says "not covered".
- Without `GAMBIT_PLACES_DB` (a PC, tests) the public Overpass call is unchanged, kumi mirror included; no new
  `GAMBIT_OVERPASS_PUBLIC` flag.
- osmium runs on the host (`apt-get install osmium-tool`), not in the app image, so the Dockerfile is unchanged; the
  app container only runs `places_build` on the exported file.
- The report names OpenStreetMap contributors (ODbL) in "How we checked" and has its own "We don't cover <place> yet"
  page; Leads names an uncovered place once, with no retry. Not done: "data as of <date>" on pages (the date is in the
  file's `meta` for later), and an `ops_check` line for a failed build (it goes to `/var/log/solwise-places.log`).
- Not run yet: osmium itself (not installed on the PC) and a build on the server, so the time, memory and the exact
  osmium output on real data are unmeasured.

### Steps on the server (each one only with the owner's yes)

1. `sudo apt-get install -y osmium-tool`
2. Deploy the branch, then one build by hand: `sudo sh /opt/solwise/deploy/build-places.sh`, watching `free -m` and
   the site's `/healthz` while it runs.
3. On success: `GAMBIT_PLACES_DB=/data/places/places.sqlite` in `.env`, restart the app, run one free report.
4. Copy `deploy/solwise-places.cron` to `/etc/cron.d/solwise-places` (root, 644).

### First release (2026-11-28 and 29)

- The build in PR #74 did not fit the 1 GB server: `osmium tags-filter` (and `getid`) keep id sets sized by the largest
  OSM id and were killed for memory; adding locations to every way through an on-disk index would have taken about 23
  hours. The script now keeps only named business objects (`tags-filter -R`, then `nwr/name`), merges them with all
  nodes, adds locations through `sparse_file_array` on disk, and exports with `-i none`. Multipolygon relations are left
  out.
- Unfenced, that build pushed the app into swap and solwise.org timed out; each osmium step now runs under
  `systemd-run --scope -p MemoryHigh=700M -p MemoryMax=900M`.
- The owner chose the 2 GB server ($12/month). First build there: about 55 minutes in all (download 15, filter 12,
  locations 26), 662,364 listings, 300 MB file, site at about 0.2 s throughout.
