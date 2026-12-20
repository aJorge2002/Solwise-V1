# Regional website index (2026-12-19)

Leads looks a business up here when it has no website or its listed website would not open. The lookup is local
(SQLite, read-only, no network). A match is stored as a suggestion with its evidence; it never changes the lead's
website, recipient or drafts until the user presses **Use this website** or **Correct website**.

Code: `src/gambit/discovery/website_index.py` (build and lookups), `src/gambit/outreach/website_match.py` (matching and
checking a site), `src/gambit/outreach/website_discovery.py` (what runs and routes call). Tests:
`tests/test_website_index_ops.py`, `tests/test_website_discovery.py`, `tests/test_website_discovery_web.py`.

## Source and licence
Overture Maps Places, the `place` type, free from Overture's public release. Licence by source: CDLA-Permissive-2.0,
Apache-2.0 or CC0; the places theme contains no OpenStreetMap data, so this file is kept apart from the OSM business
list (`GAMBIT_PLACES_DB`). Each finding records the source and licence; the file's `meta` table records the release,
the area (`bbox`) and the licence note. Only places with a usable website are kept (social, directory, booking and
parked-domain hosts are dropped).

## Configuration
| Setting | Meaning |
|---|---|
| `GAMBIT_SITES_DB` | Path of the index file, for example `/data/sites/sites.sqlite`. Unset or blank: no website lookup. |

Set it only after the first build has succeeded (`deploy/env.example`).

## Creating the index
On the server (as root), once by hand, then monthly from cron:

```sh
sh /opt/solwise/deploy/build-sites.sh                       # western United States by default
SOLWISE_SITES_BBOX=-123.2,45.2,-122.2,45.8 sh /opt/solwise/deploy/build-sites.sh   # a smaller area
```

`deploy/build-sites.sh` installs the free `overturemaps` CLI into a throwaway virtualenv under the build folder
(deleted afterwards; nothing system-wide), downloads the area's places as GeoJSON lines inside the same memory fence as
the business list build (700 MB high, 900 MB max), then asks the app container to build the file:

```sh
python -m gambit.discovery.website_index <places.geojsonseq> <sites.sqlite> --release <id> --bbox <w,s,e,n> --min-rows 50000
```

Anywhere else (a laptop, a test), the same command builds from any Overture GeoJSON-lines or JSON-lines extract.

## Refresh
`deploy/solwise-sites.cron` runs the script at 11:30 UTC on the 2nd of each month. Each build writes
`sites.sqlite.new`, checks it, and replaces the old file with one rename. The old file stays when:
- fewer rows than `--min-rows` were found (a failed or partial download),
- the row count changed by more than 30% from the last file (a truncated or wrong-area download),
- SQLite's integrity check fails, or the source cannot be read.

The CLI prints `FAILED, the old file was kept` and exits 1. Lookups open the file afresh each time, so the app picks up a
new file without a restart. (On Windows a rename over a file that another process holds open fails; on the Linux server
it does not. Pass an area as `--bbox=-125,31,-102,49`: with a space, a leading minus sign reads as another option.) A file with another schema version is refused until it is rebuilt.

## When the index is missing or broken
- During a search: no lookup, no finding, no note on the lead; the search runs exactly as before.
- **Find website** on a lead: "Website lookup is not set up on this server. You can still enter the website yourself."
  Nothing is fetched or saved. **Correct website** still works.
- A missing file, an empty or corrupt file, a directory in its place or another schema version all count as missing.

## Measured size and speed
Measured locally on 2026-12-19 (Windows laptop, Python 3.13), never on the server. "Portland" is the real benchmark
extract; the larger rows replicate those real rows with shifted coordinates and unique phones and ids to stand in for a
multi-state region (real regions have more varied names, so treat these as estimates).

| Rows (places with a website) | File | Download (GeoJSON lines) | Build | Build process peak memory | Lookup median / p95 / max |
|---|---|---|---|---|---|
| 76,298 (Portland, real) | 43 MB | 45 MB | 8 s | 26 MB | 2.0 / 3.2 / 6.6 ms |
| 762,980 (10x) | 439 MB | 453 MB | 93 s | 27 MB | 2.5 / 4.8 / 39 ms |
| 1,525,960 (20x) | 880 MB | 908 MB | 97 s | 27 MB | 1.1 / 1.5 / 8.8 ms |

Size is about 580 bytes per place. Disk during a refresh is the download plus the new file plus the old file (about
2.7 GB at 1.5 million places), so check free space before the first full western-US build, or start with a smaller
`SOLWISE_SITES_BBOX`. The row count of a real western-US extract has not been measured (no download was made for this
work); the build log prints it.
Script: `public-eval/diag/scale.py` beside the worktree; results in `eval-results/index-scale/scale.json`.

## End-to-end check (2026-12-19, local)
No Linux environment was available without installing system software (no WSL, no Docker on the laptop), so the
script's steps were run one by one on Windows in a throwaway folder (`e2e-index/` beside the worktree):

