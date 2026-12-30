---
name: repo-traffic
description: Mark's GitHub repo traffic and package download stats with the local dashboard. Use whenever the user asks how their repos or packages are doing, for stats, traffic, visitors, clones, stars or downloads (npm, NuGet, PyPI, OpenUPM, JSR, GitHub releases), mod traffic (Steam Workshop, CurseForge), site or website traffic (Google Analytics), "package/repo/mod traffic", "since last check", "repo traffic update", "most popular repos", "how are my packages doing", or any window (24h, couple of days, week). Always ends with the dashboard rebuilt and opened.
---

# repo-traffic

The clone is `D:/m4bwa/Claude/Projects/Ai/repo-traffic`. The full rules are in its `AGENTS.md`, under "Answering ...".

## Every stats request: capture, build, open

1. `python scripts/dashboard.py capture --window <w>` from the clone. Pick `<w>` from the request: `24h`, `48h` (the default for "since last check", "lately" or "couple of days"), `7d` or `all`. Use `last` only when the previous capture was more than a day ago, because a capture taken earlier the same day leaves it empty.
2. `python scripts/dashboard.py build`
3. Open `data/dashboard.html` in the browser (`start "" "D:/m4bwa/Claude/Projects/Ai/repo-traffic/data/dashboard.html"`).
4. The dashboard and the capture show raw cloners, CI checkouts included. For every repo with a big cloner count, check `data/ci_checkouts.csv` (or report.py's CI column) and say how many are real and how many are CI, so a large raw number never goes unexplained. Only `scripts/report.py` fills that cache, one day per run; captures never do. If its last date is older than yesterday, backfill every missing day before answering: `python scripts/report.py --day <YYYY-MM-DD> --no-refresh --top 1` for each one. Never answer with "CI share unverified".
5. Paste the capture's tables (repos, packages, mods, sites) with a few lines of commentary, and name any source whose read failed. End the reply with `file:///D:/m4bwa/Claude/Projects/Ai/repo-traffic/data/dashboard.html`.

`scripts/report.py` gives only a one-day top-ten. Use it only when the user asks for exactly one day, and still do steps 2 to 5.

Never write ad hoc Python over `data/*.csv`, or query GitHub, npm or NuGet directly, for these answers: numbers fetched that way are not recorded. If capture, build or opening the page fails, say so.

## Mods (Steam Workshop, CurseForge)

Mods appear on the dashboard's Mods tab only when listed in `repo_traffic.json` (`workshop_items`, `curseforge_items`). Before every capture, check for Workshop items that aren't listed yet. Find them through the creator id of any listed item, then run:
`Invoke-RestMethod -Method Post https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/ -Body @{itemcount=1;'publishedfileids[0]'='<id>'}` gives `.creator`, and the ids on `https://steamcommunity.com/profiles/<creator>/myworkshopfiles/?numperpage=30` (`filedetails/?id=(\d+)`) are his items. Add any missing ids, then capture. Mark's Steam id is 76561197988198474. His mods span Garry's Mod, People Playground and MADNESS: Project Nexus. Hidden or friends-only items don't show on the public page, so ask him for those ids.

## Sites (Google Analytics)

Website traffic appears on the Sites tab and in the capture's Sites table when `ga4_properties` and `ga4_quota_project` are set in `repo_traffic.json`. Capture gets a token from `gcloud auth application-default print-access-token`. `ga4 read failed: gcloud gave no token` means the sign-in expired: Mark reruns `gcloud auth application-default login --scopes="https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/analytics.readonly"`. Google refuses that scope to gcloud's own client, so add `--client-id-file=<Desktop OAuth client JSON>`. While that client's consent screen is in Testing, Google expires the sign-in after 7 days; publishing the app (In production) removes that limit. After a failed read, the capture's Sites table holds only days saved by earlier captures: say so. `HTTP 403 PERMISSION_DENIED` means the API is off in the quota project or the account lacks Viewer on the property. Don't run the sign-in yourself; give Mark the command.

## JSR packages

JSR packages are counted only when named in `jsr_packages` in `repo_traffic.json` (as `@scope/name`; JSR cannot list a publisher's packages). When Mark publishes a new JSR package, add it there. The count sums JSR's two download kinds, `npm_tarball` and `jsr_meta`. A new package with no downloads reads 0, not a failure. To check one package by hand without recording it, use `curl https://api.jsr.io/scopes/<scope>/packages/<name>/downloads`, but stats answers still go through capture.
