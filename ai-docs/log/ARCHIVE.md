# Log

## 2026-10-08 - first version

- Built repo_traffic.py: GitHub traffic (views, clones, referrers, paths), stars, forks, release asset downloads, npm downloads, NuGet downloads per version. Writes JSON snapshots, a merged daily.csv, downloads.csv, a markdown summary and run.log.
- Account names live in the gitignored repo_traffic.json, so the script itself has nothing personal in it.
- Findings: the npm search API finds packages by npm username (`maintainer:`), not GitHub login. The npm stats API returns empty bodies when hit in a fast loop, so the script sleeps 1 s per package and retries 429. NuGet search (`q=owner:NAME`) gives all-time totals only.
- install-task.ps1 registers a Windows task every 13 days with StartWhenAvailable, running pythonw. gh calls use CREATE_NO_WINDOW so no console flashes.

## 2026-10-08 - NuGet counts were wrong

- The first version read NuGet totals from one search replica (azuresearch-usnc), which said 0 for UniverseGenerator while nuget.org showed 251. The other replica (ussc) said 183, and usnc trailed on every package (3,894,453 vs 3,923,964 for the biggest).
- Fix: query both replicas and keep the higher total, add `www.nuget.org/stats/reports/packages/ID?groupby=Version` (the JSON behind "Full stats": last 6 weeks, facts by version and client), and take the max of all three for the all-time figure, since search can trail even the 6-week number for a new package.
- downloads.csv gained a last_6_weeks column; the first test rows were deleted and rewritten.

## 2026-10-08 - first report

- A hand-written report of the first snapshot went to `data/reports/` (gitignored, like the rest of `data/`). A report generator is a candidate for the modernization run (kickoff in the private package-modernization repo, `prompts/2026-10-08-repo-traffic-kickoff.md`).
## [2026-10-08] create | Phase 0: survey and golden recording of 9b6e754

- Branch `v1` off master 9b6e754. Survey: `survey-github.sh m4bwav/repo-traffic` saved as ai-docs/notes/2026-10-08-survey-github.txt; findings in ai-docs/notes/2026-10-08-survey.md. PyPI name `repo-traffic` free (pypi.org JSON 404).
- Golden recording: tests/golden/ (frozen original, blob ddb17b44 checked by capture.py; 18 cases with a fake gh, a local HTTP server, a fixed clock, recorded sleeps and a 127.0.0.1-only socket guard). `python tests/golden/capture.py` on Windows (3.14.6) and in WSL (3.14.4): "18 cases, recorded twice, identical". `capture.py --check` passes on 3.9.25 and 3.12.14. Windows and Linux differ only in line endings.
- everlast registered (mode repo, sync push); AGENTS.md got the everlast block; .github/copilot-instructions.md added.
## [2026-10-08] index | rebuilt (1 entries)
## [2026-10-08] index | rebuilt (2 entries)

## [2026-10-08] update | Phase 1: plan with decisions D1-D18, exceptions E1-E5; stopped for the ruling

## [2026-10-08] update | Ruling: D3 yes, the rest as recommended

- Quote: "I'll try to setup pypi account, do everything else that you can". PyPI account and pending publisher are the maintainer's (unconfirmed until the 1.0.0b1 publish job runs).

## [2026-10-08] update | Phase 2: rewrite on v1

