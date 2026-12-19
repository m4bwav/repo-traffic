"""Record every snapshot with a timestamp and show the change over any window, in the console or a local page.

    python scripts/dashboard.py capture [--window 48h] [--top 10] [--no-snapshot]
    python scripts/dashboard.py summary [--window 48h] [--top 10]
    python scripts/dashboard.py serve [--port 8765] [--no-open]
    python scripts/dashboard.py build

- capture takes a snapshot (repo_traffic.py, a few minutes), records it and prints the summary.
- Recording adds each snapshot folder once to data/metrics.csv (one row per number, keyed by the UTC time its
  packages.json was written), so runs from the scheduled task or report.py are recorded too and the first run
  backfills every snapshot already saved. A second run on the same day overwrites that day's folder: record
  (capture, summary, serve, build all do) before running repo_traffic.py directly again the same day.
- Windows: Nh, Nd, last (since the previous capture), all. Repo views and clones and npm, PyPI and OpenUPM downloads
  come from daily counts (UTC days from the window's start day on); NuGet and release asset downloads, stars and
  forks are the latest capture minus the newest capture at or before the window's start.
- npm known totals add up every day ever saved, so they are floors (shown as 1,234≥): history before the first
  snapshot is missing. npm publishes a day late and reads 0 until then, sometimes for days; a later snapshot's count
  replaces the earlier one, so totals catch up. summary prints the last day with npm counts.
- Mods: Steam Workshop items listed as workshop_items in repo_traffic.json are read at each capture from Steam's
  public API (no key) into the snapshot's workshop.json; CurseForge projects in curseforge_items likewise through
  api.cfwidget.com (a third-party mirror; CurseForge's own API needs a key) into curseforge.json. Neither has daily
  counts, so changes are between captures.
- Sites: GA4 properties listed as ga4_properties in repo_traffic.json are read at each capture from the Google
  Analytics Data API into the snapshot's ga4.json (last 14 days: a daily series per host, 14-day uniques per host,
  top pages, top sources). The token comes from `gcloud auth application-default print-access-token` and its
  quota is billed to ga4_quota_project; nothing secret is stored. Daily counts merge across snapshots, later wins.
- serve listens on 127.0.0.1 only; build writes data/dashboard.html. Everything stays in the data folder (gitignored).
"""

import argparse
import csv
import datetime as dt
import html
import json
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import repo_traffic as rt  # noqa: E402

METRICS_HEADER = ["captured_at", "source", "name", "metric", "value"]
DAILY_REGISTRIES = ("npm", "pypi", "openupm", "jsr")
WINDOWS = ["last", "24h", "48h", "7d", "14d", "30d", "all"]
LABELS = {
    "last": "Since last capture",
    "24h": "24 hours",
    "48h": "48 hours",
    "7d": "7 days",
    "14d": "14 days",
    "30d": "30 days",
    "all": "All recorded",
}
STAMP = "%Y-%m-%dT%H:%M:%SZ"
# One colour per repo or package name, the same in every table, sparkline and chart (fixed, not by rank).
PALETTE = ["#5b9cff", "#f0a050", "#6fd38a", "#c792ea", "#e0c060", "#4fc1c9", "#e07aa0", "#a0a8b8"]
CUMULATIVE = {("nuget", "total"), ("github", "release_downloads"), ("workshop", "lifetime_subscribers")}
CUMULATIVE.add(("curseforge", "downloads"))
DAILY_CEILING = 100_000  # a daily count above this is a bad read, not traffic
GITHUB_DAYS = 14  # each capture holds the 14 days up to it


def delta_head(window):
    """The +/- column header naming its window, so a change is never read without its span."""
    return "+/- " + {"last": "since last", "all": "all"}.get(window, window)


def colours(names):
    return {n: PALETTE[i % len(PALETTE)] for i, n in enumerate(sorted(set(names)))}


def load_config():
    cfg_path = ROOT / "repo_traffic.json"
    return json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}


def data_folder():
    return ROOT / load_config().get("data", "data")


def config_owner():
    """The GitHub owner from repo_traffic.json, or None (repo names are then shown without links)."""
    return load_config().get("owner") or None


WORKSHOP_API = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
WORKSHOP_URL = "https://steamcommunity.com/sharedfiles/filedetails/?id=%s"
WORKSHOP_METRICS = {
    "subscribers": "subscriptions",
    "lifetime_subscribers": "lifetime_subscriptions",
    "favorites": "favorited",
    "views": "views",
}
CURSEFORGE_API = "https://api.cfwidget.com/%s"
MOD_SOURCES = {"workshop": "steam", "curseforge": "curseforge"}
MOD_METRICS = {"workshop": list(WORKSHOP_METRICS), "curseforge": ["downloads"]}
ALL_MOD_METRICS = [*WORKSHOP_METRICS, "downloads"]
GA4_API = "https://analyticsdata.googleapis.com/v1beta/properties/%s:batchRunReports"
GA4_METRICS = {"screenPageViews": "views", "activeUsers": "users", "sessions": "sessions"}
GA4_TOP = 25
REGISTRY_URLS = {
    "npm": "https://www.npmjs.com/package/%s",
    "nuget": "https://www.nuget.org/packages/%s",
    "pypi": "https://pypi.org/project/%s/",
    "openupm": "https://openupm.com/packages/%s/",
    "jsr": "https://jsr.io/%s",
}


def link_for(kind, row, owner):
    """The page a repo or package row links to, or None."""
    if kind == "mods":
        return row.get("page") or WORKSHOP_URL % row["id"].split("/")[-1]
    if kind == "sites":
        return "https://%s" % row["name"]
    if kind == "repos":
        return "https://github.com/%s/%s" % (owner, row["name"]) if owner else None
    if row["registry"] == "github-release":
        return "https://github.com/%s/%s/releases" % (owner, row["name"]) if owner else None
    url = REGISTRY_URLS.get(row["registry"])
    return url % row["name"] if url else None


def stamp(path):
    return dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).strftime(STAMP)


def parse_stamp(s):
    return dt.datetime.strptime(s, STAMP).replace(tzinfo=dt.timezone.utc)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def snapshot_dirs(data):
    root = data / "snapshots"
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir() if (p / "github.json").exists() and (p / "packages.json").exists())


def snapshot_rows(snapdir):
    g, p = read_json(snapdir / "github.json"), read_json(snapdir / "packages.json")
    rows = []
    for name, d in g.items():
        rows += [
            ("github", name, "stars", d["stars"]),
            ("github", name, "forks", d["forks"]),
            ("github", name, "release_downloads", rt.release_total(d)),
        ]
        for kind in ("views", "clones"):
            if d.get(kind):
                rows += [
                    ("github", name, kind + "_14d", d[kind]["count"]),
                    ("github", name, kind + "_uniques_14d", d[kind]["uniques"]),
                ]
    for reg in DAILY_REGISTRIES:
        for name, d in p.get(reg, {}).items():
            rows += [
                (reg, name, "last_14_days", sum(x["downloads"] for x in d["daily"])),
                (reg, name, "last_month", d["last_month"]),
            ]
    for name, d in p.get("nuget", {}).items():
        rows.append(("nuget", name, "total", d["total"]))
        if d.get("last_6_weeks") is not None:
            rows.append(("nuget", name, "last_6_weeks", d["last_6_weeks"]))
    for source, metrics in MOD_METRICS.items():
        path = snapdir / (source + ".json")
        if path.exists():
            for item, d in read_json(path).items():
                rows += [(source, item, metric, d[metric]) for metric in metrics]
    path = snapdir / "ga4.json"
    if path.exists():
        for prop in read_json(path).values():
            for host, d in prop["hosts"].items():
                rows += [("ga4", host, m + "_14d", d[m]) for m in GA4_METRICS.values()]
    return rows


