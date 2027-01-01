"""Deadlock rank badges for the ladder: 8 seconds each, see-through background, 60 fps.

Every clip is made to start at the same moment: put all 11 on the timeline at the same time, one per step, and they spin
in bottom to top, a sheen runs up the ladder, then Phantom, Ascendant and Eternus light up in turn.

  blender -b -P badges.py -- [--only Eternus,Oracle] [--size 1080] [--samples 48] [--preview]
Finished frames are kept, so running it again carries on where it stopped."""
import argparse, math, os, shutil, sys, time
import bpy, bmesh
import numpy as np
from mathutils import Matrix, Vector

RANKS = ["Initiate", "Seeker", "Acolyte", "Sentinel", "Mystic", "Ritualist", "Emissary", "Oracle", "Phantom", "Ascendant", "Eternus"]
FPS, LEN = 60, 480
# ---- timing, in frames (60 = one second)
START, STEP = 6, 4            # the first badge starts here; each one up the ladder starts STEP frames later
SPIN, TURN = 96, 360          # how long the spin takes, and how far it turns
SHEEN, SHEEN_STEP, SHEEN_LEN = 168, 6, 50   # the light that slides over the metal, bottom to top
SHINE = {"Phantom": (264, .45), "Ascendant": (300, .5), "Eternus": (336, 1.0)}  # when it lights up, and how bright
SHINE_UP, SHINE_DOWN, SHINE_KEEP = 16, 60, .45  # rise, fall, and how much glow stays on
COLOR = {"Phantom": (.58, .42, 1), "Ascendant": (1, .62, .22), "Eternus": (.25, 1, .85)}
MAP_TINT = {"Eternus": (.12, .95, .78, 1), "Ascendant": (1, .55, .2, 1)}  # the models' own glow maps
MAP_GLOW = {"Eternus": (.9, 6.5), "Ascendant": (.25, .45)}                # resting, lit
HALO = {"Phantom": 1.3, "Ascendant": .75, "Eternus": 2.4}                  # how far the glow reaches out
LIT = {"Phantom": 160, "Ascendant": 50, "Eternus": 520}                     # its own coloured light while lit
LIFT = {"Seeker": 1.7, "Initiate": 1.25, "Phantom": 1.35}                 # dark materials get more light


def ease(x):
    x = min(1, max(0, x))
    return 1 - (1 - x) ** 4


def smooth(x):
    x = min(1, max(0, x))
    return x * x * (3 - 2 * x)


def pose(rank, f):
    """(turn in degrees, scale, sheen 0..1 or None, shine 0..1) of a badge at frame f"""
    i = RANKS.index(rank)
    a = f - START - i * STEP
    turn, size = -TURN * (1 - ease(a / SPIN)), ease(a / 34) if a > 0 else 0
    s = (f - SHEEN - i * SHEEN_STEP) / SHEEN_LEN
    sheen = s if 0 < s < 1 else None
    shine = 0
    if rank in SHINE:
        t0, top = SHINE[rank]
        if f > t0:
            shine = top * (smooth((f - t0) / SHINE_UP) if f < t0 + SHINE_UP else 1 - (1 - SHINE_KEEP) * smooth((f - t0 - SHINE_UP) / SHINE_DOWN))
            if t0 < f < t0 + SHEEN_LEN:  # (a second sheen as it lights up)
                sheen = (f - t0) / SHEEN_LEN
    return turn, size, sheen, shine


def light(name, loc, energy, size, color=(1, 1, 1), target=(0, 0, 0)):
    d = bpy.data.lights.new(name, "AREA")
    d.energy, d.shape, d.color = energy, "RECTANGLE", color
    d.size, d.size_y = size
    o = bpy.data.objects.new(name, d)
    bpy.context.collection.objects.link(o)
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    return o


