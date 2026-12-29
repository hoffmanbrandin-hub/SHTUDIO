"""Shtudio Sounds: speed, leaks and two windows at once (the quick .wav reader, one scan at a time, tags from two
windows, a big index, one playhead loop, the waveform asked for once the arrowing stops, the app restarting)."""
import asyncio
import json
import math
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sounds  # noqa: E402
import sounds_app  # noqa: E402


def wav(path, secs, rate=8000, ch=1, width=2, freq=300):
    """A .wav written by Python (no ffmpeg): quicker for lots of files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(rate * secs)
    top = (1 << (8 * width - 1)) - 1
    frames = bytearray()
    for k in range(n):
        v = int(top * 0.5 * math.sin(2 * math.pi * freq * k / rate) * (k / n))  # (gets louder: a shape to compare)
        frames += v.to_bytes(width, "little", signed=True) * ch
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


def test_wav_read_without_ffmpeg_matches_ffmpeg(tmp_path):
    for i, (rate, ch, width) in enumerate([(44100, 1, 2), (48000, 2, 2), (44100, 2, 3), (96000, 1, 4)]):
        f = wav(tmp_path / f"t{i}.wav", 1.3, rate, ch, width)
        assert sounds._wav_samples(f, 600)  # (read in Python)
        fast = sounds.peaks(f, 25)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-ac", "1", "-ar", "2000", "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        n = len(raw) // 2
        slow = [max(abs(v) for v in struct.unpack(f"<{min(80, n - j)}h", raw[2 * j: 2 * j + 2 * min(80, n - j)])) for j in range(0, n, 80)]
        slow = [v / max(slow) for v in slow]
        assert len(fast) == len(slow) and max(abs(a - b) for a, b in zip(fast, slow)) < 0.06
    (tmp_path / "fake.wav").write_bytes(b"ID3 not a wav at all")
    assert sounds._wav_samples(tmp_path / "fake.wav", 600) is None  # (ffmpeg gets a go instead)


def test_one_scan_at_a_time_from_two_windows(tmp_path, monkeypatch):
    L = sounds.Library(tmp_path / "lib")
    wav(L.root / "a.wav", 0.1)
    running, most, calls = [0], [0], [0]
    real = L.scan

    def slow_scan(on_progress=None):
        running[0] += 1
        most[0] = max(most[0], running[0])
        calls[0] += 1
        time.sleep(0.15)
        try:
            return real(on_progress)
        finally:
            running[0] -= 1
    monkeypatch.setattr(L, "scan", slow_scan)
    st = {"running": False, "done": 0, "total": 0, "result": None}
    go = threading.Barrier(8)
    ts = [threading.Thread(target=lambda: (go.wait(), sounds_app.start_scan(L, st))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for _ in range(100):
        if not st["running"]:
            break
        time.sleep(0.05)
    assert not st["running"] and most[0] == 1 and calls[0] <= 2  # (one scan, plus at most one more pass)


def test_tags_from_two_windows_dont_undo_each_other(tmp_path):
    L = sounds.Library(tmp_path / "lib")
    wav(L.root / "boom.wav", 0.1)
    L.scan()
    key = L.search()["sounds"][0]["key"]
    # both windows show no tags; each adds one, then one removes its own
    L.set_tags(key, add=["meme"])
    L.set_tags(key, add=["bass"])
    assert L.item(key)["tags"] == ["bass", "meme"]
    L.set_tags(key, remove=["meme"])
    assert L.item(key)["tags"] == ["bass"]
    assert L.set_tags(key, ["A", " a "]) == ["a"]  # (a whole list still replaces them)
    # at the same moment, from many threads, with saving going on
    ts = [threading.Thread(target=L.set_tags, args=(key,), kwargs={"add": [f"t{i}"]}) for i in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(sounds.Library(tmp_path / "lib").item(key)["tags"]) == 13


def test_big_index_search_and_side_bar(tmp_path):
    L = sounds.Library(tmp_path / "lib")
    folder = str(L.root)
    for i in range(5000):
        rel = f"pack{i % 20}/sub/{'whoosh' if i % 3 else 'boom'}_{i}.wav"
        L.db["files"][f"{len(folder)}:{folder}|{rel}"] = {"folder": folder, "rel": rel, "mtime": 0, "size": 1, "dur": i % 7,
                                                          "peaks": [0.5] * 8, "added": i, "ff": True}
    keys = list(L.db["files"])
    L.db["fav"] = keys[:2000]
    for k in keys[:100]:
        L.db["tags"][k] = ["hit"]
    t = time.perf_counter()
    o = L.overview()
    r = L.search("whoosh pack1", sort="new")
    took = time.perf_counter() - t
    assert o["total"] == 5000 and o["favs"] == 2000 and o["tags"] == {"hit": 100} and len(o["packs"]) == 20
    assert r["count"] == sum(1 for k in keys if "whoosh" in k and "pack1" in k) and len(r["sounds"]) == 500
    assert r["sounds"][0]["added"] > r["sounds"][-1]["added"] and r["sounds"][0]["fav"] is False
    assert L.search(fav=True, tag="hit")["count"] == 100
    assert took < 0.5, took  # (was 0.8 s: each favourite looked through every file)


@pytest.fixture()
def big_app(tmp_path):
    L = sounds.Library(tmp_path / "lib")
    for i in range(40):
        wav(L.root / "Beds" / f"bed {i:02d}.wav", 4, freq=200 + 5 * i)
    L.scan()
    sounds_app.Handler.lib = L
    sounds_app.Handler.scanning = {"running": False, "done": 0, "total": 0, "result": None}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), sounds_app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, L
    srv.shutdown()
    srv.server_close()


def test_page_arrowing_and_app_restart(big_app):
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright
    srv, L = big_app
    port = srv.server_port

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
            pg = await b.new_page()
            errs, waves = [], []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("request", lambda r: "/api/wave" in r.url and waves.append(r.url))
            await pg.add_init_script("window.__draws = 0; const o = CanvasRenderingContext2D.prototype.clearRect;"
                                     "CanvasRenderingContext2D.prototype.clearRect = function (...a) { window.__draws++; return o.apply(this, a); }")
            await pg.goto(f"http://127.0.0.1:{port}/")
            await pg.wait_for_function("document.querySelectorAll('.row').length === 40")
            await pg.focus("#q")
            for _ in range(25):
                await pg.keyboard.press("ArrowDown")
                await pg.wait_for_timeout(40)
            await pg.wait_for_function("window.soundsTest.state().wave && !window.soundsTest.audio().paused")
            assert len(waves) <= 3, len(waves)  # (one per row arrowed onto, before)
            d0 = await pg.evaluate("window.__draws")
            await pg.wait_for_timeout(1000)
            assert await pg.evaluate("window.__draws") - d0 < 100  # one playhead loop (~60 a second; it was 25 loops)
            # the app stops: one plain message, a few quiet checks, then it carries on by itself
            srv.shutdown()
            srv.server_close()
            await pg.fill("#q", "bed 1")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Trying again')")
            fails = []
            pg.on("requestfailed", lambda r: fails.append(r.url))
            await pg.wait_for_timeout(3500)
            assert len(fails) <= 3, fails
            again = ThreadingHTTPServer(("127.0.0.1", port), sounds_app.Handler)
            threading.Thread(target=again.serve_forever, daemon=True).start()
            try:
                await pg.wait_for_function("document.getElementById('toast').textContent.includes('Connected again')", timeout=8000)
                await pg.wait_for_function(f"document.querySelectorAll('.row').length === {L.search('bed 1')['count']}")  # (typed while away)
            finally:
                again.shutdown()
                again.server_close()
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_wave_cache_is_bounded_and_shared_safely(tmp_path):
    L = sounds.Library(tmp_path / "lib")
    for i in range(70):
        wav(L.root / f"s{i}.wav", 0.05)
    L.scan()
    keys = [s["key"] for s in L.search()["sounds"]]
    ts = [threading.Thread(target=lambda k=k: sounds_app.wave_of(k, L.file_of(k))) for k in keys + keys[:20]]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(sounds_app._waves) == 64


def test_cut_off_upload_leaves_no_part_file(tmp_path):
    L = sounds.Library(tmp_path / "lib")
    sounds_app.Handler.lib = L
    srv = ThreadingHTTPServer(("127.0.0.1", 0), sounds_app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        import socket
        s = socket.create_connection(("127.0.0.1", srv.server_port))
        s.sendall(b"POST /api/upload?name=x.wav HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 100000\r\n\r\n" + b"x" * 5000)
        s.close()  # (the window closed part-way)
        for _ in range(40):  # (the server may not have started on it yet: wait for its .part to show up first)
            if list(L.root.glob("*.part")):
                break
            time.sleep(0.05)
        for _ in range(200):
            if not list(L.root.glob("*.part")):
                break
            time.sleep(0.05)
        assert not list(L.root.glob("*.part"))
        (L.root / "tmpabc.part").write_bytes(b"left by an app that was closed mid-upload")
        sounds.Library(tmp_path / "lib")
        assert not (L.root / "tmpabc.part").exists()
        assert json.loads(urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/api/overview").read())["total"] == 0
    finally:
        srv.shutdown()
        srv.server_close()
