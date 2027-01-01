"""The asset kit: the built-in callout pack, count-up text, and Deadlock icons fetched from the wiki (against a
local stand-in for deadlock.wiki's API, with paging)."""
import asyncio
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import pytest

import kit
import kitfetch
import scene
from conftest import post

PNG = cv2.imencode(".png", np.full((16, 16, 4), 200, np.uint8))[1].tobytes()
FILES = {"Minimap icons": ["Abrams.png", "Grey Talon.png", "MapEasyCampIcon.png"], "Hero card images": ["Abrams card.png"],
         "Item icons": [f"Item {i}.png" for i in range(5)], "Ability icons": ["Siphon Life.png"],
         "Rank badges": ["Rank Alchemist Badge.png", "Rank Eternus Badge.png", "Rank Eternus Badge.webp", "Rank Eternus Subrank 1 Large Badge.png",
                         "Rank Initiate Badge.webp", "Rank Obscurus Badge.webp", "Rank11 chalk.webp"]}
WEBP = cv2.imencode(".webp", np.dstack([np.full((16, 16, 3), 90, np.uint8), np.tile(np.uint8([0, 255]), (16, 8))]))[1].tobytes()


def _wiki():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path == "/api.php":
                q = dict(urllib.parse.parse_qsl(u.query))
                names = FILES.get(q["gcmtitle"].split(":", 1)[1], [])
                start = int(q.get("gcmcontinue", 0))
                page = names[start:start + 2]  # 2 per page: paging has to work
                d = {"query": {"pages": {str(i): {"title": f"File:{n}", "imageinfo": [
                    {"url": f"http://127.0.0.1:{srv.server_port}/f/{urllib.parse.quote(n)}", "mime": "image/png"}]}
                    for i, n in enumerate(page)}}}
                if start + 2 < len(names):
                    d["continue"] = {"gcmcontinue": str(start + 2), "continue": "gcmcontinue||"}
                body = json.dumps(d).encode()
            else:
                body = WEBP if u.path.endswith(".webp") else PNG
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_callout_pack_is_in_the_assets(tmp_path):
    names = [a["name"] for a in scene.list_assets(tmp_path) if a.get("builtin")]
    assert names == list(kit.kit()) and "Map ping" in names and "Damage number" in names
    for n in kit.kit():  # every callout survives the scene check and lands at the playhead
        Ls = scene.load_asset(tmp_path, tmp_path, n, 3.0)
        assert Ls and all(L.get("draw", {}).get("start", 3) >= 3 - 1e-9 for L in Ls), n
    dmg = scene.load_asset(tmp_path, tmp_path, "Damage number", 0)[0]
    assert dmg["count"] == {"from": 0, "to": 1250, "decimals": 0} and "{n}" in dmg["text"]
    with pytest.raises(ValueError, match="built-in"):
        scene.delete_asset(tmp_path, "Map ping")


def test_fetch_icons_from_the_wiki(tmp_path):
    srv = _wiki()
    wiki = f"http://127.0.0.1:{srv.server_port}/api.php"
    r = kitfetch.fetch(tmp_path, wiki=wiki, pause=0)
    assert r == {"new": 12, "have": 0, "failed": 0}
    ls = kitfetch.listing(tmp_path)
    assert ls["heroes"] == ["Abrams.png", "Grey Talon.png", "MapEasyCampIcon.png"] and len(ls["items"]) == 5
    assert ls["ranks"] == ["01 Initiate.png", "11 Eternus.png"]  # (today's badges only, in order)
    im = cv2.imread(str(kitfetch.icon_path(tmp_path, "ranks", "11 Eternus.png")), cv2.IMREAD_UNCHANGED)
    assert im.shape == (16, 16, 4) and im[0, 0, 3] == 0 and im[0, 1, 3] == 255  # (a PNG, still see-through)
    assert (kitfetch.icon_path(tmp_path, "ranks", "11 Eternus.png").read_bytes())[:4] == b"\x89PNG"
    assert kitfetch.fetch(tmp_path, wiki=wiki, pause=0)["have"] == 12  # again: nothing re-downloaded
    assert kitfetch.icon_path(tmp_path, "heroes", "Abrams.png") and not kitfetch.icon_path(tmp_path, "heroes", "../about.txt")
    srv.shutdown()


def test_icons_and_callouts_in_the_studio(server, tmp_path):
    lib = tmp_path / "lib"
    srv = _wiki()
    kitfetch.fetch(lib, wiki=f"http://127.0.0.1:{srv.server_port}/api.php", pause=0)
    srv.shutdown()
    _, r = post(server, "/api/new_scene", {"name": "Kit", "width": 640, "height": 360})
    url = f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}"
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1400, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            sc = lambda: pg.evaluate("window.studioTest.scene()")  # noqa: E731
            # the callout pack: Damage number counts up
            await pg.evaluate("window.studioTest.seek(1)")
            await pg.evaluate("window.studioTest.openAssets()")
            fx = pg.locator('.win[data-win="fx"]')
            await fx.locator('.fxb-list [data-id="asset:Map ping"]').wait_for()
            assert await fx.locator(".del").count() == 0  # built-ins: no delete
            await fx.locator('.fxb-list [data-id="asset:Damage number"]').dblclick()
            await pg.wait_for_function("window.studioTest.scene().layers.length > 0")
            L = (await sc())["layers"][-1]
            assert L["count"]["to"] == 1250 and L["draw"]["start"] == 1
            # Deadlock icons tab: sets, search, insert
            await fx.locator(".fxb-tab[data-tab=icons]").click()
            await fx.locator('.fxb-list [data-id="icon:heroes/Abrams.png"]').wait_for()
            await fx.locator(".fxb-q").fill("grey")
            assert await fx.locator(".fxb-list [data-id]").count() == 1
            await fx.locator(".fxb-q").fill("")
            assert await fx.locator(".fxb-list [data-id]").count() == 12
            await fx.locator('[data-act="icon-set"][data-set="ranks"]').click()
            assert await fx.locator(".fxb-list [data-id]").count() == 2 and "11" not in await fx.locator('[data-id="icon:ranks/11 Eternus.png"]').inner_text()
            await fx.locator('.fxb-list [data-id="icon:ranks/11 Eternus.png"]').dblclick()
            await pg.wait_for_function("window.studioTest.scene().layers.at(-1).name === 'Eternus'")
            await fx.locator('[data-act="icon-set"][data-set="items"]').click()
            assert await fx.locator(".fxb-list [data-id]").count() == 5
            await fx.locator('.fxb-list [data-id="icon:items/Item 3.png"]').dblclick()
            await pg.wait_for_function("window.studioTest.scene().layers.at(-1).name === 'Item 3'")
            L = (await sc())["layers"][-1]
            assert L["type"] == "image" and L["name"] == "Item 3" and L["src"].startswith("scene_assets/") and L["w_pct"] == 7
            assert not errs, errs
            await b.close()

    asyncio.run(main())
