# 2026-12-04 CI cache: yesterday's row not written

- op: observation
- `report.py --day 2026-12-02 --no-refresh` (run 2026-12-04 03:xx UTC) printed the CI split (107 CI clones; polywright, pixelwright, grindwright mostly CI) but added no 2026-12-02 rows to `data/ci_checkouts.csv`. 2026-12-01 rows were written.
- Likely the cache skips a day it considers incomplete, or only writes repos with workflow runs. Unverified; check report.py's cache-write condition before the next backfill.
- Workaround meanwhile: read the CI column from report.py's stdout.
