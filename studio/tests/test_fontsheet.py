"""Handwriting -> font: sheet layout, strokes into boxes, a valid .ttf, rotating letter versions, the caption look."""
import numpy as np
import json
import math

import pytest
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

import fontsheet as fs


def write_sheet(g, skip=()):
    """Fake handwriting: in each box a stem + a ring (more for capitals), as Studio pen layers (% coordinates)."""
    sc = fs.new_sheet(g)
    cells = json.loads((g / fs.SHEET_FILE).read_text())["cells"]

    def pct(x, y):
        return [x / fs.W * 100, y / fs.H * 100, 0.5, None]
    for c in cells:
        if c["label"] in skip:
            continue
        x0, y0, x1, y1 = c["box"]
        top = c["xh"] if c["label"][0].islower() else c["cap"]
        cx, r = (x0 + x1) / 2, (c["base"] - top) / 2
        sc["layers"].append({"type": "stroke", "id": c["label"] + "s", "anchor": [50, 50], "width_pct": 0.35,
                             "points": [pct(cx - r - 20, top), pct(cx - r - 20, c["base"])]})
        sc["layers"].append({"type": "stroke", "id": c["label"] + "r", "anchor": [50, 50], "width_pct": 0.3,
                             "points": [pct(cx + r * math.cos(a), top + r + r * math.sin(a))
                                        for a in (i / 24 * 2 * math.pi for i in range(25))]})
    (g / "scene.json").write_text(json.dumps(sc))
    return cells


def test_sheet_layout_fits_and_guides_line_up(tmp_path):
    cells = write_sheet(tmp_path)
    assert len(cells) == len(fs.charset()) == 26 * 2 + 10 + len(fs.PUNCT) + len(fs.VARIANTS)
    for c in cells:
        x0, y0, x1, y1 = c["box"]
        assert 0 <= x0 < x1 <= fs.W and 0 <= y0 < y1 <= fs.H
        assert y0 < c["cap"] < c["xh"] < c["base"] < c["desc"] <= y1  # guide order inside every box
    assert Image.open(tmp_path / "scene_assets" / "font-sheet-guides.png").size == (fs.W, fs.H)


def test_build_font_valid_ttf(tmp_path):
    write_sheet(tmp_path, skip=("Q", "%"))
    r = fs.build_font(tmp_path, "Test Hand!", weight=2, out_dir=tmp_path / "out")
    assert r["family"] == "Test Hand" and r["missing"] == ["Q", "%"] and r["variants"] == len(fs.VARIANTS)
    f = TTFont(r["path"])
    cmap = f["cmap"].getBestCmap()
    assert cmap[ord("e")] == "e" and cmap[fs.PUA] == "e.alt1" and ord("Q") not in cmap
    assert f["name"].getDebugName(1) == "Test Hand"
    pil = ImageFont.truetype(r["path"], 100)
    # capitals taller than small letters, both sit on the baseline (bottoms match)
    H_ = pil.getbbox("H")
    x_ = pil.getbbox("x")
    assert H_[3] - H_[1] > (x_[3] - x_[1]) * 1.3 and abs(H_[3] - x_[3]) <= 3
    # it actually draws ink, and thicker weight = more ink
    def ink(path):
        im = Image.new("L", (900, 200))
        ImageDraw.Draw(im).text((10, 10), "Hello 42", font=ImageFont.truetype(path, 120), fill=255)
        return int((np.asarray(im) > 127).sum())
    thin = fs.build_font(tmp_path, "Thin", weight=1, out_dir=tmp_path / "out")
    assert ink(r["path"]) > ink(thin["path"]) * 1.2 > 0


def test_too_little_written(tmp_path):
    fs.new_sheet(tmp_path)
    (tmp_path / "scene.json").write_text(json.dumps({"width": fs.W, "height": fs.H, "layers": []}))
    with pytest.raises(ValueError, match="at least a few"):
        fs.build_font(tmp_path, "Empty", out_dir=tmp_path / "out")


def test_variants_rotate():
    v = {"e": ["", ""], "a": [""]}
    assert fs.apply_variants("see eee aa", v) == "se e a"
    assert fs.apply_variants("hello", {}) == "hello"
