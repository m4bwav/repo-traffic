"""Unit tests for scripts/dashboard.py. Names are invented; nothing reaches the network."""

import datetime as dt
import http.client
import json
import os
import re
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dashboard  # noqa: E402

DAILY = (
    "repo,date,views,views_uniques,clones,clones_uniques\n"
    "alpha,2026-10-20,4,2,10,5\n"
    "alpha,2026-10-23,6,3,2,1\n"
    "beta,2026-10-23,1,1,0,0\n"
)


def snap(data, day, at, stars, nuget_total, npm_daily):
    d = data / "snapshots" / day
    d.mkdir(parents=True, exist_ok=True)
    g = {
        "alpha": {
            "stars": stars,
            "forks": 0,
            "release_downloads": {"v1": {"a.zip": 3}},
            "views": {"count": 10, "uniques": 5, "views": []},
            "clones": {"count": 12, "uniques": 6, "clones": []},
        },
        "beta": {"stars": 1, "forks": 1, "release_downloads": {}, "views": None, "clones": None},
    }
    p = {
        "npm": {"pkg-a": {"daily": [{"day": k, "downloads": v} for k, v in npm_daily.items()], "last_month": 40}},
        "nuget": {"Lib.A": {"total": nuget_total, "last_6_weeks": 900, "versions": {}}},
        "pypi": {"py-a": {"daily": [], "last_month": 0}},
    }
    (d / "github.json").write_text(json.dumps(g), encoding="utf-8")
    (d / "packages.json").write_text(json.dumps(p), encoding="utf-8")
    t = dt.datetime.strptime(at, dashboard.STAMP).replace(tzinfo=dt.timezone.utc).timestamp()
    os.utime(d / "packages.json", (t, t))


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "daily.csv").write_text(DAILY, encoding="utf-8")
    snap(d, "2026-10-21", "2026-10-21T12:00:00Z", 2, 1000, {"2026-10-19": 1, "2026-10-20": 2})
    snap(d, "2026-10-24", "2026-10-24T12:00:00Z", 4, 1600, {"2026-10-20": 5, "2026-10-22": 3, "2026-10-23": 4})
    return d


NOW = dt.datetime(2026, 10, 24, 13, 0, tzinfo=dt.timezone.utc)


def test_record_backfills_once(data):
    assert dashboard.record(data) == ["2026-10-21T12:00:00Z", "2026-10-24T12:00:00Z"]
    assert dashboard.record(data) == []
    captures, series = dashboard.load_metrics(data)
    assert len(captures) == 2
    assert series[("nuget", "Lib.A", "total")] == [("2026-10-21T12:00:00Z", 1000), ("2026-10-24T12:00:00Z", 1600)]
    assert ("github", "beta", "views_14d") not in series  # no traffic access: no row
    assert series[("github", "alpha", "release_downloads")][0][1] == 3


def test_same_day_rerun_is_a_new_capture(data):
    dashboard.record(data)
    snap(data, "2026-10-24", "2026-10-24T18:00:00Z", 5, 1700, {"2026-10-23": 4})
    assert dashboard.record(data) == ["2026-10-24T18:00:00Z"]
    w = dashboard.compute(data, "last", NOW.replace(hour=19))
    nuget = next(p for p in w["packages"] if p["registry"] == "nuget")
    assert (nuget["downloads"], nuget["total"], w["span_hours"]) == (100, 1700, 6.0)


def test_window_48h(data):
    dashboard.record(data)
    w = dashboard.compute(data, "48h", NOW)
    assert w["start_day"] == "2026-10-22" and w["base"] == "2026-10-21T12:00:00Z"
    alpha = w["repos"][0]
    assert (alpha["name"], alpha["visitors"], alpha["views"], alpha["cloners"]) == ("alpha", 3, 6, 1)
    assert (alpha["stars"], alpha["stars_delta"]) == (4, 2)
    pk = {(p["registry"], p["name"]): p for p in w["packages"]}
    assert pk[("npm", "pkg-a")]["downloads"] == 7  # 3 + 4: days from 2026-10-22; the later snapshot wins 10-20
    assert pk[("nuget", "Lib.A")]["downloads"] == 600
    assert pk[("github-release", "alpha")]["downloads"] == 0
    assert pk[("pypi", "py-a")]["downloads"] == 0
    assert [p["name"] for p in w["packages"]][:2] == ["Lib.A", "pkg-a"]


