"""The built-in callout pack: ready-made animated callouts in the Assets panel (original shapes, no game art).
Drop one at the playhead, then move / recolour it like any layer. Built in code, so nothing to install."""
import math

YELLOW, RED, WHITE, GREEN = "#ffd400", "#ff3b30", "#ffffff", "#34c759"
AR = 16 / 9  # drawn for 16:9: x is % of the width, y % of the height, so circles stay round


def _ellipse(cx, cy, r, turns=1.08, wobble=0.0, n=72, start=-100):
    """A hand-drawn-ish loop: a bit more than one turn (the ends overlap), with an optional wobble."""
    pts = []
    for i in range(n + 1):
        a = math.radians(start) + turns * 2 * math.pi * i / n
        rr = r * (1 + wobble * math.sin(a * 3 + 0.7))
        pts.append([round(cx + rr * math.cos(a) / AR, 3), round(cy + rr * math.sin(a), 3), None, None])
    return pts


def _line(points):
    return [[round(x, 3), round(y, 3), None, None] for x, y in points]


def _curve(p0, p1, p2, n=30):
    """A quadratic curve p0 -> p2 bending towards p1."""
    out = []
    for i in range(n + 1):
        t = i / n
        out.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                    (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
    return _line(out)


def _stroke(name, pts, color, width=0.6, start=0.0, end=0.4, ease="out", mode="draw", **kw):
    L = {"type": "stroke", "name": name, "points": pts, "color": color, "width_pct": width,
         "draw": {"start": start, "end": end, "ease": ease, "mode": mode}, "keys": {}, "rest": {}}
    L.update(kw)
    return L


def _ring(i, start):
    """A map-ping ring: grows and fades."""
    return _stroke(f"ring {i + 1}", _ellipse(50, 50, 6, turns=1.0, n=60), YELLOW, 0.45, start, start + 0.01, "linear",
                   anchor=[50, 50], keys={"scale": [[start, 0.2, "out"], [start + 0.9, 2.2, "linear"]],
                                          "opacity": [[start, 1, "linear"], [start + 0.9, 0, "linear"]]})


def kit():
    """name -> layers (times from 0; they're moved to the playhead when added)."""
    return {
        "Circle it": [_stroke("circle", _ellipse(50, 50, 14, wobble=0.04), YELLOW, 0.7, 0, 0.45, anchor=[50, 50])],
        "Arrow": [_stroke("arrow", _curve((36, 66), (40, 44), (56, 42)), YELLOW, 0.7, 0, 0.35, arrow="end", anchor=[46, 54])],
        "Underline": [_stroke("underline", _curve((38, 58), (50, 61), (63, 56.5)), YELLOW, 0.8, 0, 0.3, anchor=[50, 58])],
        "X mark": [_stroke("x 1", _line([(45, 40), (55, 60)]), RED, 0.9, 0, 0.18, anchor=[50, 50]),
                   _stroke("x 2", _line([(55, 40), (45, 60)]), RED, 0.9, 0.18, 0.36, anchor=[50, 50])],
        "Check mark": [_stroke("check", _line([(44, 51), (48.5, 58), (57, 41)]), GREEN, 0.9, 0, 0.3, anchor=[50, 50])],
        "Map ping": [_stroke("dot", _ellipse(50, 50, 1.2, turns=1.0, n=24), YELLOW, 0.2, 0, 0.15, "back", "pop",
                             closed=True, fill=YELLOW, anchor=[50, 50])] + [_ring(i, 0.1 + i * 0.3) for i in range(3)],
        "Damage number": [{"type": "text", "name": "damage", "text": "-{n}", "font": "Bangers-400.ttf", "color": RED,
                           "box_pct": [42, 44, 58, 56], "anchor": [50, 50], "count": {"from": 0, "to": 1250, "decimals": 0},
                           "draw": {"start": 0, "end": 0.6, "ease": "out", "mode": "fade"}, "rest": {},
                           "keys": {"scale": [[0, 0.6, "back"], [0.25, 1.0, "linear"]],
                                    "opacity": [[0.9, 1, "linear"], [1.2, 0, "linear"]]}}],
        "Label": [_stroke("box", _line([(40, 44), (60, 44), (60, 56), (40, 56)]), WHITE, 0.35, 0, 0.25, "back", "pop",
                          closed=True, crisp=True, fill="#111111", anchor=[50, 50]),
                  {"type": "text", "name": "label", "text": "LABEL", "font": "Montserrat-ExtraBold.ttf", "color": WHITE,
                   "box_pct": [41.5, 45.5, 58.5, 54.5], "anchor": [50, 50],
                   "draw": {"start": 0.12, "end": 0.4, "ease": "out", "mode": "wipe"}, "keys": {}, "rest": {}}],
    }
