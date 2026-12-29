"""Shtudio Scout: speed and two windows at once (the scan list read once, patterns on a big scan, ideas starred from
two windows, one poll while a scan runs, the newest patterns answer wins, the app restarting)."""
import asyncio
import datetime as dt
import json
import random
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scout  # noqa: E402
import scout_app  # noqa: E402

WORDS = "deadlock haze wraith insane build guide best patch broken clutch ranked tips why how never pro combo secret op meta".split()


def fake_scan(n, seed=1):
    rnd = random.Random(seed)
    vs = []
    for i in range(n):
        views, normal = rnd.randint(100, 2_000_000), rnd.randint(100, 200_000)
        subs = rnd.choice([None, rnd.randint(10, 10 ** 6)])
        title = " ".join(rnd.choice(WORDS) for _ in range(rnd.randint(4, 9))) + (" Haze" if i % 3 == 0 else "")
        vs.append({"id": f"v{i:05d}", "title": title.upper() + "!" if i % 5 == 0 else title, "channel": f"c{i % 40}",
                   "channel_id": f"c{i % 40}", "thumb": "", "views": views, "secs": rnd.randint(10, 3000), "subs": subs,
                   "normal": normal, "normal_est": False, "age_days": 3.0, "per_day": views // 3,
                   "published": (dt.datetime(2026, 12, 1) + dt.timedelta(hours=rnd.randint(0, 600))).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "x_normal": round(views / normal, 2), "x_subs": round(views / subs, 2) if subs else None})
    return {"query": "deadlock", "days": 30, "at": "2026-12-20T10:00:00Z", "videos": vs, "units": 400, "channels": 40, "cut": []}


def test_scan_list_reads_each_file_once(tmp_path, monkeypatch):
    st = scout.Store(tmp_path)
    for k in range(5):
        (st.dir / f"scan-2026122{k}-100000-deadlock.json").write_text(json.dumps(fake_scan(50, k)))
    reads = []
    real = json.loads
    monkeypatch.setattr(scout.json, "loads", lambda s, *a, **kw: (reads.append(1), real(s, *a, **kw))[1])
    first = st.scans()
    assert len(first) == 5 and len(reads) == 5 and first[0]["videos"] == 50
    assert st.scans() == first and len(reads) == 5  # (asked every second while a scan runs: nothing read again)
    f = st.dir / first[0]["file"]
    f.write_text(json.dumps(fake_scan(7)))  # changed: read again
    (st.dir / first[-1]["file"]).unlink()  # gone: dropped from the list
    again = st.scans()
    assert len(again) == 4 and again[0]["videos"] == 7 and len(reads) == 6 and first[-1]["file"] not in st._summaries


def test_patterns_on_a_big_scan(tmp_path):
    vs = fake_scan(300)["videos"]
    t = time.perf_counter()
    for score in ("x_normal", "x_subs", "per_day"):
        p = scout.patterns(json.loads(json.dumps(vs)), scout.FALLBACK_HEROES_FULL, 60, score)
        assert p["n"] > 100 and p["top_n"] == max(3, int(p["n"] * 0.25))
        assert sum(r["in_top"] for r in p["lengths"]) == p["top_n"] and sum(r["in_top"] for r in p["days"]) == p["top_n"]
        haze = next(r for r in p["heroes"] if r["hero"] == "Haze")
        assert haze["videos"] == sum(1 for v in vs if v.get(score) is not None and "haze" in v["title"].lower())
    assert time.perf_counter() - t < 1.5  # (0.2 s before, now 0.07: each title's words were split again for every word counted)
    # two videos alike in every field: one in the winners doesn't make the other one count as a winner
    twin = dict(vs[0], x_normal=0.01)
    p = scout.patterns([dict(v, x_normal=float(i)) for i, v in enumerate(vs[:11])] + [dict(twin), dict(twin)], [], 0)
    assert sum(r["in_top"] for r in p["lengths"]) == p["top_n"]


def test_ideas_from_two_windows_at_once(tmp_path):
    st = scout.Store(tmp_path)
    go = threading.Barrier(10)

    def star(i):
        go.wait()
        st.set_idea({"id": f"v{i}", "title": f"t{i}"}, True)
        st.spend(1)
    ts = [threading.Thread(target=star, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    again = scout.Store(tmp_path)
    assert len(again.d["ideas"]) == 10 and st.quota() == 10


def test_page_one_poll_newest_patterns_and_restart(tmp_path):
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright
    st = scout.Store(tmp_path)
    st.d["settings"]["key"] = "KEY"
    st.save()
    (st.dir / "scan-20261220-100000-deadlock.json").write_text(json.dumps(fake_scan(300)))
    scout_app.Handler.store = st
    scout_app.Handler.job = {"running": False, "say": "", "error": None, "file": None}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), scout_app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_port

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page()
            await pg.route("https://i.ytimg.com/**", lambda r: r.fulfill(status=200, body=b"", content_type="image/jpeg"))
            polls, errs = [], []
            pg.on("request", lambda r: "/api/state" in r.url and polls.append(time.time()))
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(f"http://127.0.0.1:{port}/")
            await pg.wait_for_function("document.querySelectorAll('.v[data-id]').length > 100")
            # a scan is running (started in another window); Scan pressed here five times
            scout_app.Handler.job.update(running=True, say="Searching YouTube…")
            real = scout_app.Handler._start_scan
            scout_app.Handler._start_scan = lambda self: {"job": self.job}
            try:
                for _ in range(5):
                    await pg.evaluate("document.getElementById('scan').disabled = false; document.getElementById('scan').click()")
                    await pg.wait_for_timeout(80)
                await pg.wait_for_timeout(300)
                n0 = len(polls)
                await pg.wait_for_timeout(2700)
                assert len(polls) - n0 <= 4, len(polls) - n0  # (one poll every 0.9 s; it was one per press: 15)
            finally:
                scout_app.Handler.job.update(running=False)
                scout_app.Handler._start_scan = real
            # patterns: the score changed quickly; the last one picked is the one shown
            await pg.click('[data-tab="patterns"]')
            for v in ("x_subs", "per_day", "x_normal", "x_subs"):
                await pg.select_option("#pscore", v)
            await pg.wait_for_function("document.querySelector('#pbody .card')")
            await pg.wait_for_timeout(600)
            assert "× subs are" in await pg.text_content("#pbody .hint")
            # the app stops and comes back
            srv.shutdown()
            srv.server_close()
            await pg.evaluate("document.dispatchEvent(new Event('visibilitychange', { bubbles: true }))")  # (back to this window)
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Trying again')")
            again = ThreadingHTTPServer(("127.0.0.1", port), scout_app.Handler)
            threading.Thread(target=again.serve_forever, daemon=True).start()
            try:
                await pg.wait_for_function("document.getElementById('toast').textContent.includes('Connected again')", timeout=8000)
            finally:
                again.shutdown()
                again.server_close()
            assert not errs, errs
            await b.close()

    asyncio.run(main())