1. `python -m venv venv` and `venv/Scripts/pip install overturemaps` (2.2.0, MIT). The script's release lookup printed
   `2026-12-16.0`.
2. `overturemaps download --bbox="-122.6800,45.5150,-122.6700,45.5220" -f geojsonseq --type=place -o places.geojsonseq`
   (about 1 km² of downtown Portland): 3,266 places, 4.5 MB, 8 s. The CLI also writes `places.geojsonseq.state`, which
   the script's cleanup removes with the build folder.
3. `python -m gambit.discovery.website_index places.geojsonseq sites.sqlite --release 2026-12-16.0 --bbox=... --min-rows 50000`
   refused, as it should for so small an area ("only 2175 places ... the old file was kept"). With `--min-rows 1000`:
   2,175 places in 0.3 s, 1.4 MB, integrity ok. A second run replaced the file (new release in `meta`).
4. Through the app: six places from the file, entered as leads without a website, each with **Find website** (live,
   safe fetcher; nothing sent or queued). Every lookup found the host the place lists: 1 confirmed, 3 likely (the site
   refused reading or its name did not resolve), 2 rejected. One rejection was right (an event listed under another
   company's website); the other site calls itself by a different name than the listing ("Movers" for "Moving").

This run found two bugs, both fixed with tests:
- The build read the place id only from `properties`, but the CLI's GeoJSON keeps it on the feature, so the first real
  download built **0 places** (every monthly build would have failed). Test: `test_the_overturemaps_cli_output_shape_builds`.
- "A+" in a listing never matched "A Plus" on a site (or the reverse). Test: `test_a_plus_sign_and_the_word_plus_are_the_same_name`.

Not verified (they need the Linux server): `systemd-run` memory fence, `ionice`, `chown 10001:10001`, the
`docker compose exec -T app` build inside the container with the `/data/sites` mount, the cron entry, and a full
western-US download (size and time unknown). To verify on a free Linux machine or the server's staging copy:
`SOLWISE_SITES_BBOX=-122.6800,45.5150,-122.6700,45.5220 SOLWISE_SITES_MIN_ROWS=1000 sh deploy/build-sites.sh`, then
check that `/srv/solwise/data/sites/sites.sqlite` exists and press **Find website** on a lead without a website.

Memory: the build streams rows and SQLite's page cache is bounded, so memory stayed flat (about 27 MB) from 76 thousand
to 1.5 million places. The server build runs inside the same memory fence as the business list build.

## Linux validation before release (2026-12-20 UTC)

GitHub Actions run 50584266745 passed on Ubuntu 24.04, Docker 28.0.4, at dff7deb plus
review patch 691d08a9dddee0a84075b41b2873fa20f4e0e90bb16de9c3fcc887231998b0e6.
The real production image built in 74 seconds (1.64 GB), ran as uid 10001 and loaded the semantic model offline.
The small public index built 2,175 rows, passed integrity, and survived both rejected and interrupted refreshes.
Offline application checks passed at 768 MB and 1,280 MB limits, including index reads, website actions,
broken index handling, 18 concurrent contact requests and unchanged recipients, drafts and outbox.
No external connections were attempted. Peak process RSS with semantic preload was 482 MiB.
The build used a cgroup memory limit in place of systemd-run and an in-container uid-10001 command in
place of Compose exec. Actual host ownership, systemd and regional build are checked during deployment.
Evidence: https://github.com/aJorge2002/Solwise-V1/actions/runs/50584266745 .


Ubuntu hosts without python3-venv use the existing app image for a disposable download container.
The container has a 900 MiB memory limit, no swap above that limit, and one CPU.
Only the public download folder is mounted. Dependencies are installed into /tmp inside the container,
which is removed afterward. The application container still performs the index build as uid 10001.

The production western-US trial showed the default Overture CLI read-ahead exceeds the 900 MiB limit.
The build now uses scripts/download_sites.py, which projects the fields needed by the website index,
reads batches of 512 rows without read-ahead, and writes flat JSON lines accepted by the existing builder.
The Overture dependency is installed only in the throwaway build environment. Application workers do
not import Arrow or Overture. A Parquet fixture test checks projection, batch size and index compatibility.

## Production regional validation (2026-12-20 UTC)

On the existing 2 GB Lightsail host, the bounded reader downloaded 3,645,410 website records
for bbox -125,31,-102,49.1 (release 2026-12-16.0). The builder produced 3,453,300 accepted records
in a 2,153,598,976-byte SQLite index. The complete download/build ran 05:22:45 to 05:45:11 UTC.
Download memory samples stayed below 300 MiB under the 900 MiB cap. The original CLI exceeded
that cap; the bounded reader resolved it. The normal atomic replacement and full integrity check
passed. Production health stayed 200. No system packages or paid infrastructure were added.
Final full suite: 8,631 passed, 21 skipped, zero failures. The Arrow-specific Parquet test passed
separately with the isolated dependency installed (26 targeted tests passed, one POSIX-shell skip).