def record(data):
    """Add every snapshot folder not yet in metrics.csv; returns the capture stamps added."""
    data.mkdir(parents=True, exist_ok=True)
    path = data / "metrics.csv"
    seen = set()
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            seen = {r["captured_at"] for r in csv.DictReader(f)}
    added = []
    new = not path.exists() or not path.stat().st_size
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(METRICS_HEADER)
        for snapdir in snapshot_dirs(data):
            at = stamp(snapdir / "packages.json")
            if at in seen:
                continue
            try:
                rows = snapshot_rows(snapdir)
            except (ValueError, KeyError, TypeError):
                continue  # half-written or unknown shape; a later run records the folder once it is whole
            w.writerows([at, *row] for row in rows)
            seen.add(at)
            added.append(at)
    return added


def load_metrics(data):
    series = {}
    path = data / "metrics.csv"
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                key = (r["source"], r["name"], r["metric"])
                series.setdefault(key, []).append((r["captured_at"], int(float(r["value"]))))
    for s in series.values():
        s.sort()
    captures = sorted({t for s in series.values() for t, _ in s})
    return captures, series


def check_metrics(data):
    """Problems in metrics.csv: duplicate (capture, source, name, metric) rows, a cumulative count that fell
    between captures, a negative value. Stars and forks may fall (unstars), so they are not checked."""
    path = data / "metrics.csv"
    if not path.exists():
        return []
    seen, dups, series = set(), 0, {}
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            key = (r["captured_at"], r["source"], r["name"], r["metric"])
            dups += key in seen
            seen.add(key)
            series.setdefault(key[1:], []).append((key[0], int(float(r["value"]))))
    out = ["%d duplicate rows in metrics.csv" % dups] if dups else []
    for (src, name, metric), s in sorted(series.items()):
        s.sort()
        if any(v < 0 for _, v in s):
            out.append("%s %s %s is negative" % (src, name, metric))
        if (src, metric) in CUMULATIVE:
            out += [
                "%s %s %s fell %s -> %s (%s)" % (src, name, metric, a, b, t)
                for (_, a), (t, b) in zip(s, s[1:])
                if b < a
            ]
    return out


def check_daily(repo_daily, package_daily):
    """Daily counts above DAILY_CEILING or below zero: flagged, not charted as traffic."""
    out = []
    for name, days in sorted(repo_daily.items()):
        out += ["%s views/clones on %s out of range" % (name, d) for d, v in sorted(days.items()) if bad_count(v)]
    for (reg, name), days in sorted(package_daily.items()):
        out += ["%s %s downloads on %s out of range" % (reg, name, d) for d, v in sorted(days.items()) if bad_count(v)]
    return out


def bad_count(v):
    vals = v if isinstance(v, tuple) else (v,)
    return any(x < 0 or x > DAILY_CEILING for x in vals)


def covered_days(captures):
    """UTC days some capture's 14-day window saw; a day outside every window was missed, not quiet."""
    out = set()
    for c in captures:
        day = parse_stamp(c).date()
        out |= {(day - dt.timedelta(days=i)).isoformat() for i in range(GITHUB_DAYS)}
    return out


def dense(points, covered):
    """[[day, value]] with every calendar day between the first and last: a seen day without a count is 0,
    a day no capture saw is None, which the page draws as a gap rather than a drop to zero."""
    have = dict(points)
    if not have:
        return []
    d, last = dt.date.fromisoformat(min(have)), dt.date.fromisoformat(max(have))
    out = []
    while d <= last:
        k = d.isoformat()
        out.append([k, have.get(k, 0 if k in covered else None)])
        d += dt.timedelta(days=1)
    return out


