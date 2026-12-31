"""Turning frames into files. The Studio page draws every frame itself (the same drawing code as the preview,
so a render looks exactly like what you saw) and sends the raw pixels here; this pipes them into ffmpeg.

A render is a session: begin() works out the files and the frame range, write() takes frames as they come
(raw RGBA, straight alpha, any number of whole frames per call), end() closes the files.
"""
import queue
import subprocess
import threading
import time
import uuid
from pathlib import Path

import cv2
import numpy as np

import scene as scene_mod
from common import imread

SUFFIX = {"mov": ".mov", "green": " (green).mp4", "webm": ".webm", "png": " (frames)", "final": " (final).mp4"}

QUEUE_BYTES = 2 ** 27  # frames waiting for one encoder: 16 at 1080p, 4 at 4K (16 there was over 500 MB for each file)


class _Sink:
    """One ffmpeg process turning the raw frames we pipe in into a file. Each has its own feeding thread,
    so all the files encode at the same time (and while the page draws the next frames)."""

    def __init__(self, path, args, inp):
        self.path = path
        self.proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *inp, *args, str(path)],
                                     stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.q = queue.Queue(maxsize=16)
        self.failed = False
        self.dead = False  # killed: frames still arriving are dropped (nothing would take them off the queue)
        self.thread = threading.Thread(target=self._feed, daemon=True)
        self.thread.start()

    def _feed(self):
        while (data := self.q.get()) is not None:
            if not self.failed:
                try:
                    self.proc.stdin.write(data)
                except (BrokenPipeError, OSError):
                    self.failed = True  # close() reports ffmpeg's own error

    def write(self, data):
        self.q.maxsize = max(2, min(16, QUEUE_BYTES // max(1, len(data))))
        while not self.dead:  # (a full queue waits for ffmpeg, but never on one that was killed meanwhile)
            try:
                return self.q.put(data, timeout=0.5)
            except queue.Full:
                pass

    def _release(self):
        """Close our ends of ffmpeg's pipes now (not whenever Python gets round to it: a long session of
        renders ran out of file handles on Windows)."""
        for f in (self.proc.stdin, self.proc.stderr):
            try:
                f.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def close(self):
        self.q.put(None)
        self.thread.join()
        try:
            self.proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        err = self.proc.stderr.read().decode(errors="ignore").strip()
        self._release()
        if self.proc.wait() != 0:
            raise RuntimeError(f"couldn't write {Path(self.path).name}: {err[-300:] or 'ffmpeg failed'}")

    def kill(self):
        self.failed = self.dead = True
        self.proc.kill()
        try:  # the feeder drops what's queued (writes fail now) and stops at this
            self.q.put(None, timeout=2)
        except queue.Full:
            pass
        self.thread.join(timeout=2)
        self.proc.wait()
        self._release()


class Session:
    def __init__(self, grab_dir, sc, outputs, t0, layer_ids, after=None):
        self.grab_dir = Path(grab_dir)
        self.W, self.H, self.fps = sc["width"], sc["height"], sc["fps"]
        self.outputs, self.t0, self.layer_ids, self.after = outputs, t0, layer_ids, after
        self.freezes = {"freezes": sc.get("freezes") or [], "retime": sc.get("retime")}  # (and the Speed remap)
        self.composite = self.footage = None
        self.sinks = {}
        self.i0 = int(round(t0 * self.fps))
        self.n = max(1, int(round(sc["duration"] * self.fps)) - self.i0)
        self.done = 0
        self.seen = time.time()  # last frames from the page (abandoned sessions are cleaned up)
        self.lock = threading.Lock()
        self.closed = False  # ended or cancelled: frames still arriving are ignored
        W, H, fps = self.W, self.H, self.fps
        inp = ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
        try:  # (anything failing here cancels: the export's files, made empty by export_outputs, go again)
            self.composite = final_composite(grab_dir, sc) if "final" in outputs else None
            if "mov" in outputs:
                self.sinks["mov"] = _Sink(outputs["mov"], ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-qscale:v", "4"], inp)
            if "green" in outputs:
                self.sinks["green"] = _Sink(outputs["green"], [
                    "-filter_complex", f"color=c=0x00FF00:s={W}x{H}:r={fps}[g];[g][0:v]overlay=shortest=1,format=yuv420p",
                    "-c:v", "libx264", "-crf", "16", "-preset", "veryfast"], inp)
            if "webm" in outputs:
                self.sinks["webm"] = _Sink(outputs["webm"], [
                    "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "30", "-deadline", "realtime",
                    "-cpu-used", "8", "-row-mt", "1", "-auto-alt-ref", "0"], inp)
            if "final" in outputs and self.composite:  # the page sends the drawings; they're laid on the footage here
                c = self.composite
                self.footage = _Footage(c["src"], c["start"], c["vfps"], W, H)
                self.sinks["final"] = _Sink(outputs["final"], ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p"],
                                            ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"])
            elif "final" in outputs:  # footage + drawings, composited by the page (opaque frames)
                self.sinks["final"] = _Sink(outputs["final"], ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p"], inp)
            if "png" in outputs:
                Path(outputs["png"]).mkdir(parents=True, exist_ok=True)
                self.sinks["png"] = _Sink(Path(outputs["png"]) / "frame_%05d.png",
                                          ["-start_number", "0", "-f", "image2", "-pix_fmt", "rgba"], inp)
            self.frames = sorted(self.grab_dir.glob("f_*.png")) if "compare" in outputs else []
            self.cw = 960
            self.ch = int(round(H * self.cw / W / 2) * 2)
            if self.frames:
                self.sinks["compare"] = _Sink(outputs["compare"], ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p"],
                                              ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{self.cw * 2}x{self.ch}", "-r", str(fps), "-i", "-"])
        except Exception:
            self.cancel()
            raise

    def broken(self):
        """An encoder that stopped part-way (a full drive, a folder you can't write to, a codec error): its message,
        or None. Checked as frames arrive, so the page stops at once rather than drawing every frame for nothing."""
        for s in self.sinks.values():
            if s.failed or s.proc.poll() is not None:
                err = ""
                if s.proc.poll() is not None:  # (it has exited: reading what it said can't hang)
                    try:
                        err = s.proc.stderr.read().decode(errors="ignore").strip()
                    except (OSError, ValueError):
                        pass
                return f"couldn't write {Path(s.path).name}: {err[-300:] or 'ffmpeg stopped'} (is the drive full, or the folder read-only?)"
        return None

    def write(self, data):
        size = self.W * self.H * 4
        if len(data) % size:
            raise ValueError("Frames arrived cut off.")
        bad = self.broken()
        if bad:
            raise EncoderError(bad)
        self.seen = time.time()
        mv = memoryview(data)  # (frames are handed on as views of the request: no copy of each one)
        with self.lock:
            for k in range(len(data) // size):
                if self.done >= self.n or self.closed:
                    break
                frame = mv[k * size:(k + 1) * size]
                for key in ("mov", "green", "webm", "png", "final"):
                    if key in self.sinks:
                        self.sinks[key].write(self._on_footage(frame) if key == "final" and self.footage else frame)
                if "compare" in self.sinks:
                    img = np.frombuffer(frame, np.uint8).reshape(self.H, self.W, 4)
                    fi = int(round(scene_mod.foot_t(self.freezes, (self.i0 + self.done) / self.fps) * self.fps))  # (held in freezes)
                    src = cv2.resize(imread(str(self.frames[min(fi, len(self.frames) - 1)])), (self.cw, self.ch))
                    ov = cv2.resize(img, (self.cw, self.ch))
                    a = ov[..., 3:4].astype(np.float32) / 255
                    mix = src * 0.35 * (1 - a) + ov[..., 2::-1] * a  # RGBA -> BGR
                    self.sinks["compare"].write(np.hstack([src, mix.astype(np.uint8)]).tobytes())
                self.done += 1
        return self.done

    def _on_footage(self, frame):
        """The drawings (RGBA) over the footage frame shown at this moment -> RGB."""
        c = self.composite
        t = (self.i0 + self.done) / self.fps
        foot = self.footage.get(scene_mod.shown_frame((c["start"] + scene_mod.foot_t(self.freezes, t)) * c["vfps"]))
        ov = np.frombuffer(frame, np.uint8).reshape(self.H, self.W, 4)
        # only the box around the drawings is mixed (they usually cover a small part: 4x quicker at 1080p);
        # outside it the footage is used as it is
        al = np.ascontiguousarray(ov[..., 3])
        x, y, w, h = cv2.boundingRect(al)
        if not w:
            return foot.tobytes()
        out = foot.copy()
        idx = np.flatnonzero(al)
        if idx.size * 4 < w * h:
            # thin drawings spread over the frame (lines, arrows): their box is most of the frame, but few pixels are
            # drawn, so only those are mixed (the very same sums; 4x quicker at 1080p)
            o, of = ov.reshape(-1, 4)[idx], out.reshape(-1, 3)
            a = o[:, 3:4].astype(np.uint16)
            mix = o[:, :3] * a
            mix += of[idx] * (255 - a)
            mix += 127
            mix //= 255
            of[idx] = mix
            return out.tobytes()
        o, f = ov[y:y + h, x:x + w], foot[y:y + h, x:x + w]
        a = o[..., 3:4].astype(np.uint16)
        mix = o[..., :3] * a
        mix += f * (255 - a)
        mix += 127
        mix //= 255
        out[y:y + h, x:x + w] = mix
        return out.tobytes()

    def end(self):
        with self.lock:  # (frames still being handed on finish first)
            self.closed = True
        if self.footage:
            self.footage.close()
        errors = []
        for s in self.sinks.values():
            try:
                s.close()
            except RuntimeError as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError("; ".join(errors))
        if self.done < self.n:
            raise RuntimeError(f"Only {self.done} of {self.n} frames arrived.")
        if not self.after:
            return None
        try:
            return self.after()
        except Exception as exc:  # noqa: BLE001 - the files are made: keep them, say what the last step couldn't do
            raise AfterStepError(f"The export was made, but its last step failed ({exc}). The files are in place.") from exc

    def cancel(self):
        """Stop the encoders and delete the half-written files (a cancelled or abandoned export leaves nothing)."""
        self.closed = True  # (a frames request still running stops at its next frame...)
        for s in self.sinks.values():  # (...and stops waiting on a full queue once its encoder is killed)
            s.kill()
        with self.lock:  # (it's out of write() now: nothing more goes to the files being deleted)
            pass
        if self.footage:
            self.footage.close()
        for out in self.outputs.values():
            p = Path(out)
            try:
                if p.is_file():
                    p.unlink()
                elif p.is_dir() and p.name.endswith("(frames)"):
                    for f in p.glob("*.png"):
                        f.unlink()
                    p.rmdir()
            except OSError:
                pass


class EncoderError(RuntimeError):
    """An encoder stopped while frames were still coming (the export can't finish)."""


class AfterStepError(RuntimeError):
    """The frames were encoded fine; only the step after (adding sound, building the CapCut project) failed."""


class _Footage:
    """The shot's video decoded once, in order (no seeking), handing out the frame shown at each moment."""

    def __init__(self, src, start, vfps, W, H):
        self.size, self.shape = W * H * 3, (H, W, 3)
        # the first frame wanted is the one the page shows at the shot's In: shown_frame(start * vfps). ffmpeg's -ss hands
        # out frames from the first one at or after the seek time, so seek a quarter frame before it
        self.next = scene_mod.shown_frame(start * vfps)  # the index of the next frame read
        seek = max(0.0, (self.next - 0.25) / vfps)
        self.cur, self.idx = None, -1
        self.proc = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{seek:.5f}", "-i", str(src),
                                      "-vf", f"scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def get(self, idx):
        while self.idx < idx:
            buf = self.proc.stdout.read(self.size)
            if len(buf) < self.size:
                break  # past the end of the file: keep the last frame
            self.cur, self.idx = np.frombuffer(buf, np.uint8).reshape(self.shape), self.next
            self.next += 1
        return self.cur if self.cur is not None else np.zeros(self.shape, np.uint8)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()


def final_composite(grab_dir, sc):
    """The finished video, quickly: rather than the page seeking the footage for every frame (slow), it sends only
    the drawings and the footage is read straight from the file, each moment using the exact frame the page would
    show (shot In, freeze frames: scene.foot_t). -> {"src", "start", "vfps"}, or None when the page has to draw the
    footage itself (image-frame footage, or camera moves, which the page applies to the footage)."""
    v = scene_mod.video_footage(grab_dir)
    if not v or sc.get("cam_fx"):
        return None
    src = Path(grab_dir).parent.parent / v["file"]
    if not src.is_file():
        return None
    vfps = float((scene_mod._read(Path(grab_dir) / "grab.json") or {}).get("fps") or sc["fps"])
    return {"src": src, "start": float(v["start"]), "vfps": vfps}


SESSIONS = {}
SESSIONS_LOCK = threading.Lock()  # (requests from several windows, and the cleaner, change SESSIONS at once)


def take(sid):
    """Remove a session from the running ones and hand it over (None if it's gone)."""
    with SESSIONS_LOCK:
        return SESSIONS.pop(str(sid), None)


def session_for(grab_dir):
    """The render running on this scene, or None."""
    g = Path(grab_dir)
    with SESSIONS_LOCK:
        return next((v for v in SESSIONS.values() if Path(v.grab_dir) == g), None)


def begin(grab_dir, sc, outputs, layer_ids=None, after=None):
    """Start a session. Only layers in layer_ids are drawn (None: all); frames start at their first drawing."""
    part = dict(sc, layers=[L for L in sc["layers"] if layer_ids is None or L.get("id") in layer_ids])
    t0 = 0.0 if "final" in outputs else scene_mod.content_start(part)  # a finished video runs the whole shot
    reap()
    with SESSIONS_LOCK:  # one at a time per scene: an older one (another window, a reload) is stopped
        old = [SESSIONS.pop(k) for k, v in list(SESSIONS.items()) if Path(v.grab_dir) == Path(grab_dir)]
    for o in old:
        o.cancel()
    s = Session(grab_dir, sc, outputs, t0, None if layer_ids is None else list(layer_ids), after)
    sid = uuid.uuid4().hex
    with SESSIONS_LOCK:
        SESSIONS[sid] = s
    return sid, s


SESSION_IDLE = 120  # s without frames: the page was closed or reloaded mid-render


def reap(now=None):
    """Cancel sessions the page stopped feeding (their ffmpeg processes and half-written files go too)."""
    now = now or time.time()
    with SESSIONS_LOCK:
        idle = [SESSIONS.pop(k) for k, v in list(SESSIONS.items()) if now - v.seen > SESSION_IDLE]
    for s in idle:
        s.cancel()


def _reaper():
    while True:
        time.sleep(30)
        try:
            reap()
        except Exception:  # noqa: BLE001 (never let the cleaner die)
            pass


threading.Thread(target=_reaper, daemon=True, name="render-reaper").start()


def render_outputs(grab_dir):
    out = Path(grab_dir) / "scene"
    out.mkdir(parents=True, exist_ok=True)
    # the green-screen version is in Export (it's a whole extra encode nobody needs on every check)
    return {"mov": out / "overlay-alpha.mov", "compare": out / "compare.mp4"}


def export_outputs(dest, name, formats, t0):
    """dest/name.mov, dest/name.webm, … all sharing one number if the name is taken; the name says where it starts."""
    formats = [f for f in scene_mod.EXPORT_FORMATS if f in formats]
    if not formats:
        raise ValueError("Pick at least one format.")
    dest = Path(dest)
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"Can't make the export folder {dest} ({exc.strerror or exc}). Pick another folder.") from exc
    if t0 > 0:
        name = f"{name} @{t0:.2f}s"
    base, n = name, 2
    while True:  # each file is made empty right away, so two exports at the same moment can't pick the same name
        outs = {f: dest / f"{base}{SUFFIX[f]}" for f in formats}
        made = []
        try:
            for f, p in outs.items():
                if f == "png":
                    p.mkdir()
                else:
                    p.open("xb").close()
                made.append(p)
            return outs
        except FileExistsError:
            pass
        except OSError as exc:  # (read-only folder, full drive: say so now, not after drawing every frame)
            raise ValueError(f"Can't save into {dest} ({exc.strerror or exc}). Pick another folder.") from exc
        finally:
            if len(made) < len(outs):
                for p in made:
                    try:
                        p.rmdir() if p.is_dir() else p.unlink()
                    except OSError:
                        pass
        base, n = f"{name} {n}", n + 1