def test_npm_known_total_is_a_floor_that_catches_up(data):
    dashboard.record(data)
    pkg = lambda w: next(p for p in w["packages"] if p["registry"] == "npm")  # noqa: E731
    w = dashboard.compute(data, "all", NOW)
    assert (pkg(w)["total"], pkg(w)["floor"], w["npm_through"]) == (13, True, "2026-10-23")
    text = dashboard.summary_text(w)
    assert "13≥" in text and "counted through 2026-10-23" in text
    # A day npm had not published yet reads 0, then the later snapshot's count replaces it.
    snap(data, "2026-10-25", "2026-10-25T12:00:00Z", 4, 1600, {"2026-10-23": 4, "2026-10-24": 0})
    assert dashboard.compute(data, "all", NOW)["npm_through"] == "2026-10-23"
    snap(data, "2026-10-26", "2026-10-26T12:00:00Z", 4, 1600, {"2026-10-24": 7})
    w = dashboard.compute(data, "all", NOW)
    assert (pkg(w)["total"], w["npm_through"]) == (20, "2026-10-24")
    # The other daily registries have no known total, and NuGet's is exact.
    assert next(p for p in w["packages"] if p["registry"] == "pypi")["total"] is None
    assert "floor" not in next(p for p in w["packages"] if p["registry"] == "nuget")


def test_window_all_and_bad(data):
    dashboard.record(data)
    w = dashboard.compute(data, "all", NOW)
    assert w["repos"][0]["views"] == 10 and w["start_day"] == "the first day recorded"
    with pytest.raises(ValueError):
        dashboard.compute(data, "soon", NOW)


def test_summary_and_empty(tmp_path, data):
    assert "nothing recorded" in dashboard.summary_text(dashboard.compute(tmp_path, "48h", NOW))
    dashboard.record(data)
    out = dashboard.summary_text(dashboard.compute(data, "48h", NOW))
    assert "| 1 | alpha | 3 | 6 | 1 | 2 | 4 | +2 |" in out
    assert "| 1 | nuget | Lib.A | 600 | 1,600 | captures |" in out
    assert "py-a" not in out


def test_html_is_self_contained(data):
    dashboard.record(data)
    page = dashboard.render_html(data, now=NOW)
    assert "__DATA__" not in page and "src=" not in page
    assert re.findall(r'<link[^>]*href="(?!data:)', page) == []
    assert 'rel="icon" href="data:image/svg+xml' in page
    blob = page.split("const D=")[1].split(",LIVE=")[0]
    payload = json.loads(blob)
    assert set(payload["windows"]) == set(dashboard.WINDOWS)
    assert payload["series"]["packages"]["nuget/Lib.A"]["points"] == [["2026-10-24T12:00:00Z", 200.0]]


def test_build_and_summary_cli(data, monkeypatch, capsys):
    monkeypatch.setattr(dashboard, "data_folder", lambda: data)
    assert dashboard.main(["build"]) == 0
    assert (data / "dashboard.html").exists()
    assert dashboard.main(["capture", "--no-snapshot", "--window", "all"]) == 0
    assert "Window all" in capsys.readouterr().out


def test_capture_runs_snapshot(data, monkeypatch, capsys):
    monkeypatch.setattr(dashboard, "data_folder", lambda: data)

    class Done:
        returncode = 1

    monkeypatch.setattr(dashboard.subprocess, "run", lambda *a, **k: Done())
    assert dashboard.main(["capture", "--window", "7d"]) == 0
    assert "snapshot exited 1" in capsys.readouterr().out
    with pytest.raises(ValueError):
        dashboard.main(["capture", "--window", "x"])