- Rewrite in repo_traffic.py (543 lines, stdlib only): argparse, isolated source failures, repos.csv, PyPI via pypistats.org, gap warning, CSV header migration, name tie-break. 283d465, 663af0b, 7d3b176.
- Golden exceptions: Windows file written by the test and reviewed field by field; posix file written on ubuntu-24.04 and macos-latest by a throwaway workflow on branch golden-posix-scratch (run 37875372415; both artifacts sha256 fe5c0d2c..., matching the logged hashes; capture.py --check passed on macOS too). posix and Windows differ only in line endings (scratch compare script). Branch deleted after.
- New exception E7 found while writing them: the name tie-break reorders gamma-private (no access, 0/0) after delta-empty in no-push-access; the plan said no recorded tie would change. Added to the plan and the pull request's For review list.
- Canary: `+ 1` planted in release_total, golden test 14 failed / 7 passed; `git checkout -- repo_traffic.py`, 21 passed. `git diff --exit-code 896876d` on the recording files: empty.
- Unit tests: 47, branch coverage 99 percent. Size: 543 lines, wheel 11.7 KB, 0 dependencies (green). lint-workflows.sh: WORKFLOWS CLEAN.
- Fresh clone of v1: CI commands on Python 3.9.25 (failed once: argparse on 3.9 titles help "optional arguments:"; fixed with a named "options" group) and 3.14.6: 68 passed, ruff clean, build and twine PASSED.

## [2026-10-08] update | Phases 3 and 4: review, settings, images

