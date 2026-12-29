"""Your handwriting -> a real font (.ttf) -> a caption look.

    new_sheet(folder_parent, name) -> a Studio scene with a guide grid: one box per character
    build_font(grab_dir, family, weight) -> fonts/<family>.ttf (+ preview png), letters found / missing
    install_font(path, family)       -> Windows: installed for this user (no admin), apps see it after a restart

How: the sheet stores where each box is (fontsheet.json next to scene.json). Every pen stroke goes to the box
its middle sits in; its outline is the same perfect-freehand outline the Studio draws; the outlines in a box are
merged, thickened by `weight`, and placed on the box's baseline / cap line, so letters line up in the font.
Extra versions of common letters (e2, e3, A2...) become private-use characters; VidGrab rotates them in
captions so repeated letters don't look stamped.
"""
import json
import math
import os
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FONT_DIR = Path(os.environ.get("VIDGRAB_USER_FONTS") or HERE / "fonts" / "yours")
SHEET_FILE = "fontsheet.json"
W, H = 3840, 2160
COLS = 14
UPM, CAP, XH, DESC = 1000, 700, 480, -230  # font units: cap height, x-height, descender

UPPER = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
LOWER = list("abcdefghijklmnopqrstuvwxyz")
DIGITS = list("0123456789")
PUNCT = list("!?.,'\":;-()&@#$%+=/*")
# second versions of the most used letters, third versions of the very most used
VARIANTS = [c + "2" for c in "etaoinsrhl"] + [c + "2" for c in "EAOTS"] + [c + "3" for c in "eao"]
PUA = 0xE000


def charset():
    return UPPER + LOWER + DIGITS + PUNCT + VARIANTS


def _glyph_name(label):
    names = {"!": "exclam", "?": "question", ".": "period", ",": "comma", "'": "quotesingle", '"': "quotedbl",
             ":": "colon", ";": "semicolon", "-": "hyphen", "(": "parenleft", ")": "parenright", "&": "ampersand",
             "@": "at", "#": "numbersign", "$": "dollar", "%": "percent", "+": "plus", "=": "equal", "/": "slash",
             "*": "asterisk", "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six",
             "7": "seven", "8": "eight", "9": "nine"}
    if len(label) == 2 and label[1] in "23":
        return f"{label[0]}.alt{int(label[1]) - 1}" + ("" if label[0].islower() else ".cap")
    return names.get(label, label)


# ------------------------------------------------------------------ the sheet
def layout():
    """[{label, box: [x0, y0, x1, y1] px, cap, xh, base, desc: guide y px}] on a W x H canvas."""
    chars = charset()
    rows = math.ceil(len(chars) / COLS)
    mx, top = 60, 70
    cw, ch = (W - 2 * mx) / COLS, (H - top - 40) / rows
    cells = []
    for i, label in enumerate(chars):
        r, c = divmod(i, COLS)
        x0, y0 = mx + c * cw, top + r * ch
        base = y0 + ch * 0.72
        unit = (base - (y0 + ch * 0.24)) / CAP  # px per font unit: cap line at 24% of the box
        cells.append({"label": label, "box": [round(x0, 1), round(y0, 1), round(x0 + cw, 1), round(y0 + ch, 1)],
                      "base": round(base, 1), "cap": round(base - CAP * unit, 1), "xh": round(base - XH * unit, 1),
                      "desc": round(base - DESC * unit, 1), "unit": unit})
    return cells


def guides_png(path, cells):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype(str(HERE / "fonts" / "Montserrat-ExtraBold.ttf"), 30)
        fh = ImageFont.truetype(str(HERE / "fonts" / "Montserrat-ExtraBold.ttf"), 26)
    except OSError:
        f = fh = ImageFont.load_default()
    d.text((60, 18), "Write one character per box, sitting on the solid line. Capitals reach the top dashed line, "
                     "small letters the middle one. Tails (g, y, p) hang below.", font=fh, fill=(255, 255, 255, 150))
    for c in cells:
        x0, y0, x1, y1 = c["box"]
        d.rectangle([x0, y0, x1, y1], outline=(255, 255, 255, 70), width=2)
        d.line([x0 + 8, c["base"], x1 - 8, c["base"]], fill=(120, 200, 255, 170), width=3)
        for yy, col in ((c["cap"], (255, 200, 120, 110)), (c["xh"], (120, 255, 160, 110)), (c["desc"], (255, 255, 255, 50))):
            for xx in range(int(x0 + 8), int(x1 - 8), 22):
                d.line([xx, yy, min(xx + 11, x1 - 8), yy], fill=col, width=2)
        lab = c["label"]
        shown = lab[0] + ("ˈˈ" if lab.endswith("3") else "ˈ") if len(lab) == 2 else lab
        d.text((x0 + 10, y0 + 6), shown, font=f, fill=(255, 255, 255, 140))
    img.save(path)