class Badge:
    def __init__(self, rank, src):
        self.rank, self.maps = rank, []
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=os.path.join(src, rank + ".glb"))
        obs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        for o in obs:  # (a stray invisible square from the game's editor)
            bad = {i for i, m in enumerate(o.data.materials) if m and m.name.startswith("editor_transparent")}
            bm = bmesh.new()
            bm.from_mesh(o.data)
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index in bad], context="FACES")
            bm.to_mesh(o.data)
            bm.free()
            for m in o.data.materials:
                b = m and m.node_tree and next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                e = b and b.inputs.get("Emission Color")
                if e and e.is_linked and rank in MAP_TINT:
                    nt, tex = m.node_tree, e.links[0].from_socket
                    g = nt.nodes.new("ShaderNodeVectorMath")
                    g.operation = "MULTIPLY"
                    g.inputs[1].default_value = MAP_TINT[rank][:3]
                    nt.links.new(tex, g.inputs[0])
                    nt.links.new(g.outputs[0], e)
                    self.maps.append(b.inputs["Emission Strength"])
        bpy.context.view_layer.update()
        pts = [o.matrix_world @ v.co for o in obs for v in o.data.vertices]
        lo, hi = (Vector([fn(p[i] for p in pts) for i in range(3)]) for fn in (min, max))
        size = 2.0 / max(hi.x - lo.x, hi.z - lo.z)
        self.spin = bpy.data.objects.new("spin", None)
        bpy.context.collection.objects.link(self.spin)
        for o in [o for o in bpy.context.scene.objects if o.parent is None and o is not self.spin]:
            o.parent = self.spin
            o.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ Matrix.Scale(size, 4) @ Matrix.Translation(-(lo + hi) / 2) @ o.matrix_world

    def stage(self, size, samples):
        sc, lift = bpy.context.scene, LIFT.get(self.rank, 1)
        sc.render.engine = "CYCLES"
        sc.cycles.samples, sc.cycles.use_adaptive_sampling, sc.cycles.max_bounces = samples, True, 4
        sc.cycles.use_denoising = True
        sc.render.film_transparent = True
        sc.render.resolution_x = sc.render.resolution_y = size
        sc.render.resolution_percentage = 100
        sc.render.use_motion_blur, sc.render.motion_blur_shutter = True, .5
        sc.render.use_persistent_data = False  # (kept data loses the lights on some frames: badges turn black)
        sc.render.fps = FPS
        ims = sc.render.image_settings
        ims.file_format, ims.color_mode, ims.color_depth = "PNG", "RGBA", "8"
        sc.view_settings.view_transform = "Standard"
        wd = bpy.data.worlds.new("w")
        sc.world = wd
        wd.use_nodes = True
        nt = wd.node_tree
        bg = next(n for n in nt.nodes if n.type == "BACKGROUND")
        tc, sep, mr, rp = (nt.nodes.new("ShaderNode" + k) for k in ("TexCoord", "SeparateXYZ", "MapRange", "ValToRGB"))
        mr.inputs[1].default_value = -1
        rp.color_ramp.elements[0].color, rp.color_ramp.elements[1].color = (.02, .025, .04, 1), (.55, .62, .75, 1)
        for a, b in ((tc.outputs["Generated"], sep.inputs[0]), (sep.outputs[2], mr.inputs[0]), (mr.outputs[0], rp.inputs[0]), (rp.outputs[0], bg.inputs[0])):
            nt.links.new(a, b)
        bg.inputs[1].default_value = .7 * lift
        light("key", (-2.6, -4, 3), 260 * lift, (2.2, 2.2), (1, .96, .9))
        light("fill", (3.5, -4, .3), 70 * lift, (3, 3), (.8, .88, 1))
        light("rimL", (-3.2, 2.2, 1.2), 300 * lift, (.8, 4), (.75, .87, 1))
        light("rimR", (3.2, 2.2, 1.2), 300 * lift, (.8, 4), (.9, .95, 1))
        self.sheen = light("sheen", (0, -3, 1), 0, (.45, 5))
        self.glow = light("glow", (0, -3, -1.2), 0, (2.5, 2.5), COLOR.get(self.rank, (1, 1, 1)))
        self.sheen.data.cycles.max_bounces = 2
        cam = bpy.data.cameras.new("cam")
        cam.lens = 85
        co = bpy.data.objects.new("cam", cam)
        bpy.context.collection.objects.link(co)
        co.location, co.rotation_euler = (0, -6.0, 0), (math.radians(90), 0, 0)
        sc.camera = co
        return sc

    def set(self, f, key=None):
        turn, size, sheen, shine = pose(self.rank, f)
        self.spin.rotation_euler[2], self.spin.scale = math.radians(turn), [max(size, 1e-4)] * 3
        if key is not None:
            self.spin.keyframe_insert("rotation_euler", frame=key)
            self.spin.keyframe_insert("scale", frame=key)
        return turn, size, sheen, shine

    def render(self, f, out):
        sc = bpy.context.scene
        self.spin.animation_data_clear()
        moving = self.set(f - 1, f - 1)[:2] != self.set(f + 1, f + 1)[:2]
        _, _, sheen, shine = self.set(f, f)
        sc.render.use_motion_blur = moving
        x = -4.2 + 8.4 * smooth(sheen) if sheen is not None else 0
        self.sheen.location = (x, -2.6, 1.1)
        self.sheen.rotation_euler = (Vector((x * .15, 0, 0)) - self.sheen.location).to_track_quat("-Z", "Y").to_euler()
        self.sheen.rotation_euler.rotate_axis("Z", math.radians(18))  # (slanted, like light off a blade)
        self.sheen.data.energy = (150 if shine and self.rank == "Ascendant" else 330) * math.sin(math.pi * sheen) if sheen is not None else 0
        self.glow.data.energy = LIT.get(self.rank, 0) * shine
        for o in (self.sheen, self.glow):  # (a light that's off still blocks the others)
            o.hide_render = o.data.energy <= 0
        for s in self.maps:
            lo, hi = MAP_GLOW[self.rank]
            s.default_value = lo + (hi - lo) * shine
        sc.frame_set(f)
        sc.render.filepath = out
        bpy.ops.render.render(write_still=True)
        return shine


