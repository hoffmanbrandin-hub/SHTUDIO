"""Shtudio Sounds: indexing, search, tags, favourites, packs, Freesound (against a local stand-in), and the page."""
import asyncio
import json
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sounds  # noqa: E402
import sounds_app  # noqa: E402


def tone(path, secs, freq=440):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f={freq}:d={secs}", str(path)], check=True)
    return path


@pytest.fixture()
def lib(tmp_path):
    L = sounds.Library(tmp_path / "lib")
    tone(L.root / "Whooshes" / "big whoosh.wav", 0.8)
    tone(L.root / "Whooshes" / "soft_whoosh.mp3", 2.5, 660)
    tone(L.root / "vine boom.ogg", 1.2, 90)
    L.scan()
    return L


def test_scan_and_search(lib, tmp_path):
    s = lib.search()
    assert s["count"] == 3 and [x["name"] for x in s["sounds"]] == ["big whoosh", "soft_whoosh", "vine boom"]
    big = s["sounds"][0]
    assert big["pack"] == "Whooshes" and abs(big["dur"] - 0.8) < 0.1 and len(big["peaks"]) <= sounds.THUMB
    assert lib.search("whoosh soft")["count"] == 1  # words in any order; "_" counts as a space
    assert lib.search(max_dur=1)["count"] == 1
    assert lib.search(sort="length")["sounds"][0]["name"] == "big whoosh"
    assert lib.search(pack="Whooshes")["count"] == 2
    vb = lib.search("boom")["sounds"][0]
    assert vb["pack"] == "Sounds"  # loose in the folder: the folder's own name
    # tags + favourites, kept across a fresh load
    lib.set_tags(vb["key"], ["Meme", " meme ", "bass"])
    lib.set_fav(vb["key"], True)
    L2 = sounds.Library(tmp_path / "lib")
    assert L2.search(tag="meme")["sounds"][0]["tags"] == ["bass", "meme"]
    assert L2.search(fav=True)["count"] == 1 and L2.search("bass")["count"] == 1
    o = L2.overview()
    assert o["packs"] == {"Sounds": 1, "Whooshes": 2} and o["tags"] == {"bass": 1, "meme": 1} and o["favs"] == 1
    # rescanning: nothing new; a deleted file goes away
    assert L2.scan()["new"] == 0
    (L2.root / "vine boom.ogg").unlink()
    assert L2.scan()["total"] == 2 and L2.overview()["favs"] == 0


def test_extra_folders_and_packs(lib, tmp_path):
    splice = tmp_path / "Splice" / "Samples"
    tone(splice / "Drums" / "kick 01.wav", 0.3, 60)
    (splice / ".cache").mkdir()
    tone(splice / ".cache" / "hidden.wav", 0.3)
    (splice / "notes.txt").write_text("not a sound")
    lib.add_folder(str(splice))
    lib.scan()
    hit = lib.search("kick")["sounds"]
    assert len(hit) == 1 and hit[0]["pack"] == "Drums" and lib.file_of(hit[0]["key"]).is_file()
    assert lib.search("hidden")["count"] == 0
    lib.remove_folder(str(splice))
    assert lib.search("kick")["count"] == 0 and (splice / "Drums" / "kick 01.wav").is_file()  # files never touched
    # a .zip pack (folders kept; junk and escapes skipped)
    z = tmp_path / "Meme Pack.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(tone(tmp_path / "x" / "bruh.wav", 0.4), "sfx/bruh.wav")
        zf.writestr("../evil.wav", b"x")
        zf.writestr("__MACOSX/sfx/._bruh.wav", b"x")
        zf.writestr("readme.txt", "hi")
    assert lib.import_file("Meme Pack.zip", z) == 1
    assert (lib.root / "Meme Pack" / "sfx" / "bruh.wav").is_file() and not (lib.root.parent / "evil.wav").exists()
    with pytest.raises(ValueError):
        lib.import_file("photo.png", z)


