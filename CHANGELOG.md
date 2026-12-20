# Changelog

All notable changes are listed here; the format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [PEP 440](https://peps.python.org/pep-0440/).

Compatibility promise: every file 0.1.0 writes keeps its name, columns and format, so an existing `data/` folder carries on. The golden test in `tests/golden/` replays 18 recorded runs of 0.1.0 on Windows, macOS and Linux and holds this version to them byte for byte, except the changes listed under each version (E1 to E7 in the plan). An existing `downloads.csv` with the six-column header of the first test runs is migrated once to the current header, keeping `downloads.csv.bak`.

## [Unreleased]

- Dashboard: website traffic from Google Analytics 4. Properties listed in `ga4_properties` (quota billed to `ga4_quota_project`) are read at each capture with a token from `gcloud auth application-default print-access-token`, into the snapshot's new `ga4.json`: views, active users and sessions per host per day, 14-day users per host, the top 25 pages and the top 25 sources. `metrics.csv` gains rows under source `ga4`; the capture summary gains Sites, Top pages and Top sources tables, and the dashboard a Sites tab with sparklines and click-to-chart. Nothing secret is stored; a failed read is reported and leaves no file.

- JSR downloads for the packages named in `--jsr-packages` or the `jsr_packages` config key (`@scope/name`): the last 14 days and last 30 days from api.jsr.io, both download kinds summed, in the summary, `downloads.csv` (registry `jsr`) and the dashboard (linked to jsr.io).

### Added
- Dashboard data UI: a "Generated" stamp (relative, with the UTC time), a filter box per table, 25-row paging with Prev/Next and "Showing X-Y of N", window, tab and pages kept in the URL hash, sort buttons with `aria-sort`, sticky headers, tabular numbers, truncated names with the full name on hover, empty states that say what to do next, a spinner while Capture now runs, keyboard-selectable rows, visible focus, a light theme under `prefers-color-scheme: light`, `prefers-reduced-motion`, and plain `<noscript>` tables of the 48-hour window (first 50 rows) for readers without JavaScript.
- Dashboard (book-learnings round 7: Few, Abbott, Knaflic, Dale): a sparkline per repo and package row; each repo or package keeps one colour in every table, sparkline and chart (views solid, clones dashed); a day no capture's 14-day window saw is drawn as a gap, not a drop to zero; every +/- header names its window (`Stars +/- 48h`, also in the capture summary); `build`, `capture` and `summary` print `check:` lines for duplicate metrics.csv rows, a cumulative count (NuGet total, release downloads, lifetime subscribers, CurseForge downloads) that fell, and daily counts below zero or above 100,000, and the page shows them under the window line.
- Dashboard and capture summary: npm known totals, shown as `1,234≥`. They add up every day saved in the snapshots, so they are floors, and they catch up when npm fills in a day it published late.
- Dashboard: repo names link to their GitHub repo and package names to their registry page (npm, NuGet, PyPI, OpenUPM; release assets to the repo's releases page), opening in a new tab. The owner comes from the config.
- Dashboard: charts follow the selected time window instead of always showing everything; a window with fewer than two points shows "not enough data in this window". Each window's start bound is in the page data.
- OpenUPM downloads for the Unity packages named in `--openupm-packages` or the `openupm_packages` config key: the last 14 days and last month from package.openupm.com, an `openupm` section in `packages.json`, rows in `downloads.csv` (registry `openupm`) and a summary table. A package OpenUPM does not know is a failure for that package only.
- `codex_plugins` config key: listing ids or URLs in OpenAI's plugin directory (shared by ChatGPT and Codex). Each run reads the public listing page and records whether it is live, the name and the version in a `codex` section of `packages.json` and a new `codex.csv`, and counts them in `run.log` ("2 of 3 codex listed"). OpenAI publishes no install counts, so there are none to record. A listing that can't be read is a failure (a partial run); with the key unset nothing changes. Config only, no flag, so `--help` stays as it was.

- `scripts/report.py` (repository only, not in the package): the most popular repos on one UTC day, by unique visitors and by unique cloners minus GitHub Actions checkouts, with the checkout counts cached in `data/ci_checkouts.csv`.
- `scripts/dashboard.py` (repository only, not in the package): records every snapshot folder once in `data/metrics.csv` (one row per number, stamped with the snapshot's UTC time; the first run backfills the folders already saved) and shows the change over a window (`24h`, `48h`, `7d`, `last`, `all`, any `Nh`/`Nd`). `capture` snapshots, records and prints the tables; `serve` is a local dashboard on 127.0.0.1 with sortable tables, charts and a Capture now button; `build` writes `data/dashboard.html`. NuGet change comes from capture-to-capture deltas. `report.py` records its snapshots too.

### Changed
- A 403 that Cloudflare marks as a challenge (`cf-mitigated`) is retried like a 429; other 403s are not.

## [1.0.0b1]

### Added
- Published on PyPI: `pipx install repo-traffic` gives the `repo-traffic` command. It reads `repo_traffic.json` and writes `data/` in the current folder; `python repo_traffic.py` still uses the script's own folder.
- `--help`, `--version` and `--config PATH`.
- PyPI downloads (pypistats.org) for the projects named in `--pypi-packages` or the `pypi_packages` config key: a `pypi` section in `packages.json`, rows in `downloads.csv` and a summary table.
- `repos.csv`: one row per repo per run with private, fork, stars, forks and release downloads, so stars and forks have a history (E6).
- A gap warning in `run.log`, on stdout and at the top of `summary.md` when the last run that saved GitHub traffic is more than 14 days old (a partial run counts unless the GitHub repo list failed).

### Changed
- One failing source no longer fails the whole run: the rest is saved and merged, `run.log` says `partial` with what failed, the summary lists it, and the exit status is 1 (E2). One NuGet search replica down is a note, not a failure; a replica answering in an unknown shape is a failure. An empty or cut-off answer is retried. HTTP 429 honours `Retry-After` (0 to 120 seconds).
- A repo without push access is named in `run.log`, in the summary ("No traffic access") and as `traffic_error` in `github.json`, instead of showing 0 silently (E3).
- `--help` prints usage instead of taking a snapshot; a flag without its value or an unknown flag is a usage error with exit status 2, and nothing is written (E1).
- A failure before the run starts is logged in the `--data` folder, not in `data/` next to the script (E4).
- `downloads.csv` with an older header is migrated once instead of getting misaligned rows, row by row: the seven-column rows 0.1.0 appended under the six-column header keep their values, six-column rows are mapped by name, and a row of any other width stops the migration with the file untouched. A CSV with an unknown header is left alone and reported (E5). A CSV that starts with a byte order mark (Excel's "CSV UTF-8") is read normally, and an empty `downloads.csv` gets its header before the rows.
- Flags: a repeated flag takes the last value (0.1.0 took the first), and abbreviations such as `--own` are refused.
- With `--config`, the config file's folder is the settings folder: `data/` and relative `--data` paths start there.
- Summary tables break ties by name, so equal counts list the same way every run (E7: a repo without traffic now sorts among the zeros by name).

## [0.1.0] - 2026-10-08

The first version (commit 9b6e754, tag only): GitHub traffic, stars, forks and release downloads; npm and NuGet downloads; `daily.csv`, `downloads.csv`, snapshots, `summary.md` and `run.log`; `install-task.ps1` for Windows.

[1.0.0b1]: https://github.com/m4bwav/repo-traffic/compare/v0.1.0...v1.0.0b1
[0.1.0]: https://github.com/m4bwav/repo-traffic/tree/v0.1.0
