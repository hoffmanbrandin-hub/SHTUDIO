"""Mark the top bar once, so Shtudio Sort knows where the hero portraits are (and what "highlighted" looks like).

    python calibrate.py              pick one of your clips
    python calibrate.py <clip>

1. Drag the slider to a moment in a match (top bar showing).
2. Drag a box around your team's row of portraits (first portrait's left edge to the last one's right edge).
3. Drag a box around the other team's row.
4. Click your own (highlighted) portrait.
5. Save. Redo it only if you change resolution or HUD scale."""
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import cv2
import numpy as np
from PIL import Image, ImageTk

import clipsort

TOP = 0.22  # the top 22 % of the frame is shown, enlarged


class Calibrate:
    def __init__(self, root, clip):
        self.root, self.clip = root, clip
        self.cap = cv2.VideoCapture(str(clip))
        self.n = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
        self.rows, self.mine, self.drag = [], None, None
        root.title("Shtudio Sort: mark the top bar")
        root.configure(bg="#0a0b0a")
        self.msg = tk.Label(root, fg="#e6e6e6", bg="#0a0b0a", font=("Segoe UI", 11), anchor="w")
        self.msg.pack(fill="x", padx=10, pady=6)
        self.cv = tk.Canvas(root, bg="#121312", highlightthickness=0, cursor="crosshair")
        self.cv.pack(padx=10)
        bar = tk.Frame(root, bg="#0a0b0a")
        bar.pack(fill="x", padx=10, pady=8)
        self.pos = tk.Scale(bar, from_=0, to=1000, orient="horizontal", showvalue=False, length=420, command=lambda _: self.show(),
                            bg="#0a0b0a", fg="#e6e6e6", troughcolor="#2c2e2c", highlightthickness=0)
        self.pos.set(500)
        self.pos.pack(side="left")
        tk.Label(bar, text="Portraits per team", fg="#a3a3a3", bg="#0a0b0a").pack(side="left", padx=(16, 4))
        self.count = tk.Spinbox(bar, from_=1, to=12, width=3, command=self.redraw)
        self.count.delete(0, "end")
        self.count.insert(0, "6")
        self.count.pack(side="left")
        for text, fn in (("Start over", self.reset), ("Save", self.save)):
            tk.Button(bar, text=text, command=fn, bg="#1e7d46" if text == "Save" else "#2c2e2c", fg="white",
                      relief="flat", padx=12).pack(side="right", padx=4)
        self.cv.bind("<ButtonPress-1>", self.press)
        self.cv.bind("<B1-Motion>", self.move)
        self.cv.bind("<ButtonRelease-1>", self.release)
        self.show()

    def show(self):
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, int(self.n * self.pos.get() / 1000))
        ok, fr = self.cap.read()
        if not ok:
            return
        self.frame = fr
        h, w = fr.shape[:2]
        band = fr[: int(h * TOP)]
        sw = min(self.root.winfo_screenwidth() - 60, 1800)
        self.scale = sw / w
        rgb = cv2.cvtColor(cv2.resize(band, (sw, int(band.shape[0] * self.scale)), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        self.photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.cv.config(width=rgb.shape[1], height=rgb.shape[0])
        self.redraw()

    def frac(self, x, y):
        h, w = self.frame.shape[:2]
        return x / self.scale / w, y / self.scale / h

    def cal(self):
        n = int(self.count.get() or 6)
        return {"rows": [{"box": b, "count": n} for b in self.rows]}

    def redraw(self):
        self.cv.delete("all")
        self.cv.create_image(0, 0, image=self.photo, anchor="nw")
        h, w = self.frame.shape[:2]
        if self.rows:
            for x0, y0, x1, y1 in clipsort.slot_boxes(self.cal(), w, h):
                self.cv.create_rectangle(x0 * self.scale, y0 * self.scale, x1 * self.scale, y1 * self.scale, outline="#34c172")
        if self.mine is not None:
            x0, y0, x1, y1 = clipsort.slot_boxes(self.cal(), w, h)[self.mine]
            self.cv.create_rectangle(x0 * self.scale, y0 * self.scale, x1 * self.scale, y1 * self.scale, outline="#ff9a1f", width=3)
        steps = ["Drag the slider to a moment in a match, then drag a box around YOUR team's portraits.",
                 "Now drag a box around the OTHER team's portraits.",
                 "Click your own (highlighted) portrait.",
                 "Looks right? Save. (Green boxes should sit on each portrait; change the count if not.)"]
        self.msg.config(text=steps[min(len(self.rows) + (self.mine is not None), 3)])

    def press(self, e):
        if len(self.rows) < 2:
            self.drag = (e.x, e.y)
        else:
            h, w = self.frame.shape[:2]
            for i, (x0, y0, x1, y1) in enumerate(clipsort.slot_boxes(self.cal(), w, h)):
                if x0 * self.scale <= e.x <= x1 * self.scale and y0 * self.scale <= e.y <= y1 * self.scale:
                    self.mine = i
            self.redraw()

    def move(self, e):
        if self.drag:
            self.redraw()
            self.cv.create_rectangle(*self.drag, e.x, e.y, outline="#5bd690", dash=(4, 2))

    def release(self, e):
        if self.drag and abs(e.x - self.drag[0]) > 10 and abs(e.y - self.drag[1]) > 5:
            (ax, ay), (bx, by) = self.frac(*self.drag), self.frac(e.x, e.y)
            self.rows.append([min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)])
        self.drag = None
        self.redraw()

    def reset(self):
        self.rows, self.mine = [], None
        self.redraw()

    def save(self):
        if len(self.rows) < 1 or self.mine is None:
            return messagebox.showinfo("Shtudio Sort", "Mark at least one row and click your portrait first.")
        cal = self.cal()
        h, w = self.frame.shape[:2]
        crops = [self.frame[y0:y1, x0:x1] for x0, y0, x1, y1 in clipsort.slot_boxes(cal, w, h)]
        rings = [clipsort.ring_color(c) for c in crops]
        cal["hl"] = rings[self.mine].tolist()
        cal["base"] = np.median([r for i, r in enumerate(rings) if i != self.mine], 0).tolist()
        crop, clear = clipsort.find_mine(self.frame, cal)
        s = clipsort.load_settings()
        s["calibration"] = cal
        clipsort.save_settings(s)
        ok = crop is not None
        messagebox.showinfo("Shtudio Sort", "Saved. " + ("It finds your portrait in this frame." if ok else
                            "Saved, but the highlight isn't clear in this frame: try another moment and save again."))
        if ok:
            self.root.destroy()


def main(start=None):
    root = tk.Tk()
    clip = sys.argv[1] if len(sys.argv) > 1 and start is None else filedialog.askopenfilename(
        title="Pick one of your Deadlock clips (a moment in a match)", initialdir=str(start or clipsort.load_settings().get("clips") or ""),
        filetypes=[("Videos", "*.mp4 *.mkv *.mov *.webm")])
    if not clip:
        return root.destroy()
    Calibrate(root, Path(clip))
    root.mainloop()


if __name__ == "__main__":
    main()