def _freesound(saved_preview):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            if u.path == "/search/":
                raw = urllib.parse.parse_qs(u.query, keep_blank_values=True)
                if q.get("token") != "KEY":
                    self.send_response(401)
                    self.end_headers()
                    return
                if "filter" in raw and not raw["filter"][0].strip():  # (as the real one does)
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b'{"detail": "Invalid filter."}')
                    return
                port = srv.server_port
                res = [{"id": 11, "name": "Whoosh Fast.wav", "duration": 0.9, "username": "anna",
                        "license": "http://creativecommons.org/licenses/by/4.0/", "url": "https://freesound.org/s/11/",
                        "tags": ["whoosh", "swish"], "num_downloads": 900,
                        "previews": {"preview-hq-mp3": f"http://127.0.0.1:{port}/p/11.mp3"}},
                       {"id": 12, "name": "Ding", "duration": 0.4, "username": "bo",
                        "license": "http://creativecommons.org/publicdomain/zero/1.0/", "url": "https://freesound.org/s/12/",
                        "previews": {"preview-hq-mp3": f"http://127.0.0.1:{port}/p/12.mp3"}}]
                body = json.dumps({"count": 2, "next": None, "results": res}).encode()
            else:
                body = saved_preview
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_freesound_search_save_and_credits(lib, tmp_path):
    srv = _freesound(tone(tmp_path / "p.mp3", 0.9).read_bytes())
    api = f"http://127.0.0.1:{srv.server_port}"
    with pytest.raises(ValueError, match="API key"):
        lib.freesound_search("whoosh", api=api)
    lib.db["settings"]["freesound_key"] = "WRONG"
    with pytest.raises(ValueError, match="refused"):
        lib.freesound_search("whoosh", api=api)
    lib.db["settings"]["freesound_key"] = "KEY"
    r = lib.freesound_search("whoosh", api=api)["results"]
    assert [x["license_short"] for x in r] == ["CC BY", "CC0"]
    assert len(lib.freesound_search("whoosh", max_dur=3, api=api)["results"]) == 2
    with pytest.raises(ValueError, match=r"\(400\): Invalid filter"):  # (an error says what Freesound said)
        sounds._get_json(api + "/search/?token=KEY&filter=")
    keys = [lib.freesound_save(x) for x in r]
    it = lib.item(keys[0])
    assert it["pack"] == "Freesound" and it["info"]["author"] == "anna" and "whoosh" in it["tags"] and it["dur"] > 0.5
    assert lib.credits() == ['"Whoosh Fast.wav" by anna (https://freesound.org/s/11/), CC BY']  # CC0 needs none
    assert lib.freesound_save(r[0]) == keys[0]  # saving again: same file
    with pytest.raises(ValueError):
        lib.freesound_save(dict(r[0], preview="file:///etc/passwd"))
    srv.shutdown()


@pytest.fixture()
def app(lib):
    sounds_app.Handler.lib = lib
    sounds_app.Handler.scanning = {"running": False, "done": 0, "total": 0, "result": None}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), sounds_app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_server_audio_ranges_and_waves(app, lib):
    key = lib.search("vine")["sounds"][0]["key"]
    q = urllib.parse.quote(key)
    req = urllib.request.Request(f"{app}/audio?key={q}", headers={"Range": "bytes=10-19"})
    with urllib.request.urlopen(req) as r:
        assert r.status == 206 and r.headers["Content-Range"].endswith(f"/{lib.file_of(key).stat().st_size}") and len(r.read()) == 10
    w = json.loads(urllib.request.urlopen(f"{app}/api/wave?key={q}").read())
    assert w["rate"] == 100 and 100 < len(w["peaks"]) < 140
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"{app}/audio?key=" + urllib.parse.quote("5:/etc/|passwd"))
    bad = urllib.request.Request(f"{app}/api/action", data=b'{"action":"scan"}', headers={"Origin": "http://evil.example"})
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(bad)