def load_repo_daily(data):
    out = {}
    path = data / "daily.csv"
    if path.exists():
        with path.open(newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                keys = ("views", "views_uniques", "clones", "clones_uniques")
                out.setdefault(r["repo"], {})[r["date"][:10]] = tuple(int(r[k] or 0) for k in keys)
    return out


def load_package_daily(data):
    """{(registry, name): {day: downloads}}, merged over every snapshot; a later snapshot wins a day."""
    out = {}
    for snapdir in snapshot_dirs(data):
        try:
            p = read_json(snapdir / "packages.json")
        except ValueError:
            continue
        for reg in DAILY_REGISTRIES:
            for name, d in p.get(reg, {}).items():
                days = out.setdefault((reg, name), {})
                for x in d.get("daily", []):
                    days[x["day"][:10]] = x["downloads"]
    return out


def ga4_snapshots(data):
    """(snapshot folder, its ga4.json) for every snapshot that has one, oldest first."""
    out = []
    for snapdir in snapshot_dirs(data):
        path = snapdir / "ga4.json"
        if path.exists():
            try:
                out.append((snapdir, read_json(path)))
            except ValueError:
                continue
    return out


def load_site_daily(data):
    """{host: {day: (views, users, sessions)}}, merged over every snapshot; a later snapshot wins a day."""
    out = {}
    for _, g in ga4_snapshots(data):
        for prop in g.values():
            for host, d in prop.get("hosts", {}).items():
                days = out.setdefault(host, {})
                for x in d.get("daily", []):
                    days[x["day"]] = tuple(x[m] for m in GA4_METRICS.values())
    return out


def site_tops(data):
    """Top pages and top sources from the newest snapshot with a ga4.json, each sorted and cut to GA4_TOP."""
    snaps = ga4_snapshots(data)
    if not snaps:
        return [], []
    pages, sources = [], []
    for prop in snaps[-1][1].values():
        pages += prop.get("pages", [])
        sources += prop.get("sources", [])
    pages.sort(key=lambda r: (-r["views"], r["host"], r["path"]))
    sources.sort(key=lambda r: (-r["sessions"], r["source"]))
    return pages[:GA4_TOP], sources[:GA4_TOP]


def value_at(points, at):
    v = None
    for t, x in points:
        if t > at:
            break
        v = x
    return v


def window_bounds(window, captures, now):
    """(start of the window or None for all, the capture deltas are measured from)."""
    first = captures[0] if captures else None
    if window == "all":
        return None, first
    if window == "last":
        base = captures[-2] if len(captures) > 1 else first
        return (parse_stamp(base) if base else now), base
    m = re.fullmatch(r"(\d+)([hd])", window or "")
    if not m:
        raise ValueError("window must be Nh, Nd, last or all, not %r" % window)
    start = now - dt.timedelta(**{"hours" if m[2] == "h" else "days": int(m[1])})
    return start, max((c for c in captures if parse_stamp(c) <= start), default=first)


def mod_details(data):
    """Each mod's newest title and page by (source, id); metrics key on the id so a rename keeps its history."""
    details = {}
    for snapdir in snapshot_dirs(data):
        for source in MOD_SOURCES:
            path = snapdir / (source + ".json")
            if path.exists():
                details.update({(source, item): d for item, d in read_json(path).items()})
    return details


def compute(data, window, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    captures, series = load_metrics(data)
    start, base = window_bounds(window, captures, now)
    latest = captures[-1] if captures else None
    start_day = start.date().isoformat() if start else ""

    def current(key):
        s = series.get(key)
        return value_at(s, latest) if s else None

    def delta(key):
        s = series.get(key)
        if not s or latest is None:
            return None
        a, b = value_at(s, base), value_at(s, latest)
        return None if b is None else b - (s[0][1] if a is None else a)

    repo_daily = load_repo_daily(data)
    repos = []
    for name in sorted(set(repo_daily) | {k[1] for k in series if k[0] == "github"}):
        days = [v for d, v in repo_daily.get(name, {}).items() if d >= start_day]
        row = {
            "name": name,
            "visitors": sum(v[1] for v in days),
            "views": sum(v[0] for v in days),
            "cloners": sum(v[3] for v in days),
            "clones": sum(v[2] for v in days),
            "stars": current(("github", name, "stars")),
            "stars_delta": delta(("github", name, "stars")),
            "forks_delta": delta(("github", name, "forks")),
        }
        if row["views"] or row["clones"] or row["stars_delta"] or row["forks_delta"]:
            repos.append(row)
    repos.sort(key=lambda r: (-r["visitors"], -r["views"], -r["cloners"], r["name"]))

    packages = []
    npm_through = ""
    for (reg, name), days in load_package_daily(data).items():
        n = sum(v for d, v in days.items() if d >= start_day)
        row = {"registry": reg, "name": name, "downloads": n, "total": None, "through": max(days, default="")}
        if reg == "npm":
            row.update(total=sum(days.values()), floor=True)
            npm_through = max([npm_through] + [d for d, v in days.items() if v])
        packages.append(row)
    for (src, name, metric), _ in series.items():
        if (src, metric) == ("nuget", "total") or (src, metric) == ("github", "release_downloads"):
            total = current((src, name, metric))
            if src == "github" and not total:
                continue
            reg = "nuget" if src == "nuget" else "github-release"
            d = delta((src, name, metric))
            packages.append({"registry": reg, "name": name, "downloads": d, "total": total, "through": latest})
    packages.sort(key=lambda r: (-(r["downloads"] or 0), -(r["total"] or 0), r["registry"], r["name"]))

    details = mod_details(data)
    mods = []
    for source, item in sorted({k[:2] for k in series if k[0] in MOD_SOURCES}):
        d = details.get((source, item), {})
        row = {
            "id": "%s/%s" % (source, item),
            "registry": MOD_SOURCES[source],
            "name": d.get("title") or item,
            "page": d.get("url"),
        }
        for metric in ALL_MOD_METRICS:
            row[metric] = current((source, item, metric))
            row[metric + "_delta"] = delta((source, item, metric))
        mods.append(row)
    mods.sort(key=lambda r: (-(r["subscribers"] or 0), -(r["downloads"] or 0), r["name"]))

    sites = []
    for host, days in sorted(load_site_daily(data).items()):
        vals = [v for d, v in days.items() if d >= start_day]
        row = {
            "name": host,
            "visitors": sum(v[1] for v in vals),
            "views": sum(v[0] for v in vals),
            "sessions": sum(v[2] for v in vals),
            "users_14d": current(("ga4", host, "users_14d")),
        }
        if row["views"] or row["sessions"]:
            sites.append(row)
    sites.sort(key=lambda r: (-r["visitors"], -r["views"], r["name"]))
    top_pages, top_sources = site_tops(data)

    span = (parse_stamp(latest) - parse_stamp(base)).total_seconds() / 3600 if latest and base else 0.0
    return {
        "window": window,
        "start": start.strftime(STAMP) if start else None,
        "label": LABELS.get(window, window),
        "now": now.strftime(STAMP),
        "start_day": start_day or "the first day recorded",
        "base": base,
        "latest": latest,
        "span_hours": round(span, 1),
        "captures": len(captures),
        "npm_through": npm_through,
        "repos": repos,
        "packages": packages,
        "mods": mods,
        "sites": sites,
        "top_pages": top_pages,
        "top_sources": top_sources,
    }


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return out + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]


def num(v, sign=False):
    if v is None:
        return "-"
    return ("+" if sign and v > 0 else "") + "{:,}".format(v)


def summary_text(w, top=10):
    if not w["latest"]:
        return "nothing recorded yet: run python scripts/dashboard.py capture"
    out = [
        "Window %s: daily counts from %s (UTC); capture deltas %s -> %s (%s h; %d captures recorded)"
        % (w["window"], w["start_day"], w["base"], w["latest"], w["span_hours"], w["captures"]),
        "",
        "Repos:",
    ]
    out += table(
        ["#", "repo", "visitors*", "views", "cloners*", "clones", "stars", "stars " + delta_head(w["window"])],
        [
            (
                i,
                r["name"],
                r["visitors"],
                r["views"],
                r["cloners"],
                r["clones"],
                num(r["stars"]),
                num(r["stars_delta"], True),
            )
            for i, r in enumerate(w["repos"][:top], 1)
        ],
    )
    out += ["* daily uniques added up: someone seen on two days counts twice", "", "Packages:"]
    out += table(
        ["#", "registry", "package", "downloads", "known total", "basis"],
        [
            (
                i,
                p["registry"],
                p["name"],
                num(p["downloads"]),
                total_text(p),
                "daily" if p["registry"] in DAILY_REGISTRIES else "captures",
            )
            for i, p in enumerate([p for p in w["packages"] if p["downloads"]][:top], 1)
        ],
    )
    out.append("NuGet totals update in batches (flat for days, then a jump), so short-window NuGet deltas are lumpy")
    if w["npm_through"]:
        out.append(
            "npm totals with ≥ are what was recorded, counted through %s; recent days can still fill in"
            % w["npm_through"]
        )
    if w["span_hours"] == 0:
        out.append("(only one capture in range, so NuGet, release and star changes read as 0; capture again later)")
    if w["mods"]:
        out += ["", "Mods (changes are between captures):"]
        out += table(
            [
                "#",
                "platform",
                "mod",
                "subscribers",
                delta_head(w["window"]),
                "downloads",
                delta_head(w["window"]),
                "lifetime",
                "favorites",
                "views",
                "views " + delta_head(w["window"]),
            ],
            [
                (
                    i,
                    m["registry"],
                    m["name"],
                    num(m["subscribers"]),
                    num(m["subscribers_delta"], True),
                    num(m["downloads"]),
                    num(m["downloads_delta"], True),
                    num(m["lifetime_subscribers"]),
                    num(m["favorites"]),
                    num(m["views"]),
                    num(m["views_delta"], True),
                )
                for i, m in enumerate(w["mods"][:top], 1)
            ],
        )
    if w["sites"]:
        out += ["", "Sites (Google Analytics):"]
        out += table(
            ["#", "site", "visitors*", "views", "sessions", "14-day users"],
            [
                (i, r["name"], num(r["visitors"]), num(r["views"]), num(r["sessions"]), num(r["users_14d"]))
                for i, r in enumerate(w["sites"][:top], 1)
            ],
        )
        out.append("* daily active users added up; 14-day users is GA4's own unique count from the latest capture")
    if w["top_pages"]:
        out += ["", "Top pages (latest capture, 14 days):"]
        out += table(
            ["#", "site", "page", "views", "users"],
            [
                (i, r["host"], r["path"], num(r["views"]), num(r["users"]))
                for i, r in enumerate(w["top_pages"][:top], 1)
            ],
        )
    if w["top_sources"]:
        out += ["", "Top sources (latest capture, 14 days):"]
        out += table(
            ["#", "source / medium", "sessions", "users"],
            [(i, r["source"], num(r["sessions"]), num(r["users"])) for i, r in enumerate(w["top_sources"][:top], 1)],
        )
    return "\n".join(out)


def total_text(p):
    return num(p["total"]) + ("≥" if p.get("floor") else "")


def series_payload(data):
    captures, series = load_metrics(data)
    covered = covered_days(captures)
    repos, totals = {}, {}
    for name, days in load_repo_daily(data).items():
        ordered = sorted(days.items())
        repos[name] = {
            "views": dense([[d, v[0]] for d, v in ordered], covered),
            "clones": dense([[d, v[2]] for d, v in ordered], covered),
        }
        for d, v in ordered:
            t = totals.setdefault(d, [0, 0])
            t[0] += v[0]
            t[1] += v[2]
    packages = {
        "%s/%s" % k: {"label": "downloads per day", "basis": "daily", "points": dense(days.items(), covered)}
        for k, days in load_package_daily(data).items()
    }
    for (src, name, metric), s in series.items():
        if (src, metric) not in (("nuget", "total"), ("github", "release_downloads")):
            continue
        pts = []
        for (ta, va), (tb, vb) in zip(s, s[1:]):
            hours = (parse_stamp(tb) - parse_stamp(ta)).total_seconds() / 3600
            if hours > 0:
                pts.append([tb, round((vb - va) * 24 / hours, 1)])
        reg = "nuget" if src == "nuget" else "github-release"
        packages["%s/%s" % (reg, name)] = {
            "label": "downloads per day between captures",
            "basis": "captures",
            "points": pts,
        }
    mods = {}
    for (src, name, metric), s in series.items():
        if (src, metric) in (("workshop", "subscribers"), ("curseforge", "downloads")):
            mods["%s/%s" % (src, name)] = {
                "label": metric + " at each capture",
                "name": metric,
                "basis": "captures",
                "points": [list(q) for q in s],
            }
    sites = {
        host: {
            k: dense([[d, v[i]] for d, v in sorted(days.items())], set(days))
            for i, k in enumerate(GA4_METRICS.values())
        }
        for host, days in load_site_daily(data).items()
    }
    t = sorted(totals.items())
    return {
        "sites": sites,
        "repos": repos,
        "packages": packages,
        "mods": mods,
        "any": bool(totals or packages),
        "totals": {
            "views": dense([[d, v[0]] for d, v in t], covered),
            "clones": dense([[d, v[1]] for d, v in t], covered),
        },
    }


NOSCRIPT_COLS = {
    "repos": [
        ("name", "Repo"),
        ("visitors", "Visitors"),
        ("views", "Views"),
        ("cloners", "Cloners"),
        ("clones", "Clones"),
        ("stars", "Stars"),
    ],
    "packages": [("registry", "Registry"), ("name", "Package"), ("downloads", "Downloads"), ("total", "Total")],
    "mods": [("registry", "Platform"), ("name", "Mod"), ("subscribers", "Subscribers"), ("downloads", "Downloads")],
    "sites": [("name", "Site"), ("visitors", "Visitors"), ("views", "Views"), ("sessions", "Sessions")],
}


def static_tables(w, limit=50):
    """Plain HTML tables of one window for readers without JavaScript (first `limit` rows of each)."""
    out = [
        '<noscript><p class="meta">JavaScript is off: showing %s, first %d rows of each table, without filter, '
        "sorting, paging or charts.</p>" % (html.escape(w["label"]), limit)
    ]
    for kind, cols in NOSCRIPT_COLS.items():
        rows = w.get(kind, [])
        out.append("<h2>%s</h2>" % kind.capitalize())
        if not rows:
            out.append('<p class="muted">No %s in this window.</p>' % kind)
            continue
        head = "".join(
            '<th scope="col"%s>%s</th>' % (' class="l"' if c in ("name", "registry") else "", t) for c, t in cols
        )
        body = "".join(
            "<tr>%s</tr>"
            % "".join(
                '<td class="l">%s</td>' % html.escape(str(r.get(c) or ""))
                if c in ("name", "registry")
                else "<td>%s</td>" % num(r.get(c))
                for c, _ in cols
            )
            for r in rows[:limit]
        )
        more = '<p class="muted">Showing 1-%d of %d.</p>' % (min(limit, len(rows)), len(rows))
        out.append('<div class="wrap"><table><tr>%s</tr>%s</table></div>%s' % (head, body, more))
    return "".join(out) + "</noscript>"


def render_html(data, live=False, now=None, owner=None):
    windows = {w: compute(data, w, now) for w in WINDOWS}
    names = {r["name"] for w in windows.values() for kind in ("repos", "packages", "mods", "sites") for r in w[kind]}
    palette = colours(names)
    for w in windows.values():
        w["delta_head"] = delta_head(w["window"])
        for kind in ("repos", "packages", "mods", "sites"):
            for row in w[kind]:
                row["url"] = link_for(kind, row, owner)
                row["color"] = palette[row["name"]]
    payload = {
        "windows": windows,
        "checks": problems(data),
        "order": WINDOWS,
        "labels": LABELS,
        "default_window": "48h",
        "series": series_payload(data),
        "generated_at": (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    blob = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    return (
        PAGE.replace("__NOSCRIPT__", static_tables(windows["48h"]))
        .replace("__DATA__", blob)
        .replace("__LIVE__", "true" if live else "false")
    )


def problems(data):
    return check_metrics(data) + check_daily(load_repo_daily(data), load_package_daily(data))


def print_problems(data):
    for line in problems(data):
        print("check: " + line)


def snapshot_now():
    """Run repo_traffic.py once; an error line, or None. Exit 1 is a partial run whose files are still written."""
    r = subprocess.run([sys.executable, str(ROOT / "repo_traffic.py")], capture_output=True, text=True, **rt.NO_WINDOW)
    return None if r.returncode == 0 else "snapshot exited %d; see data/run.log" % r.returncode


def fetch_workshop(items):
    """Public Steam details for these Workshop ids: {id: {title, the WORKSHOP_METRICS counts}}."""
    form = [("itemcount", len(items))] + [("publishedfileids[%d]" % i, x) for i, x in enumerate(items)]
    req = urllib.request.Request(WORKSHOP_API, urllib.parse.urlencode(form).encode(), {"User-Agent": "repo-traffic"})
    with urllib.request.urlopen(req, timeout=30) as r:
        details = json.load(r)["response"]["publishedfiledetails"]
    out = {}
    for d in details:
        if d.get("result") == 1:
            out[d["publishedfileid"]] = {
                "title": d.get("title"),
                **{metric: d.get(field, 0) for metric, field in WORKSHOP_METRICS.items()},
            }
    return out


def fetch_curseforge(items):
    """Public CurseForge details for these project ids, through the cfwidget mirror."""
    out = {}
    for item in items:
        req = urllib.request.Request(CURSEFORGE_API % item, headers={"User-Agent": "repo-traffic"})
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
        out[item] = {"title": d.get("title"), "url": d["urls"]["project"], "downloads": d["downloads"]["total"]}
    return out


def snapshot_mods(data):
    """Write each mod source's file into the newest snapshot; an error line, or None. A failed read leaves no file."""
    dirs = snapshot_dirs(data)
    errors = []
    for source, key, fetch in (
        ("workshop", "workshop_items", fetch_workshop),
        ("curseforge", "curseforge_items", fetch_curseforge),
    ):
        items = [str(x) for x in load_config().get(key, [])]
        if not items or not dirs:
            continue
        path = dirs[-1] / (source + ".json")
        path.unlink(missing_ok=True)
        try:
            path.write_text(json.dumps(fetch(items), indent=1), encoding="utf-8")
        except (OSError, ValueError, KeyError) as e:
            errors.append("%s read failed: %s" % (source, e))
    return "; ".join(errors) or None


def ga4_token():
    """An access token from gcloud's application-default sign-in; RuntimeError when gcloud is missing or signed out."""
    exe = shutil.which("gcloud")
    if not exe:
        raise RuntimeError("gcloud not found on PATH")
    r = subprocess.run(
        [exe, "auth", "application-default", "print-access-token"], capture_output=True, text=True, **rt.NO_WINDOW
    )
    token = r.stdout.strip()
    if r.returncode or not token:
        raise RuntimeError(
            "gcloud gave no token (run gcloud auth application-default login): %s" % r.stderr.strip()[:200]
        )
    return token


def ga4_request(dims, order=None, limit=10000):
    req = {
        "dateRanges": [{"startDate": "%ddaysAgo" % (GITHUB_DAYS - 1), "endDate": "today"}],
        "dimensions": [{"name": d} for d in dims],
        "metrics": [{"name": m} for m in GA4_METRICS],
        "limit": limit,
    }
    if order:
        req["orderBys"] = [{"metric": {"metricName": order}, "desc": True}]
    return req


GA4_REQUESTS = [
    ga4_request(["date", "hostName"]),
    ga4_request(["hostName"]),
    ga4_request(["hostName", "pagePath"], "screenPageViews", GA4_TOP),
    ga4_request(["sessionSourceMedium"], "sessions", GA4_TOP),
]


def ga4_rows(report):
    """[(dimension values, {views, users, sessions})] from one GA4 report."""
    out = []
    for r in report.get("rows", []):
        dims = [d["value"] for d in r["dimensionValues"]]
        heads = report["metricHeaders"]
        vals = {GA4_METRICS[h["name"]]: int(float(v["value"])) for h, v in zip(heads, r["metricValues"])}
        out.append((dims, vals))
    return out


def fetch_ga4(prop, project, token):
    """One property's last 14 days: {hosts: {host: {views, users, sessions, daily}}, pages, sources}."""
    body = json.dumps({"requests": GA4_REQUESTS}).encode()
    headers = {
        "Authorization": "Bearer " + token,
        "x-goog-user-project": project,
        "Content-Type": "application/json",
        "User-Agent": "repo-traffic",
    }
    req = urllib.request.Request(GA4_API % prop, body, headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        daily, totals, pages, sources = json.load(r)["reports"]
    hosts = {}
    for (host,), vals in ga4_rows(totals):
        hosts[host] = {**vals, "daily": []}
    for (day, host), vals in ga4_rows(daily):
        d = hosts.setdefault(host, {**{m: 0 for m in GA4_METRICS.values()}, "daily": []})
        d["daily"].append({"day": "%s-%s-%s" % (day[:4], day[4:6], day[6:8]), **vals})
    for d in hosts.values():
        d["daily"].sort(key=lambda x: x["day"])
    return {
        "hosts": hosts,
        "pages": [{"host": h, "path": p, **v} for (h, p), v in ga4_rows(pages)],
        "sources": [{"source": s, **v} for (s,), v in ga4_rows(sources)],
    }


def ga4_error(e):
    """The status word of a Google error reply (PERMISSION_DENIED and the like), never the body."""
    try:
        return json.loads(e.read().decode("utf-8", "replace"))["error"]["status"]
    except (ValueError, KeyError, TypeError, OSError):
        return e.reason


def snapshot_ga4(data):
    """Write ga4.json into the newest snapshot; an error line, or None. A failed read leaves no file."""
    cfg = load_config()
    props = [str(x) for x in cfg.get("ga4_properties", [])]
    dirs = snapshot_dirs(data)
    if not props or not dirs:
        return None
    path = dirs[-1] / "ga4.json"
    path.unlink(missing_ok=True)
    try:
        if not cfg.get("ga4_quota_project"):
            raise RuntimeError("ga4_quota_project is not set in repo_traffic.json")
        token = ga4_token()
        out = {prop: fetch_ga4(prop, cfg["ga4_quota_project"], token) for prop in props}
    except urllib.error.HTTPError as e:
        return "ga4 read failed: HTTP %d %s" % (e.code, ga4_error(e))
    except (OSError, ValueError, KeyError, RuntimeError) as e:
        return "ga4 read failed: %s" % e
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return None


def capture(data):
    err = snapshot_now()
    mods_err = snapshot_mods(data)
    ga4_err = snapshot_ga4(data)
    return "; ".join(e for e in (err, mods_err, ga4_err) if e) or None, record(data)


def make_server(data, port):
    state = {"running": False, "message": ""}
    hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}

    def run():
        try:
            err, added = capture(data)
            state["message"] = err or "captured %s" % (", ".join(added) or "nothing new")
        except Exception as e:  # shown on the page; the server keeps running
            state["message"] = "capture failed: %r" % (e,)
        finally:
            state["running"] = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body, ctype="text/plain; charset=utf-8"):
            b = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def allowed(self):
            # The Host check stops DNS rebinding; the custom header makes a cross-site POST need a preflight we refuse.
            return self.headers.get("Host") in hosts

        def do_GET(self):  # noqa: N802
            if not self.allowed():
                return self.reply(403, "forbidden")
            if self.path == "/":
                record(data)
                return self.reply(200, render_html(data, live=True, owner=config_owner()), "text/html; charset=utf-8")
            if self.path == "/status":
                return self.reply(200, json.dumps(state), "application/json")
            return self.reply(404, "not found")

        def do_POST(self):  # noqa: N802
            if not self.allowed() or self.headers.get("X-Capture") != "1":
                return self.reply(403, "forbidden")
            if self.path != "/capture":
                return self.reply(404, "not found")
            if not state["running"]:
                state.update(running=True, message="capturing")
                threading.Thread(target=run, daemon=True).start()
            return self.reply(202, json.dumps(state), "application/json")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # the totals' ≥ crashes on a cp1252 console
    p = argparse.ArgumentParser(description="Record snapshots over time and show the change over a window.")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("capture", "summary"):
        s = sub.add_parser(name)
        s.add_argument("--window", default="48h", help="Nh, Nd, last or all (default: 48h)")
        s.add_argument("--top", type=int, default=10, help="rows per table (default: 10)")
        if name == "capture":
            s.add_argument("--no-snapshot", action="store_true", help="record what is saved, take no new snapshot")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-open", action="store_true", help="do not open a browser")
    sub.add_parser("build")
    args = p.parse_args(argv)
    data = data_folder()
    if args.cmd in ("capture", "summary"):
        compute(data, args.window)  # reject a bad window before a snapshot runs for minutes
        if args.cmd == "capture" and not args.no_snapshot:
            err, _ = capture(data)
            if err:
                print(err)
        else:
            record(data)
        print(summary_text(compute(data, args.window), args.top))
        print_problems(data)
        return 0
    if args.cmd == "build":
        record(data)
        out = data / "dashboard.html"
        out.write_text(render_html(data, owner=config_owner()), encoding="utf-8")
        print(out)
        print_problems(data)
        return 0
    record(data)
    server = make_server(data, args.port)
    url = "http://127.0.0.1:%d/" % args.port
    print("dashboard at %s (Ctrl+C stops it)" % url, flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>repo-traffic</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 16 16%27%3E%3Crect width=%2716%27 height=%2716%27 rx=%273%27 fill=%27%231f6feb%27/%3E%3Crect x=%273%27 y=%279%27 width=%272%27 height=%274%27 fill=%27%23fff%27/%3E%3Crect x=%277%27 y=%276%27 width=%272%27 height=%277%27 fill=%27%23fff%27/%3E%3Crect x=%2711%27 y=%273%27 width=%272%27 height=%2710%27 fill=%27%23fff%27/%3E%3C/svg%3E">
<style>
:root{color-scheme:dark;--bg:#0f1420;--fg:#dde3ee;--mut:#8a96ab;--btn:#1d2638;--bd:#33405a;--line:#222c40;
--hov:#18213a;--sel:#22315a;--pos:#6fd38a;--neg:#f08080;--link:#8fb8ff;--panel:#131a2a;--on:#2f62c8;--focus:#ffcc4d}
@media(prefers-color-scheme:light){:root{color-scheme:light;--bg:#fff;--fg:#1b2333;--mut:#566179;--btn:#f1f4f9;
--bd:#c4ccda;--line:#e3e7ee;--hov:#f2f6fd;--sel:#dce7fb;--pos:#17803a;--neg:#b42318;--link:#1856c9;--panel:#f7f9fc;
--on:#2f62c8;--focus:#b35c00}}
body{font:14px system-ui,sans-serif;margin:24px;background:var(--bg);color:var(--fg)}
@media(max-width:600px){body{margin:10px}}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:8px 0}
.meta,.muted{color:var(--mut)}.meta{margin:6px 0 14px}
button{background:var(--btn);color:var(--fg);border:1px solid var(--bd);border-radius:6px;padding:5px 11px;margin:0 4px 4px 0;
cursor:pointer;font:inherit}button.on{background:var(--on);border-color:var(--on);color:#fff}button:disabled{opacity:.5;cursor:default}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:24px}@media(max-width:1100px){.grid{grid-template-columns:minmax(0,1fr)}}
.wrap{overflow:auto;max-height:70vh;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:4px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{position:sticky;top:0;background:var(--bg);color:var(--mut);z-index:1}
th button{all:unset;cursor:pointer;display:inline-block}th button:focus-visible{outline:2px solid var(--focus)}.l{text-align:left}
td.nm{max-width:16em;overflow:hidden;text-overflow:ellipsis}
tr.row:hover{background:var(--hov);cursor:pointer}tr.sel{background:var(--sel)}.pos{color:var(--pos)}.neg{color:var(--neg)}
td a{color:var(--link);text-decoration:none}td a:hover{text-decoration:underline}
#chart{background:var(--panel);border-radius:8px;padding:12px;margin:14px 0}
.tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:4px 0 6px}
.tools input{background:var(--bg);color:var(--fg);border:1px solid var(--bd);border-radius:6px;padding:4px 8px;font:inherit;min-width:0;flex:1 1 10em}
.pager{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0}.pager button{margin:0}
.spin{display:inline-block;width:10px;height:10px;border:2px solid var(--mut);border-top-color:transparent;border-radius:50%;
animation:sp 1s linear infinite;vertical-align:-1px}@keyframes sp{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:reduce){.spin{animation:none;border-top-color:var(--mut)}}
.empty{padding:10px 8px;text-align:left;white-space:normal}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
</style></head><body>
<h1>repo-traffic</h1>
<div class="muted" id="gen"></div>
<div id="wins" role="group" aria-label="Time window"></div><button id="capbtn" hidden>Capture now</button> <span id="cap" class="muted" role="status" aria-live="polite"></span>
<div class="meta" id="meta"></div>
__NOSCRIPT__
<div id="chart"><div id="ctitle" class="muted"></div><svg id="svg" width="100%" height="230"></svg></div>
<div class="grid">
<div><h2>Repos</h2><div class="tools"><label class="sr" for="f-repos">Filter repos</label><input id="f-repos" type="search" placeholder="Filter repos by name" autocomplete="off"></div><div class="wrap"><table id="repos"><caption class="sr">Repos</caption></table></div><div class="pager" id="p-repos"></div>
<p class="muted">Visitors and cloners add up each day's uniques, so someone seen on two days counts twice.
Stars change is between captures.</p></div>
<div><div id="tabs" role="group" aria-label="Packages or mods"><button data-tab="packages">Packages</button><button data-tab="mods">Mods</button><button data-tab="sites">Sites</button></div>
<div id="pane-sites" hidden><div class="tools"><label class="sr" for="f-sites">Filter sites</label><input id="f-sites" type="search" placeholder="Filter sites by host" autocomplete="off"></div><div class="wrap"><table id="sites"><caption class="sr">Sites</caption></table></div><div class="pager" id="p-sites"></div>
<p class="muted">Google Analytics properties listed in repo_traffic.json, daily counts per host. Visitors add up each day's
active users, so someone seen on two days counts twice; 14-day users is GA4's own unique count. Click a row to chart it.</p>
<div id="tops"></div></div>
<div id="pane-mods" hidden><div class="tools"><label class="sr" for="f-mods">Filter mods</label><input id="f-mods" type="search" placeholder="Filter mods by name" autocomplete="off"></div><div class="wrap"><table id="mods"><caption class="sr">Mods</caption></table></div><div class="pager" id="p-mods"></div>
<p class="muted">Steam Workshop and CurseForge items listed in repo_traffic.json. Both give current counts only, so
each +/- is the latest capture minus the capture at the window's start. Click a row to chart it.</p></div>
<div id="pane-packages"><div class="tools"><label class="sr" for="f-packages">Filter packages</label><input id="f-packages" type="search" placeholder="Filter packages by name" autocomplete="off"></div><div class="wrap"><table id="packages"><caption class="sr">Packages</caption></table></div><div class="pager" id="p-packages"></div>
<p class="muted">npm, PyPI, OpenUPM: daily counts. npm totals ending in ≥ add up the days recorded, so the true
total is at least that; npm publishes days late, so recent days can still fill in. NuGet and release assets: latest capture minus the capture at the
window's start (Total is all time; NuGet updates its totals in batches, so short windows are lumpy).</p></div></div></div>
<script>
const D=__DATA__,LIVE=__LIVE__,$=id=>document.getElementById(id);
const COLS={repos:[["name","Repo"],["trend","Views"],["visitors","Visitors"],["views","Views"],["cloners","Cloners"],["clones","Clones"],
["stars","Stars"],["stars_delta","Stars +/-"]],packages:[["registry","Registry"],["name","Package"],
["trend","Per day"],["downloads","Downloads"],["total","Total"]],mods:[["registry","Platform"],["name","Mod"],["subscribers","Subscribers"],
["subscribers_delta","Subs +/-"],["downloads","Downloads"],["downloads_delta","Downloads +/-"],["lifetime_subscribers","Lifetime"],["favorites","Favorites"],["views","Views"],
["views_delta","Views +/-"]],sites:[["name","Site"],["trend","Views"],["visitors","Visitors"],["views","Views"],["sessions","Sessions"],["users_14d","14-day users"]]};
const sort={repos:["visitors",-1],packages:["downloads",-1],mods:["subscribers",-1],sites:["visitors",-1]};let win=D.default_window,sel=null,tab="packages";
const KINDS=["repos","packages","mods","sites"],PAGE=25,page={repos:1,packages:1,mods:1,sites:1},filt={repos:"",packages:"",mods:"",sites:""};
const EMPTY={repos:"No repo traffic recorded in this window. Run <code>python scripts/dashboard.py capture</code> (or Capture now when served), or pick a longer window.",
packages:"No package downloads in this window. Name packages in repo_traffic.json (npm_packages, nuget_packages, pypi_packages, ...) and capture again, or pick a longer window.",
mods:"No mods tracked. Add workshop_items or curseforge_projects to repo_traffic.json and capture again.",
sites:"No site traffic in this window. Add ga4_properties and ga4_quota_project to repo_traffic.json, sign in with gcloud and capture again."};
function saveHash(){const h="w="+win+"&tab="+tab+KINDS.map(k=>"&"+k+"="+page[k]).join("");
if(location.hash.slice(1)!==h)history.replaceState(null,"","#"+h)}
function loadHash(){const m=new URLSearchParams(location.hash.slice(1));if(D.windows[m.get("w")])win=m.get("w");
if(["mods","packages","sites"].includes(m.get("tab")))tab=m.get("tab");for(const k of KINDS)page[k]=+m.get(k)||1}
function ago(iso){const s=(Date.now()-Date.parse(iso))/1000;if(!(s>=0))return"";const u=[[86400,"day"],[3600,"hour"],[60,"minute"]];
for(const [d,n] of u)if(s>=d){const v=Math.floor(s/d);return v+" "+n+(v>1?"s":"")+" ago"}return"just now"}
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function num(v,d){if(v==null)return'<span class="muted">-</span>';const s=v.toLocaleString();
return d&&v>0?'<span class="pos">+'+s+"</span>":d&&v<0?'<span class="neg">'+s+"</span>":s}
function head(c,t){return c.endsWith("_delta")?t.replace("+/-",D.windows[win].delta_head):t}
function segs(p,X,Y){const out=[];let cur=[];for(const q of p){if(q[1]==null){if(cur.length)out.push(cur);cur=[]}
else cur.push(X(q[0])+","+Y(q[1]))}if(cur.length)out.push(cur);return out}
function spark(kind,r){const s=kind==="repos"||kind==="sites"?D.series[kind][r.name]:D.series.packages[r.registry+"/"+r.name];
if(!s)return"";const p=clip(s.views||s.points,s.basis||"daily"),v=p.filter(q=>q[1]!=null);
if(v.length<2)return"";const w=80,h=18,ys=v.map(q=>q[1]),lo=Math.min(0,...ys),hi=Math.max(1,...ys);
const X=(x)=>2+(w-4)*p.findIndex(q=>q[0]===x)/(p.length-1),Y=y=>h-2-(h-4)*(y-lo)/(hi-lo||1),e=v[v.length-1];
return `<svg class="spark" width="${w}" height="${h}">`+segs(p,X,Y).map(g=>`<polyline fill="none" stroke="${r.color}" `+
`stroke-width="1.3" points="${g.join(" ")}"/>`).join("")+`<circle cx="${X(e[0])}" cy="${Y(e[1])}" r="2" fill="${r.color}"/></svg>`}
function rowId(kind,r){return kind+":"+(r.id||(r.registry?r.registry+"/":"")+r.name)}
function renderTabs(){document.querySelectorAll("#tabs button").forEach(b=>{b.className=b.dataset.tab===tab?"on":"";
b.setAttribute("aria-pressed",b.dataset.tab===tab);b.onclick=()=>{tab=b.dataset.tab;renderTabs();saveHash()}});$("pane-packages").hidden=tab!=="packages";$("pane-mods").hidden=tab!=="mods";$("pane-sites").hidden=tab!=="sites"}
function renderWins(){$("wins").innerHTML=D.order.map(w=>`<button class="${w===win?"on":""}" aria-pressed="${w===win}" data-w="${w}">`+
`${D.labels[w]}</button>`).join("");document.querySelectorAll("#wins button").forEach(b=>b.onclick=()=>{
win=b.dataset.w;for(const k of KINDS)page[k]=1;render()})}
function renderTable(kind){const W=D.windows[win],[k,dir]=sort[kind],q=(filt[kind]||"").toLowerCase();
const all=W[kind],rows=all.filter(r=>!q||String(r.name).toLowerCase().includes(q)||String(r.registry||"").toLowerCase().includes(q));
rows.sort((a,b)=>{const x=a[k],y=b[k];if(typeof x==="string"||typeof y==="string")
return dir*String(x).localeCompare(String(y));return dir*((x??-1e18)-(y??-1e18))});
const n=rows.length,pages=Math.max(1,Math.ceil(n/PAGE)),pg=Math.min(Math.max(1,page[kind]||1),pages);page[kind]=pg;
const from=(pg-1)*PAGE,shown=rows.slice(from,from+PAGE);
let h=`<caption class="sr">${kind}</caption><tr>`+COLS[kind].map(([c,t])=>`<th scope="col" class="${c==="name"||c==="registry"?"l":""}"`+
(c==="trend"?`>${t}`:` aria-sort="${c===k?(dir<0?"descending":"ascending"):"none"}"><button type="button" data-k="${c}">${head(c,t)}`+
`${c===k?(dir<0?" &#9660;":" &#9650;"):""}</button>`)+"</th>").join("")+"</tr>";
for(const r of shown){const id=rowId(kind,r);h+=`<tr class="row ${id===sel?"sel":""}" data-id="${esc(id)}" tabindex="0" aria-selected="${id===sel}">`+
COLS[kind].map(([c])=>c==="trend"?`<td>${spark(kind,r)}</td>`:c==="name"&&r.url?`<td class="l nm" title="${esc(r[c])}"><a href="${esc(r.url)}" target="_blank" rel="noopener">`+
`${esc(r[c])}</a></td>`:typeof r[c]==="string"?`<td class="l${c==="name"?" nm":""}" title="${esc(r[c])}">${esc(r[c])}</td>`:`<td>${num(r[c],c.endsWith("_delta"))}${c==="total"&&r.floor?"≥":""}</td>`)
.join("")+"</tr>"}
if(!n)h+=`<tr><td class="empty muted" colspan="${COLS[kind].length}">${q?"No "+kind+" match \u201c"+esc(filt[kind])+"\u201d. Clear the filter to see all "+all.length+".":EMPTY[kind]}</td></tr>`;
const t=$(kind);t.innerHTML=h;t.querySelectorAll("th button").forEach(b=>b.onclick=()=>{const c=b.dataset.k;
sort[kind]=[c,sort[kind][0]===c?-sort[kind][1]:(c==="name"||c==="registry"?1:-1)];page[kind]=1;renderTable(kind);t.querySelector(`th button[data-k="${c}"]`).focus()});
t.querySelectorAll("tr.row a").forEach(a=>{a.onclick=e=>e.stopPropagation();a.onkeydown=e=>e.stopPropagation()});
t.querySelectorAll("tr.row").forEach(tr=>{const go=()=>{sel=sel===tr.dataset.id?null:tr.dataset.id;render()};tr.onclick=go;
tr.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();go()}}});
const p=$("p-"+kind);p.innerHTML=n?`<button type="button" data-d="-1"${pg<=1?" disabled":""} aria-label="Previous page of ${kind}">&lsaquo; Prev</button>`+
`<span>Showing ${(from+1).toLocaleString()}\u2013${Math.min(from+PAGE,n).toLocaleString()} of ${n.toLocaleString()}${q?" (filtered from "+all.length.toLocaleString()+")":""}</span>`+
`<button type="button" data-d="1"${pg>=pages?" disabled":""} aria-label="Next page of ${kind}">Next &rsaquo;</button>`+(pages>1?`<span class="muted">page ${pg} of ${pages}, ${PAGE} per page</span>`:""):"";
p.querySelectorAll("button").forEach(b=>b.onclick=()=>{page[kind]=pg+ +b.dataset.d;renderTable(kind);saveHash();
const nb=$("p-"+kind).querySelector(`button[data-d="${b.dataset.d}"]`);(nb&&!nb.disabled?nb:$(kind)).focus()});saveHash()}
function drawChart(title,series){$("ctitle").textContent=title;const svg=$("svg"),W=svg.clientWidth||900,H=230,L=80,R=20,T=24,B=28;
const xs=[...new Set(series.flatMap(s=>s.points.map(q=>q[0])))].sort();
if(xs.length<2){svg.innerHTML='<text x="10" y="40" fill="#6b7790">'+(D.series.any?"not enough data in this window":
"no data recorded yet")+"</text>";return}
const t=x=>Date.parse(x.length===10?x+"T00:00:00Z":x),x0=t(xs[0]),x1=t(xs[xs.length-1]);
const ys=series.flatMap(s=>s.points.map(q=>q[1]).filter(y=>y!=null)),y0=Math.min(0,...ys),y1=Math.max(1,...ys);
const X=x=>L+(W-L-R)*(x1===x0?0.5:(t(x)-x0)/(x1-x0)),Y=y=>H-B-(H-T-B)*(y-y0)/(y1-y0||1);
const lab=(x,y,s,a)=>`<text x="${x}" y="${y}" fill="#6b7790" font-size="11" text-anchor="${a}">${esc(s)}</text>`;
let g=`<line x1="${L}" y1="${H-B}" x2="${W-R}" y2="${H-B}" stroke="#33405a"/>`+lab(L,H-B+16,xs[0].slice(0,16),"start")+
lab(W-R,H-B+16,xs[xs.length-1].slice(0,16),"end")+lab(L-6,Y(y1)+4,y1.toLocaleString(),"end")+
lab(L-6,Y(y0)+4,y0.toLocaleString(),"end");
series.forEach((s,i)=>{const p=[...s.points].sort((a,b)=>t(a[0])-t(b[0]));
g+=segs(p,X,Y).map(pts=>`<polyline fill="none" stroke="${s.color}" stroke-width="2"${s.dash?' stroke-dasharray="5 3"':""} `+
`points="${pts.join(" ")}"/>`).join("")+p.filter(q=>q[1]!=null).map(q=>`<circle cx="${X(q[0])}" cy="${Y(q[1])}" r="3" fill="${s.color}"><title>${esc(s.name)} ${esc(q[0])}: `+
`${q[1].toLocaleString()}</title></circle>`).join("")+
`<text x="${W-R}" y="${14+i*14}" fill="${s.color}" font-size="12" text-anchor="end">${esc(s.name)}</text>`});svg.innerHTML=g}
function clip(points,basis){const st=D.windows[win].start;if(!st)return points;
if(basis!=="captures"){const day=st.slice(0,10);return points.filter(q=>q[0].slice(0,10)>=day)}
const before=points.filter(q=>q[0]<st),after=points.filter(q=>q[0]>=st);
return before.length?[before[before.length-1],...after]:after}
function chart(title,series){series=series.map(s=>({...s,points:clip(s.points,s.basis)}));
drawChart(title+" ("+D.windows[win].label.toLowerCase()+")",series)}
function renderChart(){if(!sel){const s=D.series.totals;return chart("All repos: views and clones per day (UTC). Click a row"+
" to chart it.",[{name:"views",color:"#5b9cff",points:s.views},{name:"clones",color:"#f0a050",points:s.clones}])}
const kind=sel.slice(0,sel.indexOf(":")),id=sel.slice(sel.indexOf(":")+1),s=D.series[kind][id];
if(!s)return chart(id+": nothing to chart",[]);
const row=D.windows[win][kind].find(r=>rowId(kind,r)===sel),col=row?row.color:"#6fd38a";
if(kind==="sites")return chart(id+": views (solid) and active users (dashed) per day (UTC)",
[{name:"views",color:col,points:s.views},{name:"users",color:col,dash:1,points:s.users}]);
if(kind==="repos")return chart(id+": views (solid) and clones (dashed) per day (UTC); gaps are days no capture saw",
[{name:"views",color:col,points:s.views},{name:"clones",color:col,dash:1,points:s.clones}]);
chart((row?row.name:id)+": "+s.label,[{name:s.name||"downloads",color:col,basis:s.basis,points:s.points}])}
function render(){const W=D.windows[win];renderWins();
$("meta").textContent=W.latest?`${W.label}: daily counts from ${W.start_day} (UTC); capture changes ${W.base} to `+
`${W.latest} (${W.span_hours} h). ${W.captures} captures recorded.`+(D.checks.length?" Data checks: "+
D.checks.join("; "):""):"Nothing recorded yet.";
renderTabs();KINDS.forEach(k=>renderTable(k));renderTops();renderChart()}
function renderTops(){const W=D.windows[win],t=(cap,hd,rows)=>rows.length?`<h2>${cap}</h2><div class="wrap"><table><tr>`+
hd.map(([,h],i)=>`<th scope="col"${i?"":' class="l"'}>${h}</th>`).join("")+"</tr>"+rows.map(r=>"<tr>"+hd.map(([c],i)=>
i?`<td>${num(r[c])}</td>`:`<td class="l nm" title="${esc(r[c])}">${esc(r[c])}</td>`).join("")+"</tr>").join("")+"</table></div>":"";
$("tops").innerHTML=t("Top pages (latest capture, 14 days)",[["page","Page"],["views","Views"],["users","Users"]],
W.top_pages.map(r=>({...r,page:r.host+r.path})))+t("Top sources (latest capture, 14 days)",[["source","Source / medium"],["sessions","Sessions"],["users","Users"]],W.top_sources)}
if(LIVE){const b=$("capbtn");b.hidden=false;const poll=()=>fetch("/status").then(r=>r.json()).then(s=>{
$("cap").innerHTML=(s.running?'<span class="spin" aria-hidden="true"></span> ':"")+esc(s.message);if(s.running)setTimeout(poll,4000);else if(s.message.startsWith("captured"))location.reload()});
b.onclick=()=>{b.disabled=true;$("cap").innerHTML='<span class="spin" aria-hidden="true"></span> capturing (a few minutes)';
fetch("/capture",{method:"POST",headers:{"X-Capture":"1"}}).then(()=>setTimeout(poll,4000))}}
for(const k of KINDS)$("f-"+k).oninput=e=>{filt[k]=e.target.value;page[k]=1;renderTable(k)};
if(D.generated_at){const g=$("gen");g.title=D.generated_at;const up=()=>g.textContent="Generated "+ago(D.generated_at)+" ("+
D.generated_at.replace("T"," ").slice(0,16)+" UTC)";up();setInterval(up,60000)}
loadHash();window.addEventListener("hashchange",()=>{loadHash();render()});render();
</script></body></html>
"""

if __name__ == "__main__":
    sys.exit(main())
