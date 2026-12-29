"""Shtudio Scout against a local stand-in for the YouTube Data API: scan, outlier maths, patterns, quota, ideas, page."""
import asyncio
import datetime as dt
import json
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scout  # noqa: E402
import scout_app  # noqa: E402

NOW = dt.datetime(2026, 12, 25, 12, tzinfo=dt.timezone.utc)
TITLES = ["I Discovered Melee Paige...", "Paige, wtf do you know??", "Deadlock Patch Notes Explained", "Top 10 Deadlock Tips",
          "Healer Lash is BROKEN", "Deadlock but everything is PERMANENT", "Deadlock ranked gameplay", "Haze guide 2026",
          "Deadlock tier list", "Melee Vindicta is INSANE", "deadlock funny moments", "Why Deadlock is the next big thing"]


def fake_videos(n=24):
    out = {}
    for i in range(n):
        ch = f"C{i % 6}"
        hot = i % 4 == 0  # every 4th video is a hit: "melee"/caps titles
        title = TITLES[i % len(TITLES)] + ("" if i < len(TITLES) else f" part {i}")
        if hot:
            title = "MELEE " + title
        out[f"v{i}"] = {"channel": ch, "title": title, "views": (50000 if hot else 2000) + i * 10,
                        "secs": 230 if hot else 900 + i * 30,
                        "published": (NOW - dt.timedelta(days=1 + i, hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    return out


def youtube():
    vids = fake_videos()
    recent = {f"C{c}": [f"r{c}_{k}" for k in range(5)] for c in range(6)}
    calls = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _out(self, d, code=200):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(d).encode())

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            ep = u.path.rsplit("/", 1)[-1]
            calls.append(ep)
            if q.get("key") == "QUOTA":
                return self._out({"error": {"errors": [{"reason": "quotaExceeded"}]}}, 403)
            if q.get("key") != "KEY":
                return self._out({"error": {"errors": [{"reason": "keyInvalid"}]}}, 400)
            if ep == "search":
                ids = sorted(vids, key=lambda k: int(k[1:]))
                start = int(q.get("pageToken") or 0)
                page = ids[start:start + 10]
                d = {"items": [{"id": {"videoId": v}} for v in page]}
                if start + 10 < len(ids):
                    d["nextPageToken"] = str(start + 10)
                return self._out(d)
            if ep == "videos":
                items = []
                for v in q["id"].split(","):
                    if v in vids:
                        x = vids[v]
                        items.append({"id": v, "snippet": {"title": x["title"], "channelTitle": "Chan " + x["channel"], "channelId": x["channel"],
                                                           "publishedAt": x["published"], "thumbnails": {"medium": {"url": "data:,"}}},
                                      "statistics": {"viewCount": str(x["views"]), "likeCount": "5"},
                                      "contentDetails": {"duration": f"PT{x['secs'] // 60}M{x['secs'] % 60}S"}})
                    elif v.startswith("r"):  # a channel's recent uploads: 1000 views each, C5 has 4000
                        items.append({"id": v, "statistics": {"viewCount": "4000" if v.startswith("r5") else "1000"}})
                return self._out({"items": items})
            if ep == "channels":
                items = [{"id": c, "statistics": {"subscriberCount": str(500 * (int(c[1:]) + 1)), "videoCount": "10", "viewCount": "20000",
                                                  **({"hiddenSubscriberCount": True} if c == "C3" else {})},
                          "contentDetails": {"relatedPlaylists": {"uploads": "UU" + c}}} for c in q["id"].split(",")]
                return self._out({"items": items})
            if ep == "playlistItems":
                c = q["playlistId"][2:]
                if c == "C4":
                    return self._out({"error": {"errors": [{"reason": "playlistNotFound"}]}}, 404)
                return self._out({"items": [{"contentDetails": {"videoId": v}} for v in recent[c]]})
            self._out({}, 404)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}", calls


def test_scan_maths_and_quota():
    srv, api, calls = youtube()
    spent = []
    yt = scout.YouTube("KEY", api, ledger=spent.append)
    r = scout.scan(yt, "deadlock", days=30, pages=2, now=NOW)
    assert len(r["videos"]) == 20 and calls.count("search") == 2  # 2 pages of 10
    assert r["units"] == sum(spent) == 200 + 1 + 1 + 5 + 1  # search pages, videos, channels, 5 playlists, recent views
    v0 = next(v for v in r["videos"] if v["id"] == "v0")
    assert v0["normal"] == 1000 and not v0["normal_est"] and v0["x_normal"] == 50.0 and v0["x_subs"] == 100.0
    assert v0["secs"] == 230 and v0["per_day"] == round(50000 / 1)
    v3 = next(v for v in r["videos"] if v["id"] == "v3")
    assert v3["subs"] is None and v3["x_subs"] is None  # hidden subscriber count
    v4 = next(v for v in r["videos"] if v["id"] == "v4")
    assert v4["normal_est"] and v4["normal"] == 2000  # no uploads list: lifetime average (20000 / 10)
    with pytest.raises(scout.ScoutError, match="API key"):
        scout.scan(scout.YouTube("BAD", api), "x", now=NOW)
    with pytest.raises(scout.ScoutError, match="quota"):
        scout.scan(scout.YouTube("QUOTA", api), "x", now=NOW)
    with pytest.raises(scout.ScoutError, match="Add your"):
        scout.YouTube("", api).get("search")
    srv.shutdown()


def test_patterns():
    srv, api, _ = youtube()
    r = scout.scan(scout.YouTube("KEY", api), "deadlock", pages=3, now=NOW)
    p = scout.patterns(r["videos"], scout.FALLBACK_HEROES_FULL, tz_minutes=-300)
    assert p["n"] == 24 and p["top_n"] == 6
    assert p["words"][0]["word"] == "melee" and p["words"][0]["lift"] > 3
    caps = next(s for s in p["shapes"] if s["shape"] == "ALL-CAPS word")
    assert caps["top_pct"] == 100
    assert p["lengths"][0]["length"] == "1-4 min" and p["lengths"][0]["in_top"] == 6
    assert {h["hero"] for h in p["heroes"]} >= {"Paige"}
    assert sum(d["videos"] for d in p["days"]) == 24 and sum(h["videos"] for h in p["hours"]) == 24
    assert scout.patterns(r["videos"][:5])["note"]
    assert scout.heroes_in("Mo & Krill and grey talon", scout.FALLBACK_HEROES_FULL) == ["Grey Talon", "Mo & Krill"]
    assert scout.heroes_in("Shivering cold", ["Shiv"]) == []
    srv.shutdown()


def test_store(tmp_path):
    s = scout.Store(tmp_path)
    s.spend(300)
    assert scout.Store(tmp_path).quota() == 0 and s.quota() == 300  # (not saved yet) / counted
    s.save()
    assert scout.Store(tmp_path).quota() == 300
    name = s.save_scan({"query": "Dead lock!", "at": "x", "videos": [{"id": "a"}]})
    assert s.scans()[0]["file"] == name and s.load_scan(name)["query"] == "Dead lock!"
    with pytest.raises(scout.ScoutError):
        s.load_scan("../scout.json")
    v = {"id": "a", "title": "T", "views": 5}
    s.set_idea(v, True, "my angle")
    s.set_idea(dict(v, views=9), True)  # again: keeps the note
    assert s.d["ideas"][0]["note"] == "my angle" and s.d["ideas"][0]["views"] == 9 and len(s.d["ideas"]) == 1
    assert s.set_idea(v, False) == []
    assert s.heroes() == scout.FALLBACK_HEROES_FULL
    kit = tmp_path / ".vidgrab-kit" / "heroes"
    kit.mkdir(parents=True)
    for n in ["Abrams.png", "Apollo MM.png", "MapEasyCampIcon.png"]:
        (kit / n).write_bytes(b"x")
    assert s.heroes() == ["Abrams", "Apollo"]
    csv = scout.csv_text([{"id": "a", "title": "T, with comma", "channel": "C", "subs": None, "views": 5, "per_day": 1,
                           "x_normal": None, "x_subs": None, "secs": 3700, "published": "p"}])
    assert '"T, with comma"' in csv and "1:01:40" in csv and "https://youtu.be/a" in csv


def test_page(tmp_path):
    srv, api, _ = youtube()
    scout_app.Handler.store = scout.Store(tmp_path)
    scout_app.Handler.api = api
    scout_app.Handler.job = {"running": False, "say": "", "error": None, "file": None}
    app = ThreadingHTTPServer(("127.0.0.1", 0), scout_app.Handler)
    threading.Thread(target=app.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{app.server_port}"
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1300, "height": 850})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_selector("#setup:not([hidden])")
            await pg.fill("#keyin", "KEY")
            await pg.click("#keysave")
            await pg.wait_for_selector("#videos:not([hidden])")
            await pg.select_option("#days", "365")
            await pg.click("#scan")
            await pg.wait_for_function("document.querySelectorAll('.v[data-id]').length === 24", timeout=15000)
            first = await pg.get_attribute(".v[data-id]", "data-id")
            assert first == "v20"  # biggest x normal first (50,200 views on a 1,000 normal)
            assert (await pg.text_content("#quota")).startswith("308 /")  # 3 search pages + 8 small calls
            await pg.click('#kind [data-kind="long"]')
            assert await pg.locator(".v[data-id]").count() == 18
            await pg.click('#kind [data-kind=""]')
            await pg.click('[data-idea="v4"]')
            await pg.wait_for_function("document.getElementById('n-ideas').textContent === '1'")
            await pg.click('[data-tab="patterns"]')
            await pg.wait_for_selector(".card h3")
            assert "melee" in (await pg.text_content("#pbody")).lower()
            await pg.click('[data-tab="ideas"]')
            await pg.fill("textarea[data-note]", "Do it with Graves")
            await pg.locator("textarea[data-note]").blur()
            await pg.wait_for_function("window.scoutTest.state().state.ideas[0].note === 'Do it with Graves'")
            assert not errs, errs
            await b.close()

    asyncio.run(main())
    assert scout.Store(tmp_path).d["ideas"][0]["note"] == "Do it with Graves"
    app.shutdown()
    srv.shutdown()