def test_page(app, lib, tmp_path):
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright
    drop = tone(tmp_path / "drop" / "airhorn.wav", 0.6, 880)

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1100, "height": 800})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(app)
            await pg.wait_for_selector(".row")
            assert await pg.locator(".row").count() == 3
            await pg.fill("#q", "whoosh")
            await pg.wait_for_function("document.querySelectorAll('.row').length === 2")
            await pg.keyboard.press("ArrowDown")  # picks + plays the first
            await pg.wait_for_function("window.soundsTest.state().sel === 0 && !document.getElementById('player').hidden")
            assert await pg.text_content("#p-name") == "big whoosh"
            await pg.wait_for_function("window.soundsTest.state().wave && window.soundsTest.state().wave.peaks.length > 50")
            await pg.click("#list")  # off the search box: single keys work
            await pg.keyboard.press("f")
            await pg.wait_for_function("document.getElementById('n-fav').textContent === '1'")
            await pg.keyboard.press("t")
            await pg.keyboard.type("transition")
            await pg.keyboard.press("Enter")
            await pg.wait_for_selector('#tags [data-tag="transition"]')
            await pg.fill("#q", "")
            await pg.click('#tags [data-tag="transition"]')
            await pg.wait_for_function("document.querySelectorAll('.row').length === 1")
            await pg.click("#clearf")
            await pg.click('[data-view="fav"]')
            await pg.wait_for_function("document.querySelectorAll('.row').length === 1")
            await pg.click('[data-view="all"]')
            # dropping a file adds it to the library
            dt = await pg.evaluate_handle(
                """async (b64) => { const dt = new DataTransfer();
                const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
                dt.items.add(new File([bytes], 'airhorn.wav', {type: 'audio/wav'})); return dt; }""",
                __import__("base64").b64encode(drop.read_bytes()).decode())
            await pg.dispatch_event("body", "dragenter", {"dataTransfer": dt})
            await pg.dispatch_event("body", "drop", {"dataTransfer": dt})
            await pg.wait_for_function("document.getElementById('n-all').textContent === '4'")
            assert (lib.root / "Dropped" / "airhorn.wav").is_file()
            # Freesound without a key: the how-to
            await pg.click('[data-view="free"]')
            assert await pg.is_visible("#fs-key")
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_bad_input_gets_plain_answers(app, lib, tmp_path):
    def call(path, body, raw=False):
        req = urllib.request.Request(app + path, body if raw else json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(req)
            return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
    assert call("/api/action", b"null", raw=True)[0] == 400
    assert call("/api/action", {"action": "tags", "key": ["x"], "tags": {"a": 1}})[0] == 400
    code, d = call("/api/action", {"action": "add_folder", "path": "a" * 5000})
    assert code == 400 and "No folder" in d["error"]
    code, d = call("/api/action", {"action": "freesound_save", "result": {"preview": "https://x/y.mp3"}})
    assert code == 400 and "id" in d["error"]
    code, d = call("/api/upload?name=pack.zip", b"PK\x03\x04 not really a zip", raw=True)
    assert code == 400 and "damaged" in d["error"]
    assert json.loads(urllib.request.urlopen(app + "/api/search?max=abc").read())["count"] == 3
    assert "ffmpeg" in json.loads(urllib.request.urlopen(app + "/api/overview").read())


def test_search_during_scan_and_folder_added_mid_scan(tmp_path):
    L = sounds.Library(tmp_path / "lib")
    for i in range(30):  # (.mp3: read by ffmpeg, so the scan lasts long enough to add a folder during it; .wav is quicker)
        tone(L.root / "Big pack" / f"hit {i:02d}.mp3", 0.2, 200 + i * 10)
    st = {"running": False, "done": 0, "total": 0, "result": None}
    sounds_app.start_scan(L, st)
    errs, extra = [], tmp_path / "Splice"
    tone(extra / "hi-hat open.wav", 0.2, 900)
    added = False
    while st["running"]:
        try:
            L.search("hit")
            L.overview()
            if not added and st["done"] > 3:
                L.add_folder(str(extra))  # (added while the scan runs: it must still get read)
                sounds_app.start_scan(L, st)
                added = True
        except RuntimeError as e:
            errs.append(str(e))
    assert not errs
    for _ in range(200):  # (the follow-up scan)
        if not st["running"]:
            break
        __import__("time").sleep(0.05)
    assert L.search("hi-hat")["count"] == 1 and L.search("hi hat")["count"] == 1
    assert L.search("splice")["count"] == 1  # (the pack name is searchable too)
