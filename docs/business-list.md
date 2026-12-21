# The US business list

Leads searches this list first (`src/gambit/discovery/business_list.py`), then the map for business-name searches and for
nearby businesses with no website. It comes from the free public [Overture Maps](https://overturemaps.org) places release
(CDLA-Permissive-2.0, Apache-2.0 or CC0 by source), holds no OpenStreetMap data, and stays a separate file for that reason.

**What is in it:** open US businesses of a type Solwise knows, with a website of their own. A business that publishes an
email on its own domain is read first, a chain (one website for 6 or more places) last. That email only sets the order:
the website still decides who is contacted and whether the business is the right type.

| Setting | Meaning |
|---|---|
| `GAMBIT_BUSINESSES_DB` | Path of the file, `/data/businesses/businesses.sqlite` on the server. Blank: Leads searches the map only, as before. |

**Build on a workstation** (a few minutes, about 10 GB of free disk; needs `overturemaps==2.2.0` in a throwaway virtualenv):

```
python scripts/download_businesses.py --threads 8 --output us.jsonl
python -m gambit.discovery.business_list us.jsonl businesses.sqlite --release <release> --workers 8
```

**Build on the server:** `sh /opt/solwise/deploy/build-businesses.sh` (one CPU, memory capped). For a monthly rebuild copy
`deploy/solwise-businesses.cron` to `/etc/cron.d/solwise-businesses`. A failed or odd build keeps the old file.

**Undo:** blank `GAMBIT_BUSINESSES_DB` in `.env` and restart. The file is outside the nightly backup; it can be rebuilt.