def test_server_checks_host_and_header(data, monkeypatch):
    monkeypatch.setattr(dashboard, "capture", lambda d: (None, ["t"]))
    server = dashboard.make_server(data, 0)
    port = server.server_address[1]
    server.server_close()
    server = dashboard.make_server(data, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:

        def req(method, path, headers=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request(method, path, headers=headers or {})
            r = c.getresponse()
            return r.status, r.read().decode()

        status, body = req("GET", "/")
        assert status == 200 and "repo-traffic" in body and "LIVE=true" in body
        assert req("GET", "/", {"Host": "evil.example:%d" % port})[0] == 403
        assert req("POST", "/capture")[0] == 403
        assert req("POST", "/capture", {"X-Capture": "1"})[0] == 202
        assert req("GET", "/nope")[0] == 404
    finally:
        server.shutdown()
        server.server_close()


def test_window_start_bounds_in_payload(data):
    dashboard.record(data)
    payload = json.loads(dashboard.render_html(data, now=NOW).split("const D=")[1].split(",LIVE=")[0])
    starts = {w: payload["windows"][w]["start"] for w in dashboard.WINDOWS}
    assert starts["all"] is None
    assert starts["last"] == "2026-10-21T12:00:00Z"
    assert starts["24h"] == "2026-10-23T13:00:00Z"
    assert starts["7d"] == "2026-10-17T13:00:00Z"
    series = payload["series"]
    assert series["packages"]["nuget/Lib.A"]["basis"] == "captures"
    assert series["packages"]["npm/pkg-a"]["basis"] == "daily"
    assert series["any"] is True


def test_link_urls_per_registry():
    link = dashboard.link_for
    assert link("repos", {"name": "alpha"}, "someone") == "https://github.com/someone/alpha"
    assert link("repos", {"name": "alpha"}, None) is None
    assert link("packages", {"registry": "npm", "name": "@s/p"}, "o") == "https://www.npmjs.com/package/@s/p"
    assert link("packages", {"registry": "nuget", "name": "Lib.A"}, "o") == "https://www.nuget.org/packages/Lib.A"
    assert link("packages", {"registry": "pypi", "name": "py-a"}, "o") == "https://pypi.org/project/py-a/"
    assert link("packages", {"registry": "openupm", "name": "com.x.y"}, "o") == "https://openupm.com/packages/com.x.y/"
    rel = {"registry": "github-release", "name": "alpha"}
    assert link("packages", rel, "o") == "https://github.com/o/alpha/releases"


def test_owner_links_in_page_and_escaping(data):
    (data / "daily.csv").write_text(DAILY + "<b>x</b>,2026-10-23,1,1,0,0" + chr(10), encoding="utf-8")
    dashboard.record(data)
    page = dashboard.render_html(data, now=NOW, owner="someone")
    payload = json.loads(page.split("const D=")[1].split(",LIVE=")[0])
    rows = {r["name"]: r for r in payload["windows"]["all"]["repos"]}
    assert rows["alpha"]["url"] == "https://github.com/someone/alpha"
    assert "<b>x</b>" not in page  # names reach the page only as JSON; the script escapes them in cells
    assert 'target="_blank" rel="noopener"' in page and "esc(r.url)" in page and "esc(r[c])" in page


def workshop(data, day, title, subs, views):
    d = {"title": title, "subscribers": subs, "lifetime_subscribers": subs + 5, "favorites": 2, "views": views}
    (data / "snapshots" / day / "workshop.json").write_text(json.dumps({"123": d}), encoding="utf-8")


def test_mods_track_changes_and_survive_a_rename(data):
    workshop(data, "2026-10-21", "Old Name", 10, 100)
    workshop(data, "2026-10-24", "New Name", 13, 150)
    dashboard.record(data)
    m = dashboard.compute(data, "48h", NOW)["mods"][0]
    assert (m["id"], m["name"], m["subscribers"], m["subscribers_delta"]) == ("workshop/123", "New Name", 13, 3)
    assert (m["lifetime_subscribers"], m["favorites"], m["views_delta"]) == (18, 2, 50)
    assert "New Name" in dashboard.summary_text(dashboard.compute(data, "48h", NOW))
    page = dashboard.render_html(data, now=NOW)
    assert 'data-tab="mods"' in page and "filedetails/?id=123" in page
    assert dashboard.series_payload(data)["mods"]["workshop/123"]["points"][-1][1] == 13


def test_no_mods_configured_changes_nothing(data):
    dashboard.record(data)
    w = dashboard.compute(data, "48h", NOW)
    assert w["mods"] == [] and "Mods (" not in dashboard.summary_text(w)


def test_workshop_failure_is_reported_and_leaves_no_stale_file(data, monkeypatch):
    stale = data / "snapshots" / "2026-10-24" / "workshop.json"
    stale.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(dashboard, "load_config", lambda: {"workshop_items": [123]})

    def boom(items):
        raise OSError("offline")

    monkeypatch.setattr(dashboard, "fetch_workshop", boom)
    assert "offline" in dashboard.snapshot_mods(data)
    assert not stale.exists()


def test_curseforge_mod_shows_downloads_and_its_own_page(data):
    for day, n in (("2026-10-21", 20), ("2026-10-24", 23)):
        d = {"title": "Some Addon", "url": "https://example.test/addon", "downloads": n}
        (data / "snapshots" / day / "curseforge.json").write_text(json.dumps({"77": d}), encoding="utf-8")
    dashboard.record(data)
    m = dashboard.compute(data, "48h", NOW)["mods"][0]
    assert (m["registry"], m["name"], m["downloads"], m["downloads_delta"]) == ("curseforge", "Some Addon", 23, 3)
    assert m["subscribers"] is None
    assert dashboard.link_for("mods", m, None) == "https://example.test/addon"
    assert dashboard.series_payload(data)["mods"]["curseforge/77"]["name"] == "downloads"


def test_missed_capture_days_are_gaps_not_zeros():
    covered = dashboard.covered_days(["2026-10-05T12:00:00Z"])  # sees 09-22 .. 10-05
    pts = dashboard.dense([["2026-10-04", 3], ["2026-10-07", 5]], covered)
    assert pts == [["2026-10-04", 3], ["2026-10-05", 0], ["2026-10-06", None], ["2026-10-07", 5]]
    assert dashboard.dense([], covered) == []


def test_check_metrics_flags_duplicates_and_drops(data):
    dashboard.record(data)
    assert dashboard.check_metrics(data) == []  # good data stays quiet
    with (data / "metrics.csv").open("a", newline="", encoding="utf-8") as f:
        f.write("2026-10-24T12:00:00Z,nuget,Lib.A,total,1600\n2026-10-25T12:00:00Z,nuget,Lib.A,total,900\n")
    out = dashboard.check_metrics(data)
    assert out[0] == "1 duplicate rows in metrics.csv"
    assert any("Lib.A total fell 1600 -> 900" in x for x in out)


def test_check_daily_range():
    assert dashboard.check_daily({"a": {"2026-10-01": (1, 1, 1, 1)}}, {("npm", "p"): {"2026-10-01": 5}}) == []
    out = dashboard.check_daily({"a": {"2026-10-01": (-1, 0, 0, 0)}}, {("npm", "p"): {"2026-10-01": 10**7}})
    assert len(out) == 2


def test_colours_fixed_and_deltas_name_window(data):
    dashboard.record(data)
    payload = json.loads(dashboard.render_html(data, now=NOW).split("const D=")[1].split(",LIVE=")[0])
    seen = {}
    for w in payload["windows"].values():
        for r in w["repos"] + w["packages"]:
            assert seen.setdefault(r["name"], r["color"]) == r["color"]
    assert payload["windows"]["48h"]["delta_head"] == "+/- 48h"
    assert payload["windows"]["last"]["delta_head"] == "+/- since last"
    assert payload["checks"] == []
    assert "stars +/- 48h" in dashboard.summary_text(dashboard.compute(data, "48h", NOW))
    page = dashboard.render_html(data, now=NOW)
    assert '["trend","Views"]' in page and "function spark(" in page


def test_page_has_paging_sort_filter_and_a11y_markup(data):
    page = dashboard.render_html(data, now=NOW)
    payload = json.loads(page.split("const D=")[1].split(",LIVE=")[0])
    assert payload["generated_at"] == NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    for kind in ("repos", "packages", "mods"):
        assert 'id="p-%s"' % kind in page and 'for="f-%s"' % kind in page
    assert "PAGE=25" in page and "aria-sort" in page and "Showing " in page
    assert "prefers-color-scheme:light" in page and "prefers-reduced-motion" in page and "position:sticky" in page
    assert "history.replaceState" in page and "tabular-nums" in page and ":focus-visible" in page


def test_noscript_tables_page_and_empty_state():
    rows = [
        {"name": "r%02d" % i, "visitors": 1000 + i, "views": 1, "cloners": 0, "clones": 0, "stars": 2}
        for i in range(60)
    ]
    w = {"label": "Last 48 hours", "repos": rows, "packages": [], "mods": []}
    out = dashboard.static_tables(w, limit=50)
    assert out.startswith("<noscript>") and out.endswith("</noscript>")
    assert "Showing 1-50 of 60." in out and "r49" in out and "r50" not in out
    assert "1,049" in out
    assert "No packages in this window." in out and "No mods in this window." in out


def test_noscript_escapes_names():
    w = {"label": "x", "repos": [{"name": "<b>"}], "packages": [], "mods": []}
    out = dashboard.static_tables(w)
    assert '<td class="l">&lt;b&gt;</td>' in out and "<b>" not in out


# Google Analytics (GA4). Property and project ids and host names are invented; gcloud and HTTP are faked.


def ga4_report(dims, rows):
    """A GA4 report with these dimension tuples, each with (views, users, sessions)."""
    return {
        "dimensionHeaders": [{"name": d} for d in dims],
        "metricHeaders": [{"name": m, "type": "TYPE_INTEGER"} for m in dashboard.GA4_METRICS],
        "rows": [
            {"dimensionValues": [{"value": v} for v in k], "metricValues": [{"value": str(x)} for x in vals]}
            for k, vals in rows
        ],
    }


def ga4_reply(day_rows, host_rows):
    return {
        "reports": [
            ga4_report(["date", "hostName"], day_rows),
            ga4_report(["hostName"], host_rows),
            ga4_report(["hostName", "pagePath"], [(("site.example", "/"), (30, 9, 12))]),
            ga4_report(["sessionSourceMedium"], [(("(direct) / (none)",), (0, 7, 8))]),
        ]
    }


class FakeResponse:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        return self.body


@pytest.fixture
def ga4(monkeypatch):
    """Fake gcloud and the GA4 endpoint; returns the list of requests sent and a dict to set the reply."""
    sent, reply = [], {}
    cfg = {"ga4_properties": ["111"], "ga4_quota_project": "quota-proj"}
    monkeypatch.setattr(dashboard, "load_config", lambda: cfg)
    monkeypatch.setattr(dashboard.shutil, "which", lambda name: "gcloud")

    class Done:
        returncode, stdout, stderr = 0, "tok-123\n", ""

    monkeypatch.setattr(dashboard.subprocess, "run", lambda *a, **k: Done())

    def urlopen(req, timeout=None):
        sent.append(req)
        return FakeResponse(reply["body"])

    monkeypatch.setattr(dashboard.urllib.request, "urlopen", urlopen)
    return sent, reply


def test_ga4_capture_writes_ga4_json_with_auth_headers(data, ga4):
    sent, reply = ga4
    reply["body"] = ga4_reply(
        [(("20261023", "site.example"), (20, 6, 8)), (("20261024", "site.example"), (10, 4, 5))],
        [(("site.example",), (30, 9, 12))],
    )
    assert dashboard.snapshot_ga4(data) is None
    req = sent[0]
    assert req.full_url.endswith("/properties/111:batchRunReports")
    assert req.get_header("Authorization") == "Bearer tok-123"
    assert req.get_header("X-goog-user-project") == "quota-proj"
    body = json.loads(req.data)
    assert [r["dimensions"] for r in body["requests"]][0] == [{"name": "date"}, {"name": "hostName"}]
    assert (
        body["requests"][2]["limit"] == 25 and body["requests"][3]["orderBys"][0]["metric"]["metricName"] == "sessions"
    )
    g = json.loads((data / "snapshots" / "2026-10-24" / "ga4.json").read_text(encoding="utf-8"))
    host = g["111"]["hosts"]["site.example"]
    assert host["users"] == 9 and host["daily"][0] == {"day": "2026-10-23", "views": 20, "users": 6, "sessions": 8}


def test_ga4_sites_in_metrics_summary_and_page(data, ga4):
    _, reply = ga4
    reply["body"] = ga4_reply([(("20261023", "site.example"), (20, 6, 8))], [(("site.example",), (20, 6, 8))])
    dashboard.snapshot_ga4(data)
    # an older snapshot with a different count for the same day: the later snapshot wins
    old = data / "snapshots" / "2026-10-21" / "ga4.json"
    old.write_text(
        json.dumps(
            {
                "111": {
                    "hosts": {
                        "site.example": {
                            "views": 1,
                            "users": 1,
                            "sessions": 1,
                            "daily": [
                                {"day": "2026-10-22", "views": 5, "users": 2, "sessions": 3},
                                {"day": "2026-10-23", "views": 1, "users": 1, "sessions": 1},
                            ],
                        }
                    },
                    "pages": [],
                    "sources": [],
                }
            }
        ),
        encoding="utf-8",
    )
    dashboard.record(data)
    metrics = (data / "metrics.csv").read_text(encoding="utf-8")
    assert "ga4,site.example,users_14d,6" in metrics
    assert dashboard.load_site_daily(data)["site.example"] == {"2026-10-22": (5, 2, 3), "2026-10-23": (20, 6, 8)}
    w = dashboard.compute(data, "48h", NOW)
    assert w["sites"] == [{"name": "site.example", "visitors": 8, "views": 25, "sessions": 11, "users_14d": 6}]
    text = dashboard.summary_text(w)
    assert "Sites (Google Analytics):" in text and "| 1 | site.example | 8 | 25 | 11 | 6 |" in text
    assert "Top pages" in text and "/ | 30" in text and "(direct) / (none)" in text
    page = dashboard.render_html(data, now=NOW)
    assert 'data-tab="sites"' in page and "https://site.example" in page
    assert dashboard.series_payload(data)["sites"]["site.example"]["views"][-1] == ["2026-10-23", 20]


@pytest.mark.parametrize(
    "setup, expected",
    [
        ("no-gcloud", "gcloud not found"),
        ("signed-out", "gcloud gave no token"),
        ("no-project", "ga4_quota_project is not set"),
        ("http", "HTTP 403 PERMISSION_DENIED"),
    ],
)
def test_ga4_failure_is_reported_and_leaves_no_stale_file(data, ga4, monkeypatch, setup, expected):
    stale = data / "snapshots" / "2026-10-24" / "ga4.json"
    stale.write_text("{}", encoding="utf-8")
    if setup == "no-gcloud":
        monkeypatch.setattr(dashboard.shutil, "which", lambda name: None)
    if setup == "signed-out":

        class Fail:
            returncode, stdout, stderr = 1, "", "Reauthentication required"

        monkeypatch.setattr(dashboard.subprocess, "run", lambda *a, **k: Fail())
    if setup == "no-project":
        monkeypatch.setattr(dashboard, "load_config", lambda: {"ga4_properties": ["111"]})
    if setup == "http":
        import io
        import urllib.error

        def denied(req, timeout=None):
            body = io.BytesIO(b'{"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "secret-ish"}}')
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, body)

        monkeypatch.setattr(dashboard.urllib.request, "urlopen", denied)
    err = dashboard.snapshot_ga4(data)
    assert expected in err and "secret-ish" not in err
    assert not stale.exists()


def test_no_ga4_configured_changes_nothing(data, monkeypatch):
    monkeypatch.setattr(dashboard, "load_config", lambda: {})
    assert dashboard.snapshot_ga4(data) is None
    dashboard.record(data)
    w = dashboard.compute(data, "48h", NOW)
    assert w["sites"] == [] and "Sites (" not in dashboard.summary_text(w)