def test_bad_input_gets_plain_answers(tmp_path):
    scout_app.Handler.store = scout.Store(tmp_path)
    app = ThreadingHTTPServer(("127.0.0.1", 0), scout_app.Handler)
    threading.Thread(target=app.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{app.server_port}/api/action"

    def call(body, raw=False):
        req = urllib.request.Request(base, body if raw else json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(req)
            return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
    assert call(b"[]", raw=True)[0] == 400
    assert call({"action": "settings", "days": "lots", "pages": [3]}) == (200, {"ok": True})
    s = scout.Store(tmp_path).d["settings"]
    assert s["days"] == 30 and s["pages"] == 3  # odd values: the defaults stay
    assert call({"action": "load", "file": None})[0] == 400
    assert call({"action": "idea", "video": "nope"})[0] == 400
    assert call({"action": "patterns", "file": {"x": 1}})[0] == 400
    app.shutdown()


def test_quota_day_summer_time_csv_and_quota_running_out(tmp_path):
    s = scout.Store(tmp_path)
    U = dt.timezone.utc
    assert s.quota_day(dt.datetime(2026, 7, 15, 7, 30, tzinfo=U)) == "2026-07-15"  # 00:30 PDT
    assert s.quota_day(dt.datetime(2026, 1, 15, 7, 30, tzinfo=U)) == "2026-01-14"  # 23:30 PST
    csv = scout.csv_text([{"id": "a", "title": "=HYPERLINK(1)", "channel": "+chan", "subs": 1, "views": 1, "per_day": 1,
                           "x_normal": 1, "x_subs": 1, "secs": 5, "published": "p"}])
    assert "'=HYPERLINK(1)" in csv and "'+chan" in csv
    assert scout.scan_cost(6, True) >= 100 * 6 + 6 * 50  # (one unit per channel counted)
    # the quota runs out while reading channel normals: the scan is still saved, with lifetime averages
    srv, api, _ = youtube()
    left = {"n": 5}

    class Tight(scout.YouTube):
        def get(self, endpoint, cost=1, **p):
            if endpoint == "playlistItems":
                left["n"] -= 1
                if left["n"] < 0:
                    raise scout.ScoutError("Today's YouTube quota is used up (it resets at midnight Pacific time).")
            return super().get(endpoint, cost, **p)
    left["n"] = 2
    r = scout.scan(Tight("KEY", api), "deadlock", pages=2, now=NOW)
    assert r["cut"] == ["channel normals"] and len(r["videos"]) == 20
    assert any(v["normal_est"] for v in r["videos"]) and any(not v["normal_est"] for v in r["videos"])
    srv.shutdown()