- Pull request m4bwav/repo-traffic#1. CI run 37876544059 on 99a1d3c: all 15 jobs green (10 test rows, lint, 3 installed-wheel rows, ci).
- Independent review (package-modernize prompts/review-subagent.md, read only, about 7 minutes): 12 findings, two bugs (the E5 migration lost the values of 0.1.0's seven-column rows; the gap warning ignored partial runs that saved GitHub). All fixed with tests in 2368555 (59 unit tests); summary posted on the pull request.
- Settings: topics, homepage (PyPI page), delete branch on merge, Dependabot alerts and security updates on; environment `pypi` with m4bwav as required reviewer and a `v*` tag rule; rulesets 24764956 (master: no deletion, no force push, required check ci, admin bypass) and 24764961 (tags only by admins). Tag v0.1.0 on 9b6e754 (tag only).
- Images: docs/images/banner.jpg (ComfyUI 0.38.2 on the Mac, Z-Image Turbo, 1536x512, seed 33 of 11/22/33/44, 38 KB) and daily-views.png (chartwright, Vega-Lite line chart of sample-daily.csv, which make_sample_data.py builds by running repo-traffic through the golden harness on invented data; quantized to 44.5 KB). check-readme-images.mjs: every image works (raw URLs pinned to v1.0.0b1, live once the tag exists).
- PyPI: the maintainer's account has no 2FA yet, so the Publishing page redirects to the two-factor setup; the pending publisher waits for it. The release (Phases 5 and 6) waits for both.
- Skill lessons: m4bwav/package-modernize#39 (templates/pypi, references/pypi.md "First run", L-160 to L-166), assigned for review.

## [2026-10-08] update | Wiki for 1.0.0b1 (wikiwright Steps 1 to 6 and 8)

- Preflight: placeholder (d6a39f0). Eight pages, sidebar and footer written in the wiki working copy; not committed, not pushed (the maintainer's session publishes and runs `live`).
- Verified against repo-traffic 1.0.0b1 from PyPI with notes/2026-10-08-wiki-verify.py: 32 golden-harness cases in three forms (file, `cli()`, `runpy` for `-m`) plus 7 real-command cases, on Windows 3.14.6 and WSL Ubuntu 3.14.4; pipx install and uninstall; both Windows tasks registered under a test name, read back, removed; systemd units checked with systemd-analyze. Outputs saved beside it.
- Checks: wikiwright check 0 errors, outputs 57 checked 0 missing, snippets 0 missing, the program's --check-pages 51 checked 0 missing, tells 0 strong. Repository tests 80 passed 1 skipped; golden test against the PyPI install 21 passed 1 skipped.
- Found: `python -m repo_traffic` without `--config` writes `data/` into site-packages; the README's 1st-and-15th cron line exceeds 14 days 11 times a year; five more README/CHANGELOG points. Details: notes/2026-10-08-github-wiki.md.
## [2026-10-08] index | rebuilt (3 entries)

## [2026-10-11] run | traffic snapshot

Ran `python repo_traffic.py` (ok, 65 repos, 7 npm, 7 NuGet). Full table of every repo with traffic written to data/reports/2026-10-11-traffic.md (gitignored). Note: the console summary stops at the top 10, so a full list needs github.json from the snapshot; summing daily uniques from daily.csv overcounts against GitHub's 14-day uniques. PyPI is not set in repo_traffic.json, so repo-traffic's own PyPI downloads are not collected.

## [2026-10-11] add | OpenUPM downloads (PR #3)

Branch openupm-downloads (worktree ../repo-traffic-openupm), https://github.com/m4bwav/repo-traffic/pull/3, merged 2026-10-11: `--openupm-packages` / `openupm_packages`, counts from package.openupm.com npm-style routes, shared `npm_style_downloads`, golden E1 help text updated in both exceptions files. 82 tests pass, coverage 99%. repo_traffic.py 642 lines = yellow size band (was 594). Local repo_traffic.json now names com.m4bwav.universe-generator (ignored by master code until the merge). Wiki needs an OpenUPM line at its next update. Open Dependabot alert #1 (pytest tmpdir) predates this.

## [2026-10-11] update | codex_plugins: OpenAI plugin directory listings

- Research ([notes/2026-10-11-codex-plugin-directory.md](../notes/2026-10-11-codex-plugin-directory.md)): the directory ChatGPT and Codex share has public listing pages (`chatgpt.com/plugins/<id>`) but no API, install counts or ratings. Built `codex_plugins` (config only, so the golden `--help` text is unchanged): listed yes/no, name and version per run in `codex.csv` and `packages.json`. chatgpt.com's Cloudflare check refuses urllib's default TLS context (post-handshake auth), so those requests use their own context, and a `cf-mitigated` 403 is retried. The script is exactly at the 600-line green limit (module docstring shortened to make room). 86 tests pass, coverage 99 percent, size green, on branch codex-directory.
## [2026-10-11] index | rebuilt (3 entries)
## [2026-10-11] index | rebuilt (4 entries)
## [2026-10-13] note | three-day popularity check

- Ran a manual snapshot (ok, 67 repos) and summed `daily.csv` rows dated 2026-10-11 to 10-13 for views and clones. For NuGet, the `total` column did not change between the 10-11 and 10-13 snapshots while `last_6_weeks` rose (RandomNameGeneratorLibrary +2,728), so a short-window NuGet count comes from the `last_6_weeks` delta, not `total`. The npm range API had not yet published 10-12 (all zeros) on 10-13; npm lags about a day.
## [2026-10-14] note | last-24-hours popularity check

- Ran a manual snapshot at 12:40 UTC (ok, 69 repos). `daily.csv` had no rows for 2026-10-14 yet: GitHub's traffic API leaves the current UTC day empty well into the day, so "the last 24 hours" means the latest complete UTC day (2026-10-13 here). Ranked by `views_uniques`, then `views`. Clone counts are mostly CI runners, bots and agent sessions (one repo had 72 clones and 1 view), so don't rank by them. The columns are `views_uniques` and `clones_uniques` (plural), not `views_unique`.

## [2026-10-14] note | unique clones minus CI checkouts

- Mark asked for repos ranked by unique clones minus their pipelines' clones on 2026-10-13. Method ([notes/2026-10-14-ci-clones.py](../notes/2026-10-14-ci-clones.py)): for each repo with clones that day, `gh api repos/OWNER/REPO/actions/runs?created=DAY`, then the jobs of each run; count the `Run actions/checkout` steps (the `Post Run actions/checkout` step must not be counted again). Each hosted-runner job clones from its own IP, so one checkout is about one unique clone. Dependabot update runs have no checkout step but may clone; they are reported separately. Result: in five repos, CI checkouts equalled or exceeded the day's unique clones. The repos left at the top had no CI runs that day, so their clones are probably plugin installs and updates (Claude Code clones a plugin's repo) plus Mark's own machines and agent sessions. Plan: [plans/2026-10-14-ci-clone-subtraction.md](../plans/2026-10-14-ci-clone-subtraction.md).
## [2026-10-14] index | rebuilt (5 entries)
## [2026-10-14] index | rebuilt (5 entries)
## [2026-10-16] note | 14-day uniques come from the snapshot, not daily.csv sums

- Answering "most popular repos", a session summed `views_uniques` over 14 days of `daily.csv` and reported 33 unique visitors for obsidian-notes and DotNetRandomNameGenerator; the 2026-10-14 `snapshots/2026-10-14/summary.md` (GitHub's own 14-day uniques) says 24 and 22. Same mistake the 2026-10-11 session noted in agent memory only. Rule added to AGENTS.md so every tool sees it.
## [2026-10-17] note | "last 2 days" answered per day, CI subtracted

- Mark asked for the most popular repo over the last 2 days. Refreshed with `python repo_traffic.py` (today's UTC row was still empty), then read 2026-10-15 and 2026-10-16 per day from `daily.csv` and ran the CI-clone note script for each day. Per-day uniques can't be added into a two-day unique count (same visitor counts once per day), so the answer gave each day separately. brandwright's 400 clones / 61 uniques on 10-16 were almost all CI (30 Actions runs that day); everscout's 63 unique clones on 10-16 had no Actions runs, so they're probably plugin installs and updates.

## [2026-10-20] note | scripts/report.py for one-day popularity

- Mark asked for the most popular repos in the last 24 hours, then for scripts that make asking again cheaper. The by-hand route took a memory read, a snapshot, ad-hoc Python over `daily.csv` and the note CI script, which ran sequential gh calls and passed the Bash tool's 120 s timeout. Built `scripts/report.py` (plan [plans/2026-10-14-ci-clone-subtraction.md](../plans/2026-10-14-ci-clone-subtraction.md), now done): one command, snapshot once a day, latest complete UTC day, CI subtraction with the gh calls in 8 threads (18 s for 42 repos on 2026-10-19) and a per-day cache in `data/ci_checkouts.csv` (0.15 s on a second ask), about 1 KB of output. Same numbers as the hand run. Tests in `tests/test_report.py`.

## [2026-10-21] note | unity-agent clone spike has no traceable source

- Mark asked which site refers people to unity-agent after `scripts/report.py` showed 109 unique cloners (225 clones) on 2026-10-20 against 5 visitors. GitHub gives referrers only for page views, never for clones: `gh api repos/m4bwav/unity-agent/traffic/popular/referrers` returned just github.com (1 unique) for 14 days; the daily snapshots already store the same data under `referrers` in `data/snapshots/DAY/github.json`. Clone uniques per day 10-17..10-20: 13, 26, 11, 109; 0 stars, 0 forks. A GitHub code search found one outside mention (StarworksDev/Arcane, `docs/research/2026-10-05-arc-cli-research.md`). So the clones are probably directory or index crawlers or plugin installs; nothing in GitHub's data tells them apart. Open: a web search for listings of `m4bwav/unity-agent` (offered, not run).

## [2026-10-21] note | Dependabot sweep, pytest alert dismissed, lint false positive fixed

- Merged Dependabot PRs #9, #10, #11 (download-artifact 8.0.2, upload-artifact 7.0.2, ruff 0.17.0), all checks green. Dismissed alert 1 (CVE-2025-71176, pytest tmpdir handling, moderate) as tolerable risk: it hits only the `pytest==8.4.2; python_version < "3.10"` pin for the 3.9 test leg; the fix, 9.0.3, needs Python 3.10, and the 3.10+ pin is already 9.1.1. The alert comes back if 3.9 support is dropped and the pin stays. Reworded `notes/2026-10-11-codex-plugin-directory.md` so `everlast.py lint` stops reading a Codex convention (`.claude-plugin/marketplace.json`) as a dead path in this repo; lint clean.

## [2026-10-22] note | Last-24h popularity asked; packages are not in report.py

- Mark asked for his most popular repos and packages over the last 24 hours. `scripts/report.py` (day 2026-10-21 UTC) covers GitHub repos only: top visitors polywright, UniverseGenerator, roblox-agent (2 each); top real cloners obsidian-notes 49, roblox-agent 19, everwrite 11, markdown-plain-link-replacer 11 (78 clones were CI). Packages came by hand: npm `api.npmjs.org/downloads/point/last-day/<pkg>` returned day 2026-10-18 (npm's daily stats lag about four days); format-json-files 7, markdown-plain-link-replacer 4, the other four 1-2. NuGet publishes only all-time totals (no daily numbers): RandomNameGeneratorLibrary 4,008,682, JsonPrettyPrinter 314,182, IsImageUrlDotNet 4,826, CachingServiceWithAOPSupport 4,246. The npm search `maintainer:m4bwav` returned nothing, so names came from package-modernization's inventory. Possible addition: a package section in report.py that snapshots NuGet totals daily so a day's difference can be shown.

## [2026-10-26] note | Traffic updates require capture and dashboard rebuild

- A traffic update recorded a capture but left the static dashboard stale until a separate build. Updated [AGENTS.md](../../AGENTS.md) and [README.md](../../README.md): run `python scripts/dashboard.py capture --window 48h` (or the requested window), wait for it to finish, then `python scripts/dashboard.py build`. Verify recorded stats and the rebuilt page; report failures explicitly. A page-only rebuild does not need another capture.
- Both commands completed successfully on this machine during the update; build produced a nonempty `data/dashboard.html`. No source behavior changed, no extra capture was taken for this instruction change, and private traffic data stays gitignored.

## [2026-10-26] note | Open the traffic page after an update

- Extended the traffic-update rule in [AGENTS.md](../../AGENTS.md) and the usage in [README.md](../../README.md): after recording stats and rebuilding the dashboard, open `data/dashboard.html` in the user's browser and report launch failures explicitly. Opening the page is part of the update, not a separate follow-up request.

## [2026-10-29] build | Dashboard links and charts that follow the window

- Mark reported the charts ignore the window selector. Ran [plans/2026-10-28-dashboard-links-and-ranged-charts.md](../plans/2026-10-28-dashboard-links-and-ranged-charts.md) on branch feat/ranged-charts.
- `compute` now returns `start` (window_bounds start as a UTC stamp, null for all); package series carry `basis` (daily or captures). The page clips daily series by UTC day and capture series by timestamp, keeping the newest capture before the start as a baseline; under two points it says "not enough data in this window".
- `link_for` builds repo, registry and release links; `render_html(owner=...)` adds `url` to every row; build and serve take the owner from `repo_traffic.json` (no hardcoded owner). Sorting still runs on the data, not the markup.
- Tests: window start bounds, link URLs per registry, owner links and escaping (107 passed, 1 skipped). Checked in Chrome against real data: 24h/48h/7d/14d/30d/all charts draw 2/3/8/15/31/40 daily points, last shows the not-enough note, NuGet 7d starts at the baseline capture.
- Trap: a JS template literal split across a `+` line break broke the whole page while the Python tests stayed green; `node --check` on the extracted script caught it.

## 2026-11-01 - dashboard favicon

- dashboard.html has a favicon: a blue tile with three white bars, an inline SVG data URI in `<link rel="icon">`, so the page stays one self-contained file.
- test_html_is_self_contained used to ban every `<link>`; it now bans only links whose href is not a data: URI, and checks that the icon is there.

## 2026-11-03
- npm known totals (`1,234≥`) in `scripts/dashboard.py`: the sum of every day merged from the snapshots, a floor because history before 2026-09-24 is missing. Checked the 16 snapshots: 34 package-days were revised after first being read, every one upward, typically from 0, so npm's recent zeros are unpublished days and later-snapshot-wins is correct. The summary names the newest day with any npm count. Capturing at least every 14 days avoids losing days. npm's range API could backfill real history (not done; not asked).

## 2026-10-31
- Added skills/repo-traffic/SKILL.md (PR #19, #20): every stats request captures, builds and opens the dashboard, and explains raw vs CI cloners. User-level copy at ~/.claude/skills/repo-traffic (copy, re-copy after edits). Cause: a session outside the repo used report.py and never saw AGENTS.md.

## 2026-11-05
- 24h stats run (capture, build, open). Gap: capture does not track Steam Workshop. Director (item 3822329165) read by hand from the public Steam API: 58 subscribers, 77 lifetime, 20 favorites, 580 views. Earlier recorded subscribers: 56 on 2026-11-03. Possible next step: add Workshop as a capture source so mods land in metrics.csv.
- Dashboard: Mods tab beside Packages. Steam Workshop items in `workshop_items` (repo_traffic.json) are read at each capture into the snapshot's workshop.json and recorded in metrics.csv under source `workshop`, keyed by id so renames keep history; closes the gap above. No history before the first capture with it.
- Mods tab also tracks CurseForge (`curseforge_items`), for the minewright Bedrock add-on The Given (project 1773067). Downloads come from api.cfwidget.com because www.curseforge.com/api returned 403 and the official API needs a key; if the mirror goes, get a key.

## 2026-11-08, JSR downloads

- PR #26 merged: `jsr_packages` / `--jsr-packages` (`@scope/name`) counted from api.jsr.io downloads (npm_tarball + jsr_meta summed, 14 days and 30 days), summary table, downloads.csv registry `jsr`, dashboard daily registry linked to jsr.io. Help-text golden updated under E1 (Mark asked for the flag). Local repo_traffic.json now lists `@m4bwav/universe-generator`. Skill notes updated (installed skill is the same file).
- 2026-11-14: added Steam Workshop item 3837705778 (Nexus Prominence, Hank Raid map) to repo_traffic.json; found via profile 76561197988198474 myworkshopfiles?appid=488860. Only Director was tracked before.
- 2026-11-16: 48h capture; data/ci_checkouts.csv has no rows for cinewright/pixelwright/polywright/madnesswright in 11-14..16 although clones far exceed views, so CI share of those cloners is unverified (CI log may not be recording).
- 2026-11-19: traffic check (window last, 68 h). data/ci_checkouts.csv has no rows after 2026-11-04, so raw cloners can't be split into real vs CI; CI checkout collection needs a look.

- 2026-11-21: dashboard.py round 7 track 59: sparklines, fixed colours, missed-day gaps (covered_days/dense), check_metrics/check_daily, windowed +/- headers. Stars/forks deliberately not drop-checked (unstars are real). Dropped: real-cloner primary column, previous-window comparison, exception marks, compact numbers, layout moves, weekly bins, data-size warning, HTTP cache.
- 2026-11-23: dashboard data UI pass (Mark: loading indicators, paging, data-presentation best practices): filter, 25-row paging in URL hash, aria-sort buttons, sticky headers, empty states, generated stamp, light/dark, reduced motion, noscript tables (static_tables). Checked in Edge via Playwright at 390 and 1400 px (bundled chromium not installed; channel='msedge' works). Chart look unchanged.
- 2026-11-24: 48h capture. data/ci_checkouts.csv has no rows after 2026-11-04 for any repo, so high-cloner repos (polywright, sfxwright, cinewright) cannot be split into real vs CI; the CI checkout collector may have stopped.
- 2026-11-26: data/ci_checkouts.csv has no rows after 2026-11-04, so the 48h capture couldn't split raw clones into CI and real (roblox-agent 133, game-juice 120, polywright 67). The CI checkout collector looks stalled; check it.