def new_sheet(grab_dir):
    """Write the guide image + fontsheet.json into a (new) Studio scene folder; return the scene."""
    g = Path(grab_dir)
    (g / "scene_assets").mkdir(parents=True, exist_ok=True)
    cells = layout()
    guides_png(g / "scene_assets" / "font-sheet-guides.png", cells)
    (g / SHEET_FILE).write_text(json.dumps({"width": W, "height": H, "cells": cells}), encoding="utf-8")
    return {"width": W, "height": H, "fps": 30, "auto_length": True, "layers": [{
        "id": "guides", "name": "font sheet guides (leave in place)", "type": "image", "visible": True,
        "src": "scene_assets/font-sheet-guides.png", "w_pct": 100, "anchor": [50, 50], "keys": {}, "rest": {}}]}


def is_sheet(grab_dir):
    return (Path(grab_dir) / SHEET_FILE).exists()


# ------------------------------------------------------------------ strokes -> glyph outlines
def stroke_polygons(scene_data):
    """[(centre (x, y) px, shapely polygon)] for every pen stroke, as the Studio draws it when finished."""
    import scene as sc
    from shapely.geometry import Polygon
    from shapely.validation import make_valid
    Wp, Hp = scene_data["width"], scene_data["height"]
    out = []
    for L in scene_data["layers"]:
        if L.get("type") != "stroke" or not L.get("visible", True) or len(L.get("points") or []) < 2:
            continue
        st = sc.layer_state(L, 1e6)
        f = sc.transform_fn(L, st, Wp, Hp)
        pts = [(*f(p[0], p[1]), p[2] if len(p) > 2 and p[2] is not None else 0.5) for p in L["points"]]
        w = max(1.0, L.get("width_pct", 0.4) / 100 * Wp * st["scale"])
        has_p = any(len(q) > 2 and q[2] is not None and abs(q[2] - 0.5) > 1e-3 for q in L["points"])
        ol = sc.freehand_outline([(x, y, p, None) for x, y, p in pts], w, has_p)
        if ol is None or len(ol) < 3:
            continue
        poly = make_valid(Polygon(ol)).buffer(0)
        if poly.is_empty:
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        out.append((((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), poly))
    return out


def glyph_shapes(scene_data, cells, weight=1.0):
    """label -> shapely geometry in font units (baseline y=0, y up, left edge x=0), thickened by weight."""
    from shapely import affinity
    from shapely.ops import unary_union
    groups = {}
    for (cx, cy), poly in stroke_polygons(scene_data):
        for c in cells:
            x0, y0, x1, y1 = c["box"]
            if x0 <= cx < x1 and y0 <= cy < y1:
                groups.setdefault(c["label"], []).append(poly)
                break
    shapes = {}
    for c in cells:
        polys = groups.get(c["label"])
        if not polys:
            continue
        g = unary_union(polys)
        if weight > 1.0:  # thicker strokes (mouse lines are thin): grow the outline evenly
            g = g.buffer((weight - 1.0) * 6 * c["unit"] * 1.0, join_style=1)  # ~6 font units per step
        u = c["unit"]
        g = affinity.translate(g, -c["box"][0], -c["base"])           # baseline at y=0
        g = affinity.scale(g, 1 / u, -1 / u, origin=(0, 0))           # px -> font units, y up
        g = g.simplify(2.0, preserve_topology=True)
        minx = g.bounds[0]
        shapes[c["label"]] = affinity.translate(g, -minx, 0)
    return shapes


# ------------------------------------------------------------------ the font file
def _contours(geom):
    """TrueType contours: outer rings clockwise, holes counter-clockwise (y up)."""
    from shapely.geometry import MultiPolygon, Polygon
    from shapely.geometry.polygon import orient
    polys = [geom] if isinstance(geom, Polygon) else [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]
    if isinstance(geom, MultiPolygon):
        polys = list(geom.geoms)
    out = []
    for p in polys:
        p = orient(p, sign=-1.0)  # exterior clockwise
        for ring in [p.exterior, *p.interiors]:
            pts = [(round(x), round(y)) for x, y in list(ring.coords)[:-1]]
            dedup = [q for i, q in enumerate(pts) if q != pts[i - 1]]
            if len(dedup) >= 3:
                out.append(dedup)
    return out


def build_font(grab_dir, family, weight=1.0, out_dir=None):
    """Make <family>.ttf from the sheet's strokes. Returns {path, preview, found, missing, variants}."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    g = Path(grab_dir)
    meta = json.loads((g / SHEET_FILE).read_text(encoding="utf-8"))
    scene_data = json.loads((g / "scene.json").read_text(encoding="utf-8"))
    family = re.sub(r"[^A-Za-z0-9 ]+", "", str(family)).strip()[:40] or "My Handwriting"
    shapes = glyph_shapes(scene_data, meta["cells"], weight)
    base = [c for c in charset() if len(c) == 1]
    found = [c for c in base if c in shapes]
    if len(found) < 5:
        raise ValueError(f"Only {len(found)} characters written so far. Write at least a few letters in their boxes.")
    side = 50
    order, cmap, metrics, glyphs = [".notdef", "space"], {32: "space"}, {}, {}
    pen = TTGlyphPen(None)
    for x0, y0, x1, y1 in ((50, 0, 450, 700),):  # .notdef: an empty box
        for c in ([(x0, y0), (x0, y1), (x1, y1), (x1, y0)], [(x0 + 60, y0 + 60), (x1 - 60, y0 + 60), (x1 - 60, y1 - 60), (x0 + 60, y1 - 60)]):
            pen.moveTo(c[0])
            for q in c[1:]:
                pen.lineTo(q)
            pen.closePath()
    glyphs[".notdef"] = pen.glyph()
    metrics[".notdef"] = (500, 50)
    glyphs["space"] = TTGlyphPen(None).glyph()
    xs = [s.bounds[2] for s in shapes.values()]
    metrics["space"] = (int(np.median(xs) * 0.55) + side, 0)
    variants = {}
    for label, geom in shapes.items():
        name = _glyph_name(label)
        pen = TTGlyphPen(None)
        for ring in _contours(geom):
            pen.moveTo(ring[0])
            for q in ring[1:]:
                pen.lineTo(q)
            pen.closePath()
        glyphs[name] = pen.glyph()
        adv = int(math.ceil(geom.bounds[2])) + 2 * side
        metrics[name] = (adv, side)
        if len(label) == 1:
            cmap[ord(label)] = name
        else:  # extra version -> a private-use character VidGrab swaps in
            cp = PUA + VARIANTS.index(label)
            cmap[cp] = name
            variants.setdefault(label[0], []).append(chr(cp))
        order.append(name)
    for name, gl in glyphs.items():
        if name in (".notdef", "space") or not hasattr(gl, "coordinates") or gl.numberOfContours <= 0:
            continue
        gl.coordinates.translate((side, 0))
    fb = FontBuilder(UPM, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: metrics[n] for n in order})
    fb.setupHorizontalHeader(ascent=900, descent=-300)
    fb.setupNameTable({"familyName": family, "styleName": "Regular", "uniqueFontIdentifier": f"VidGrab:{family}",
                       "fullName": family, "psName": re.sub(r"\s+", "", family) + "-Regular", "version": "Version 1.0"})
    fb.setupOS2(sTypoAscender=900, sTypoDescender=-300, sTypoLineGap=100, usWinAscent=1000, usWinDescent=350,
                sxHeight=XH, sCapHeight=CAP, fsType=0)
    fb.setupPost()
    fb.font["head"].fontRevision = 1.0
    out = Path(out_dir or FONT_DIR)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{family}.ttf"
    fb.save(str(path))
    (out / f"{family}.variants.json").write_text(json.dumps(variants, ensure_ascii=False), encoding="utf-8")
    prev = preview(path, out / f"{family}-preview.png", variants)
    return {"path": str(path), "preview": str(prev), "family": family, "found": found,
            "missing": [c for c in base if c not in shapes], "variants": sum(len(v) for v in variants.values())}


def apply_variants(text, variants):
    """Rotate the extra versions in: 1st 'e' plain, 2nd 'e' version 2, 3rd version 3, ... (per caption)."""
    if not variants:
        return text
    seen = {}
    out = []
    for ch in text:
        alts = variants.get(ch)
        if alts:
            k = seen.get(ch, 0)
            seen[ch] = k + 1
            pool = [ch] + list(alts)
            out.append(pool[k % len(pool)])
        else:
            out.append(ch)
    return "".join(out)


def preview(font_path, out_png, variants=None):
    f = ImageFont.truetype(str(font_path), 110)
    lines = ["ABCDEFGHIJKLM", "NOPQRSTUVWXYZ", "abcdefghijklm", "nopqrstuvwxyz", "0123456789 !?&@#",
             apply_variants("see the best teammate ever", variants or {})]
    img = Image.new("RGB", (1900, 160 * len(lines) + 60), (24, 26, 30))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        d.text((50, 40 + i * 160), line, font=f, fill=(255, 255, 255), stroke_width=6, stroke_fill=(20, 20, 20))
    img.save(out_png)
    return Path(out_png)


# ------------------------------------------------------------------ Windows install
def install_font(path, family):
    """Per-user install on Windows (no admin): copy to the user font folder + register it."""
    import shutil
    import sys
    if sys.platform != "win32":
        raise OSError("Installing fonts only works on Windows.")
    import winreg
    dest_dir = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / Path(path).name
    try:  # an older build of this font is loaded by Windows: let go of it so it can be replaced
        import ctypes
        if dest.exists():
            ctypes.windll.gdi32.RemoveFontResourceW(str(dest))
    except Exception:  # noqa: BLE001
        pass
    try:
        shutil.copyfile(path, dest)
    except PermissionError:  # still held by an app: install the new build beside it under a new name
        n = 2
        while (dest_dir / f"{Path(path).stem}-{n}{Path(path).suffix}").exists():
            n += 1
        dest = dest_dir / f"{Path(path).stem}-{n}{Path(path).suffix}"
        shutil.copyfile(path, dest)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Fonts", 0,
                        winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, f"{family} (TrueType)", 0, winreg.REG_SZ, str(dest))
    try:  # tell running apps a font arrived
        import ctypes
        ctypes.windll.gdi32.AddFontResourceW(str(dest))
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0x0002, 1000, None)
    except Exception:  # noqa: BLE001
        pass
    return dest