def blur(a, sigma):
    """A gaussian blur with plain numpy (Blender has no OpenCV): on a smaller copy when it's wide."""
    h = a.shape[0]
    k = max(1, int(sigma / 4))
    while h % k:
        k -= 1
    s = a.reshape(h // k, k, h // k, k, -1).mean((1, 3))
    r = int(3 * sigma / k) + 1
    g = np.exp(-.5 * (np.arange(-r, r + 1) / (sigma / k)) ** 2)
    g /= g.sum()
    for ax in (0, 1):
        p = np.pad(s, [(r, r) if i == ax else (0, 0) for i in range(3)])
        s = sum(w * np.take(p, range(j, j + s.shape[ax]), axis=ax) for j, w in enumerate(g))
    if k == 1:
        return s
    n = s.shape[0]  # back up, smoothly
    t = np.clip((np.arange(h) + .5) / k - .5, 0, n - 1)
    i = np.minimum(t.astype(int), n - 2)
    w = t - i
    s = s[i] * (1 - w)[:, None, None] + s[i + 1] * w[:, None, None]
    return s[:, i] * (1 - w)[None, :, None] + s[:, i + 1] * w[None, :, None]


def halo(path, out, rank, shine):
    """The glow around a lit badge: its bright parts bloom, plus a soft halo in its colour. Kept see-through."""
    im = bpy.data.images.load(path)
    n = im.size[0]
    px = np.empty(n * n * 4, np.float32)
    im.pixels.foreach_get(px)
    px = px.reshape(n, n, 4)
    a = px[..., 3:]
    c = px[..., :3] * a
    hot = c * np.clip((c.max(2, keepdims=True) - .6) / .4, 0, 1)
    tint = np.array(COLOR[rank], np.float32)
    g = sum(blur(hot, n * s) for s in (.006, .02, .05)) * .9 * shine
    g = g + blur(a, n * .045) * tint * .55 * shine + blur(a, n * .012) * tint * .25 * shine
    g = np.clip(g * HALO[rank], 0, 1)
    o = 1 - (1 - np.clip(c, 0, 1)) * (1 - g * (1 - .6 * a))
    al = np.maximum(a, g.max(2, keepdims=True))
    px = np.dstack([np.minimum(o, al) / np.maximum(al, 1e-4), al]).astype(np.float32)
    new = bpy.data.images.new("out", n, n, alpha=True)
    new.pixels.foreach_set(px.ravel())
    new.filepath_raw, new.file_format = out, "PNG"
    new.save()
    bpy.data.images.remove(im)
    bpy.data.images.remove(new)


def use_gpu(sc):
    try:
        p = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
            try:
                p.compute_device_type = kind
            except TypeError:
                continue
            p.get_devices()
            on = [d for d in p.devices if d.type == kind]
            for d in p.devices:
                d.use = d.type == kind
            if on:
                sc.cycles.device = "GPU"
                return f"{on[0].name} ({kind})"
    except (KeyError, AttributeError):
        pass
    sc.cycles.device = "CPU"
    return "the processor (no graphics card found: this will be slow)"


def encode(folder, out, size, step):
    """The frames as a ProRes 4444 .mov (see-through), made by Blender itself."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.resolution_x = sc.render.resolution_y = size
    sc.render.resolution_percentage, sc.render.fps = 100, FPS // step
    sc.frame_start, sc.frame_end = 1, LEN // step
    sc.view_settings.view_transform = "Standard"
    sc.render.film_transparent = True
    ed = sc.sequence_editor_create()
    strips = ed.strips if hasattr(ed, "strips") else ed.sequences
    names = [f"{f:04d}.png" for f in range(0, LEN, step)]
    s = strips.new_image("b", os.path.join(folder, names[0]), 1, 1)
    for n in names[1:]:
        s.elements.append(n)
    s.frame_final_duration = len(names)
    s.blend_type = "REPLACE"
    ims, ff = sc.render.image_settings, sc.render.ffmpeg
    if hasattr(ims, "media_type"):
        ims.media_type = "VIDEO"
    ims.file_format = "FFMPEG"
    ff.format = "QUICKTIME"
    try:
        ff.codec = "PRORES"
        ff.ffmpeg_prores_profile = "4444"
    except (TypeError, AttributeError):  # (older Blender: also see-through, bigger files)
        ff.codec = "QTRLE"
    ims.color_mode = "RGBA"
    ff.audio_codec = "NONE"
    sc.render.use_file_extension = False
    sc.render.filepath = out
    bpy.ops.render.render(animation=True)


def main():
    ap = argparse.ArgumentParser()
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--only", default="")
    ap.add_argument("--size", type=int, default=1080)
    ap.add_argument("--samples", type=int, default=48)
    ap.add_argument("--src", default=here)
    ap.add_argument("--out", default=os.path.join(here, "clips"))
    ap.add_argument("--step", type=int, default=1, help="every n-th frame (previews)")
    ap.add_argument("--no-video", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    todo = [r for r in RANKS if not a.only or r in a.only.split(",")]
    for r in todo:
        n, t0 = RANKS.index(r) + 1, time.time()
        raw = os.path.join(a.out, "frames", f"{n:02d} {r}")
        os.makedirs(raw, exist_ok=True)
        b = Badge(r, a.src)
        sc = b.stage(a.size, a.samples)
        print(f"== {r}: rendering on {use_gpu(sc)}", flush=True)
        seen = {}  # (a badge that isn't moving is drawn once and its picture used again)
        for f in range(0, LEN, a.step):
            p = os.path.join(raw, f"{f:04d}.png")
            look = repr(pose(r, f)) + repr(pose(r, f - 1)[:2] == pose(r, f + 1)[:2])
            if os.path.exists(p) and os.path.getsize(p):
                seen.setdefault(look, p)
                continue
            if look in seen:
                shutil.copyfile(seen[look], p)
                continue
            tmp = os.path.join(raw, "now.png")
            shine = b.render(f, tmp)
            if shine > 0:
                halo(tmp, os.path.join(raw, "lit.png"), r, shine)
                os.replace(os.path.join(raw, "lit.png"), tmp)
            os.replace(tmp, p)
            seen[look] = p
            if len(seen) % 20 == 0:
                print(f"   {r}: frame {f} of {LEN}", flush=True)
        if not a.no_video:
            encode(raw, os.path.join(a.out, f"{n:02d} {r}.mov"), a.size, a.step)
        print(f"== {r} done in {(time.time() - t0) / 60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
