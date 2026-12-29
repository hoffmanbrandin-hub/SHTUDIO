"""Idea scout: what's working on YouTube in a niche right now, from the YouTube Data API (nothing is downloaded).

A scan searches recent videos for your words, then for each video works out:
  - views per day since upload,
  - x normal: views / the median views of that channel's recent uploads (the classic "outlier" score),
  - x subs: views / the channel's subscribers (small channels punching above their weight).
Patterns compare the top outliers with the rest: title words, title shapes, heroes, lengths, upload day + hour.

Quota (free key: 10,000 units a day): a search page costs 100, everything else 1 per 50 videos/channels.
A scan of 3 pages with channel baselines is about 320-420 units."""
import datetime as dt
import json
import os
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://www.googleapis.com/youtube/v3"
SCOUT_DIR = "Scout"
DAILY_QUOTA = 10000
STOP = set("""a an the and or but of to in on at for with from by is are was were be been it its this that these those i
me my we our you your he she they them his her their as so if not no do does did just than then too very can will
what when how why who which all any more most out up down over off into about vs ft feat new video""".split())
FALLBACK_HEROES = """Abrams Bebop Billy Calico Celeste Doorman Drifter Dynamo Graves Grey Talon Haze Holliday Infernus Ivy Kelvin
Lady Geist Lash McGinnis Mina Mirage Mo & Krill Paige Paradox Pocket Rem Seven Shiv Silver Sinclair Victor Vindicta
Viscous Vyper Warden Wraith Yamato""".split()
TWO_WORD = ["Grey Talon", "Lady Geist", "Mo & Krill"]


class ScoutError(ValueError):
    pass


# ---------------------------------------------------------------- the API
class YouTube:
    def __init__(self, key, api=API, ledger=None):
        self.key, self.api, self.ledger = key, api, ledger
        self.used = 0

    def get(self, endpoint, cost=1, **params):
        if not self.key:
            raise ScoutError("Add your free YouTube Data API key first (the YouTube key button, top right).")
        q = urllib.parse.urlencode({**{k: v for k, v in params.items() if v not in (None, "")}, "key": self.key})
        try:
            with urllib.request.urlopen(f"{self.api}/{endpoint}?{q}", timeout=25) as r:  # noqa: S310
                d = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            reason = ""
            try:
                reason = json.loads(exc.read().decode())["error"]["errors"][0]["reason"]
            except (ValueError, KeyError, IndexError, TypeError):
                pass
            if reason in ("quotaExceeded", "dailyLimitExceeded"):
                raise ScoutError("Today's YouTube quota is used up (it resets at midnight Pacific time).") from exc
            if reason in ("keyInvalid", "badRequest") or exc.code in (400, 401, 403):
                raise ScoutError(f"YouTube refused the request ({reason or exc.code}): check the API key (the YouTube key button), "
                                 "and that YouTube Data API v3 is enabled for it.") from exc
            raise ScoutError(f"YouTube said {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ScoutError("Couldn't reach YouTube: check the internet connection.") from exc
        self.used += cost
        if self.ledger:
            self.ledger(cost)
        return d


def pacific(utc):
    """A UTC time as Pacific time. The US summer-time rule is written out, so it works on Windows without tzdata:
    second Sunday of March 2:00 PST (10:00 UTC) to first Sunday of November 2:00 PDT (09:00 UTC)."""
    y = utc.year
    mar1 = dt.datetime(y, 3, 1, tzinfo=dt.timezone.utc)
    start = mar1 + dt.timedelta(days=(6 - mar1.weekday()) % 7 + 7, hours=10)
    nov1 = dt.datetime(y, 11, 1, tzinfo=dt.timezone.utc)
    end = nov1 + dt.timedelta(days=(6 - nov1.weekday()) % 7, hours=9)
    return utc.astimezone(dt.timezone(dt.timedelta(hours=-7 if start <= utc < end else -8)))


def scan_cost(pages, baselines):
    """Most units a scan can use: 100 per search page, ~1 per 50 videos/channels, and with channel normals one per
    channel (up to 50 a page) plus their recent uploads' views."""
    return 100 * pages + 4 + (70 * pages if baselines else 0)


def iso_dur(s):
    """PT1H2M3S -> seconds."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def chunks(seq, n=50):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def scan(yt, query, days=30, pages=3, baselines=True, now=None, on_progress=None):
    """Search -> video details -> channel stats (+ recent uploads for each channel's normal)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    after = (now - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    say = on_progress or (lambda msg: None)
    ids, token, cut = [], None, []
    for p in range(pages):
        say(f"Searching YouTube… page {p + 1} of {pages}")
        try:
            d = yt.get("search", cost=100, part="snippet", q=query, type="video", order="viewCount",
                       publishedAfter=after, maxResults=50, pageToken=token, relevanceLanguage="en")
        except ScoutError as exc:
            if "quota" in str(exc) and ids:
                cut.append("search pages")
                break  # (keep the pages already paid for)
            raise
        ids += [it["id"]["videoId"] for it in d.get("items", []) if it.get("id", {}).get("videoId")]
        token = d.get("nextPageToken")
        if not token:
            break
    ids = list(dict.fromkeys(ids))
    say(f"Reading {len(ids)} videos…")
    videos = []
    for c in chunks(ids):
        d = yt.get("videos", part="snippet,statistics,contentDetails", id=",".join(c))
        for it in d.get("items", []):
            sn, stt = it["snippet"], it.get("statistics", {})
            videos.append({"id": it["id"], "title": sn.get("title", ""), "channel": sn.get("channelTitle", ""),
                           "channel_id": sn.get("channelId", ""), "published": sn.get("publishedAt", ""),
                           "thumb": (sn.get("thumbnails", {}).get("medium") or sn.get("thumbnails", {}).get("default") or {}).get("url", ""),
                           "views": int(stt.get("viewCount", 0)), "likes": int(stt.get("likeCount", 0) or 0),
                           "comments": int(stt.get("commentCount", 0) or 0),
                           "secs": iso_dur(it.get("contentDetails", {}).get("duration"))})
    chans = {}
    cids = list(dict.fromkeys(v["channel_id"] for v in videos if v["channel_id"]))
    say(f"Reading {len(cids)} channels…")
    for c in chunks(cids):
        d = yt.get("channels", part="statistics,contentDetails", id=",".join(c))
        for it in d.get("items", []):
            s = it.get("statistics", {})
            chans[it["id"]] = {"subs": None if s.get("hiddenSubscriberCount") else int(s.get("subscriberCount", 0)),
                               "videos": int(s.get("videoCount", 0)), "total_views": int(s.get("viewCount", 0)),
                               "uploads": it.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")}
    if baselines:
        recent = {}
        for i, (cid, ch) in enumerate(chans.items()):
            if i % 10 == 0:
                say(f"Each channel's normal… {i} of {len(chans)}")
            if not ch["uploads"]:
                continue
            try:
                d = yt.get("playlistItems", part="contentDetails", playlistId=ch["uploads"], maxResults=20)
            except ScoutError as exc:
                if "quota" in str(exc):
                    cut.append("channel normals")
                    break  # (out of quota: the rest use the channel's lifetime average; the scan is still saved)
                continue  # (a channel can hide its uploads list)
            recent[cid] = [it["contentDetails"]["videoId"] for it in d.get("items", [])]
        views = {}
        allv = [v for vs in recent.values() for v in vs]
        for c in chunks(list(dict.fromkeys(allv))):
            try:
                d = yt.get("videos", part="statistics", id=",".join(c))
            except ScoutError as exc:
                if "quota" not in str(exc):
                    raise
                cut.append("channel normals")
                break
            views.update({it["id"]: int(it.get("statistics", {}).get("viewCount", 0)) for it in d.get("items", [])})
        for cid, vs in recent.items():
            got = [views[v] for v in vs if v in views]
            if len(got) >= 3:
                chans[cid]["normal"] = statistics.median(got)
    for v in videos:
        ch = chans.get(v["channel_id"], {})
        v["subs"] = ch.get("subs")
        normal = ch.get("normal") or (ch["total_views"] / ch["videos"] if ch.get("videos") else None)
        v["normal"] = round(normal) if normal else None
        v["normal_est"] = not ch.get("normal")  # True: from the channel's lifetime average (no recent uploads)
        age = max((now - parse_time(v["published"])).total_seconds() / 86400, 0.25)
        v["age_days"] = round(age, 2)
        v["per_day"] = round(v["views"] / age)
        v["x_normal"] = round(v["views"] / normal, 2) if normal else None
        v["x_subs"] = round(v["views"] / v["subs"], 2) if v["subs"] else None
    return {"query": query, "days": days, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "videos": videos,
            "units": yt.used, "channels": len(chans), "cut": sorted(set(cut))}


def parse_time(s):
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


# ---------------------------------------------------------------- patterns
def words(title):
    t = re.sub(r"[^\w\s']", " ", title.lower())
    return [w.strip("'") for w in t.split() if len(w.strip("'")) > 1 and w.strip("'") not in STOP]


def shapes(title):
    """Title features worth comparing."""
    caps = [w for w in re.findall(r"[A-Za-z]{3,}", title) if w.isupper()]
    return {
        "has a number": bool(re.search(r"\d", title)),
        "asks a question (?)": "?" in title,
        "ALL-CAPS word": bool(caps),
        "mostly CAPS": len(caps) >= 3,
        "exclamation (!)": "!" in title,
        "ellipsis (...)": "..." in title or "…" in title,
        "emoji": bool(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", title)),
        "I / my (first person)": bool(re.search(r"\b(i|i'm|my|me)\b", title.lower())),
        "short (≤ 40 chars)": len(title) <= 40,
        "long (> 70 chars)": len(title) > 70,
        "brackets ( ) [ ]": bool(re.search(r"[()\[\]]", title)),
        "\"but\" / \"vs\"": bool(re.search(r"\b(but|vs\.?)\b", title.lower())),
    }


def heroes_in(title, heroes):
    out = []
    low = title.lower()
    for h in heroes:
        if re.search(r"(?<![a-z])" + re.escape(h.lower()) + r"(?![a-z])", low):
            out.append(h)
    return out


LEN_BUCKETS = [(0, 60, "under 1 min"), (60, 240, "1-4 min"), (240, 480, "4-8 min"), (480, 720, "8-12 min"),
               (720, 1200, "12-20 min"), (1200, 10 ** 9, "20 min +")]


def patterns(videos, heroes=(), tz_minutes=0, score="x_normal", top_share=0.25):
    """What the top quarter (by `score`) has more of than the rest. Lift 2.0 = twice as common among the winners."""
    vs = [v for v in videos if v.get(score) is not None]
    if len(vs) < 8:
        return {"note": "Not enough videos to compare (scan more pages or a longer window).", "n": len(vs)}
    vs.sort(key=lambda v: -v[score])
    k = max(3, int(len(vs) * top_share))
    top, rest = vs[:k], vs[k:]
    in_top = {id(v) for v in top}  # ("v in top" compared whole dicts, one by one)

    def lift(pred, min_n=3):
        a = sum(1 for v in top if pred(v))
        b = sum(1 for v in rest if pred(v))
        if a + b < min_n:
            return None
        pa, pb = a / len(top), (b + 0.5) / (len(rest) + 1)
        return {"top": a, "rest": b, "top_pct": round(100 * pa), "rest_pct": round(100 * b / max(1, len(rest))), "lift": round(pa / pb, 2)}

    # each title's words, shapes and heroes worked out once (they were worked out again for every word and hero)
    t_words = {id(v): set(words(v["title"])) for v in vs}
    t_shapes = {id(v): shapes(v["title"]) for v in vs}
    t_heroes = {id(v): set(heroes_in(v["title"], heroes)) for v in vs}
    wset = {}
    for v in vs:
        for w in t_words[id(v)]:
            wset.setdefault(w, 0)
            wset[w] += 1
    wl = []
    for w, n in wset.items():
        if n >= 3:
            r = lift(lambda v, w=w: w in t_words[id(v)])
            if r:
                wl.append(dict(r, word=w))
    wl.sort(key=lambda r: (-r["lift"], -r["top"]))
    sh = []
    for name in shapes(""):
        r = lift(lambda v, name=name: t_shapes[id(v)][name])
        if r:
            sh.append(dict(r, shape=name))
    sh.sort(key=lambda r: -r["lift"])
    hs = []
    for h in heroes:
        n = [v for v in vs if h in t_heroes[id(v)]]
        if len(n) >= 2:
            hs.append({"hero": h, "videos": len(n), "median_x": round(statistics.median(v[score] for v in n), 2),
                       "median_per_day": round(statistics.median(v["per_day"] for v in n)), **(lift(lambda v, h=h: h in t_heroes[id(v)], 2) or {})})
    hs.sort(key=lambda r: -r["median_x"])
    lens = []
    for lo, hi, name in LEN_BUCKETS:
        n = [v for v in vs if lo <= v["secs"] < hi]
        if n:
            lens.append({"length": name, "videos": len(n), "in_top": sum(1 for v in n if id(v) in in_top),
                         "median_x": round(statistics.median(v[score] for v in n), 2),
                         "median_per_day": round(statistics.median(v["per_day"] for v in n))})
    tz = dt.timezone(dt.timedelta(minutes=tz_minutes))
    days = {d: [] for d in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]}
    hours = {}
    for v in vs:
        t = parse_time(v["published"]).astimezone(tz)
        days[t.strftime("%a")].append(v)
        hours.setdefault(t.hour // 3 * 3, []).append(v)
    day_rows = [{"day": d, "videos": len(n), "median_x": round(statistics.median(v[score] for v in n), 2) if n else None,
                 "in_top": sum(1 for v in n if id(v) in in_top)} for d, n in days.items()]
    hour_rows = [{"hours": f"{h:02d}:00-{h + 3:02d}:00", "videos": len(n), "median_x": round(statistics.median(v[score] for v in n), 2),
                  "in_top": sum(1 for v in n if id(v) in in_top)} for h, n in sorted(hours.items())]
    return {"n": len(vs), "top_n": k, "score": score, "words": wl[:25], "shapes": sh, "heroes": hs, "lengths": lens,
            "days": day_rows, "hours": hour_rows,
            "top_titles": [{"title": v["title"], "x": v[score], "id": v["id"]} for v in top[:12]]}


# ---------------------------------------------------------------- storage
def _swap_in(f, text):
    """Write a file whole: a temp file first, then swapped in (retried briefly: on Windows antivirus or a backup
    tool can hold the file for a moment)."""
    tmp = f.with_name(f"{f.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(text, "utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, f)
            return
        except PermissionError:
            if attempt == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


class Store:
    """<library>/Scout: settings, today's quota use, saved scans, and your idea list."""

    def __init__(self, library):
        self.dir = Path(library) / SCOUT_DIR
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / "scout.json"
        try:
            self.d = json.loads(self.file.read_text("utf-8"))
        except (OSError, ValueError):
            self.d = {}
        if not isinstance(self.d, dict):  # (a damaged file that still reads as JSON)
            self.d = {}
        for k, kind in (("settings", dict), ("quota", dict), ("ideas", list)):
            if not isinstance(self.d.get(k, kind()), kind):
                self.d.pop(k)
        self.d.setdefault("settings", {"query": "deadlock", "days": 30, "pages": 3, "baselines": True})
        self.d.setdefault("quota", {"day": "", "used": 0})
        self.d.setdefault("ideas", [])
        self.library = Path(library)
        self._summaries = {}  # scan file -> ((mtime, size), its line in the list)
        self.lock = threading.RLock()  # the scan thread spends quota while the page changes settings and ideas

    def save(self):
        with self.lock:
            _swap_in(self.file, json.dumps(self.d, indent=1))

    def quota_day(self, now=None):
        """YouTube's quota resets at midnight Pacific time (summer time included)."""
        return pacific(now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d")

    def spend(self, units):
        with self.lock:
            q = self.d["quota"]
            if q["day"] != self.quota_day():
                q.update(day=self.quota_day(), used=0)
            q["used"] += units

    def quota(self):
        q = self.d["quota"]
        return q["used"] if q["day"] == self.quota_day() else 0

    def save_scan(self, result):
        name = f"scan-{time.strftime('%Y%m%d-%H%M%S')}-{re.sub(r'[^a-z0-9]+', '-', result['query'].lower()).strip('-')[:30]}.json"
        _swap_in(self.dir / name, json.dumps(result))  # (whole: the page lists the scans every second meanwhile)
        scans = sorted(self.dir.glob("scan-*.json"))
        for old in scans[:-30]:  # keep the newest 30
            old.unlink(missing_ok=True)
        return name

    def scans(self):
        """The saved scans, newest first. Each file is read once (the page asks for this list every second while a
        scan runs): after that only when it changes."""
        out, keep = [], {}
        for f in sorted(self.dir.glob("scan-*.json"), reverse=True):
            try:
                stt = f.stat()
                sig = (stt.st_mtime_ns, stt.st_size)
                got = self._summaries.get(f.name)
                if not got or got[0] != sig:
                    d = json.loads(f.read_text("utf-8"))
                    if not isinstance(d, dict) or not isinstance(d.get("videos", []), list):
                        raise ValueError("not a scan")
                    got = (sig, {"file": f.name, "query": d.get("query"), "at": d.get("at"), "videos": len(d.get("videos", []))})
            except (OSError, ValueError):
                continue
            keep[f.name] = got
            out.append(got[1])
        self._summaries = keep  # (only the scans still there)
        return out

    def load_scan(self, name):
        f = (self.dir / Path(name).name)
        if not re.fullmatch(r"scan-[\w-]+\.json", f.name) or not f.is_file():
            raise ScoutError("No such scan.")
        return json.loads(f.read_text("utf-8"))

    def heroes(self):
        """Hero names: from the Studio's downloaded Deadlock kit if it's there (always current), else a built-in list."""
        kit = self.library / ".vidgrab-kit" / "heroes"
        names = []
        if kit.is_dir():
            for f in kit.iterdir():
                n = re.sub(r"\s*(minimap|icon|mm)\s*$", "", f.stem, flags=re.I).strip()
                if n and not n.lower().startswith("map") and len(n) < 20:
                    names.append(n)
        return sorted(set(names)) or FALLBACK_HEROES_FULL

    def set_idea(self, video, on, note=None):
        with self.lock:  # (two windows starring at the same moment: both kept)
            ideas = [i for i in self.d["ideas"] if i["id"] != video["id"]]
            if on:
                old = next((i for i in self.d["ideas"] if i["id"] == video["id"]), {})
                keep = {k: video.get(k) for k in ("id", "title", "channel", "views", "x_normal", "x_subs", "per_day", "secs", "thumb", "published")}
                ideas.insert(0, dict(keep, note=note if note is not None else old.get("note", ""), added=old.get("added") or time.strftime("%Y-%m-%d")))
            self.d["ideas"] = ideas
            self.save()
        return ideas


def _hero_list():
    out, rest = list(TWO_WORD), " ".join(FALLBACK_HEROES)
    for t in TWO_WORD:
        rest = rest.replace(t, " ")
    return sorted(out + [w for w in rest.split() if w not in ("&",)])


FALLBACK_HEROES_FULL = _hero_list()


def fmt_secs(s):
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def csv_text(videos):
    import csv
    import io
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(["title", "channel", "subs", "views", "views/day", "x normal", "x subs", "length", "published", "url"])
    def cell(s):  # (Excel runs cells starting with = + - @ as formulas)
        return "'" + s if isinstance(s, str) and s[:1] in ("=", "+", "-", "@") else s
    for v in videos:
        w.writerow([cell(v["title"]), cell(v["channel"]), v.get("subs") or "", v["views"], v["per_day"], v.get("x_normal") or "",
                    v.get("x_subs") or "", fmt_secs(v["secs"]), v["published"], f"https://youtu.be/{v['id']}"])
    return b.getvalue()
