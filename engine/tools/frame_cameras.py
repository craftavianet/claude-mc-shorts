#!/usr/bin/env python3
"""Turn "frame" cameras into moving cameras that keep their subjects in shot, using where they really were (log.json).

A plan camera can say WHAT to film instead of WHERE the camera goes:

  {"name": "two_shot", "from": 0, "to": 80,
   "frame": {"subjects": ["player", "creeper#1"], "size": "full", "angle": [30, 60], "height": 12}}

  subjects  "player", a cast member's id, a watched entity from the log ("creeper#1", or "creeper" = the first one), or
            a point [x, y, z] (stage coordinates). Every subject is kept fully in frame for the whole shot.
  size      "wide" (lots of room), "full" (whole bodies, the default), "medium" (waist up), "close" (head and
            shoulders). Or "margin": 1.3 for a custom fit (1 = touching the frame edges).
  angle     where the camera stands, in degrees, around the subjects. Measured from the player's facing at the start
            of the shot: 0 = in front, looking at their face; 90 = their right side; -90 = their left; 180 = behind.
            ("around": "world" measures from the +x direction instead: 90 = +z.) A pair [a, b] eases from a to b
            over the shot (an orbit).
  height    camera elevation in degrees above the subjects (default 10). A pair eases too (a crane).
  scale     {"zombie#1": 2.5}: a subject made bigger than normal (its scale attribute), so the camera leaves room.
            Only for old recordings: the log now has every subject's real size.
  still     true: one fixed position that fits the subjects over the whole from/to range, for a fight or a winner shot
            (a camera that follows a fight lurches). It stays at least 6 blocks away, further for big mobs. Of an
            angle or height pair it takes the middle.
  fov       on the camera, as usual (default 60). Narrower = flatter, more "telephoto".
  smooth    ticks of smoothing on the subjects' movement (default 6), so the camera glides instead of jittering.

The camera keeps everything in a 9:16 frame (or the camera's own width/height), never closer than 2 blocks, never
below the subjects' feet. It does not check walls: on a cluttered set, pick angles with a clear view.

Usage: frame_cameras.py PLAN.json LOG.json OUT_CAMERAS.json [--base CAMERAS.json]
Writes every camera of the plan (or of --base) to OUT_CAMERAS.json, with frame cameras turned into "keys".
tools/scene.py runs this by itself before each export.
"""
import json
import math
import sys

HEIGHTS = {"player": 1.8, "creeper": 1.7, "zombie": 1.95, "husk": 1.95, "drowned": 1.95, "skeleton": 1.99,
           "stray": 1.99, "spider": 0.9, "enderman": 2.9, "witch": 1.95, "villager": 1.95, "pillager": 1.95,
           "iron_golem": 2.7, "cat": 0.7, "wolf": 0.85, "pig": 0.9, "cow": 1.4, "sheep": 1.3, "chicken": 0.7,
           "horse": 1.6, "experience_orb": 0.5, "item": 0.25, "slime": 1.0, "warden": 2.9, "allay": 0.6,
           "ravager": 2.2, "hoglin": 1.4, "zoglin": 1.4, "piglin": 1.95, "piglin_brute": 1.95, "zombified_piglin": 1.95,
           "vindicator": 1.95, "evoker": 1.95, "illusioner": 1.95, "wandering_trader": 1.95, "zombie_villager": 1.95,
           "wither_skeleton": 2.4, "wither": 3.5, "bogged": 1.99, "blaze": 1.8, "breeze": 1.77, "snow_golem": 1.9,
           "polar_bear": 1.4, "panda": 1.25, "ghast": 4.0, "happy_ghast": 4.0, "ender_dragon": 8.0, "camel": 2.375,
           "llama": 1.87, "donkey": 1.5, "mule": 1.6, "sniffer": 1.75, "giant": 12.0, "magma_cube": 1.0, "phantom": 0.5,
           "guardian": 0.85, "elder_guardian": 2.0, "creaking": 2.7, "goat": 1.3, "fox": 0.7, "cave_spider": 0.5}
WIDTHS = {"iron_golem": 0.8, "spider": 0.8, "warden": 0.6, "horse": 0.8, "experience_orb": 0.25, "item": 0.25,
          "ravager": 1.9, "hoglin": 1.2, "zoglin": 1.2, "polar_bear": 0.95, "wither": 1.3, "ghast": 2.2, "happy_ghast": 2.2,
          "ender_dragon": 8.0, "camel": 1.1, "sniffer": 1.2, "giant": 2.4, "panda": 0.85, "elder_guardian": 1.1,
          "wither_skeleton": 0.6, "cow": 0.6, "llama": 0.7, "donkey": 0.8, "mule": 0.8}   # half widths, incl. swinging limbs
SIZES = {"wide": (0.0, 1.1, 1.7), "full": (0.0, 1.1, 1.25), "medium": (0.45, 1.1, 1.15), "close": (0.72, 1.12, 1.3)}   # (bottom, top as a share of height incl. headroom, margin)


def smoothstep(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


LIMBS = 0.15   # legs, arms and heads swing this far out of the game's own box around a mob
STILL_MIN = 6.0   # a still camera never stands closer than this...
STILL_BODIES = 2.5   # ...or than this many times the biggest subject's height or width


class Track:
    """Positions of one subject per scene tick, stage-relative, with its height and (half) width. `size` is the logged
    [width, height]; older logs don't have it, then the tables above and the plan's "scale" are used."""

    def __init__(self, rows, cols, origin, kind, scale=None, size=None):
        ix, iy, iz = cols.index("x"), cols.index("y"), cols.index("z")
        self.byt = {r[0]: [r[ix] - origin[0], r[iy] - origin[1], r[iz] - origin[2]] for r in rows}
        self.ts = sorted(self.byt)
        base = kind.split(":")[-1].split("#")[0]
        if base not in HEIGHTS and not size:
            print(f'note: no size known for "{base}", using 1 block: set "scale" on the frame if it is cut off', file=sys.stderr)
        self.h = HEIGHTS.get(base, 1.0) * (scale or 1.0)
        self.w = WIDTHS.get(base, 0.45) * (scale or 1.0)
        if size:
            grown = float(size[1]) / HEIGHTS[base] if base in HEIGHTS else 1.0     # its real scale; WIDTHS knows the wide movers
            w = max(float(size[0]) / 2 + LIMBS * grown, WIDTHS.get(base, 0) * grown)
            # "scale" next to a logged size: it grows during the scene, so leave room for the bigger of the two
            self.h, self.w = (max(self.h, float(size[1])), max(self.w, w)) if scale else (float(size[1]), w)

    def at(self, t):
        if not self.ts:
            raise ValueError("no positions logged")
        if t <= self.ts[0]:
            return self.byt[self.ts[0]]
        if t >= self.ts[-1]:
            return self.byt[self.ts[-1]]
        while t not in self.byt:
            t -= 1
        return self.byt[t]

    def raw(self, t):
        return self.at(t)

    def smooth(self, t, w):
        ps = [self.at(t + k) for k in range(-w, w + 1)]
        return [sum(p[i] for p in ps) / len(ps) for i in range(3)]


class Fixed:
    def __init__(self, p):
        self.p, self.h, self.w = [float(v) for v in p], 0.0, 0.0

    def smooth(self, t, w):
        return self.p

    def raw(self, t):
        return self.p


def tracks_for(subjects, log, scales=None):
    scales = scales or {}
    origin = log["origin"]
    out = []
    for s in subjects:
        if isinstance(s, list):
            out.append(Fixed(s))
        elif s == "player":
            pl = log["player"]
            out.append(Track(pl["rows"], pl["columns"], origin, "player"))
        else:
            ents = log.get("entities", {})
            kind = s.replace("minecraft:", "")
            key = s if s in ents else next((k for k in ents if k.split("#")[0] == kind),
                                           next((k for k, e in ents.items() if e.get("type", "").replace("minecraft:", "") == kind), None))
            if key is None:
                raise SystemExit(f'frame subject "{s}" isn\'t in the log: add its type to the plan\'s "watch" list, or its id to '
                                 f'"cast" (logged: {", ".join(ents) or "nothing"})')
            e = ents[key]
            scale = scales.get(s, scales.get(key))
            out.append(Track(e["rows"], e["columns"], origin, e.get("type", key), float(scale) if scale else None, e.get("size")))
    return out


def player_facing_az(log, t):
    """Compass angle (0 = +x, 90 = +z) the player faces at scene tick t."""
    pl = log["player"]
    cols, rows = pl["columns"], pl["rows"]
    iy = cols.index("yaw")
    row = min(rows, key=lambda r: abs(r[0] - t))
    yaw = math.radians(row[iy])
    fx, fz = -math.sin(yaw), math.cos(yaw)
    return math.degrees(math.atan2(fz, fx))


def fit(points, c, az, el, fov, aspect, margin, dmin=2.0):
    """How far from c, and in which direction, a camera of this aspect (width/height) and vertical fov fits all points."""
    a, e = math.radians(az), math.radians(el)
    d = [math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a)]     # from the subjects to the camera
    f = [-d[0], -d[1], -d[2]]                                                     # view direction
    r = [f[2], 0.0, -f[0]]
    rl = math.hypot(r[0], r[2]) or 1.0
    r = [r[0] / rl, 0.0, r[2] / rl]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    tv = math.tan(math.radians(fov / 2))
    th = tv * aspect
    need = dmin
    for p in points:
        q = [p[i] - c[i] for i in range(3)]
        dr = sum(q[i] * r[i] for i in range(3))
        du = sum(q[i] * u[i] for i in range(3))
        df = sum(q[i] * f[i] for i in range(3))
        need = max(need, abs(dr) * margin / th - df, abs(du) * margin / tv - df)   # - df: further back needs less room
    return d, need


def glide(xs, k):
    """A smooth curve that never dips below xs: the largest value within k steps, then averaged over the same k steps.
    The camera pulls back before a sudden jump instead of lurching at it, and the subject still fits."""
    n = len(xs)
    top = [max(xs[max(0, i - k):i + k + 1]) for i in range(n)]
    pad = [top[0]] * k + top + [top[-1]] * k
    return [sum(pad[i:i + 2 * k + 1]) / (2 * k + 1) for i in range(n)]


def still(tracks, ts, az, el, fov, aspect, band, margin):
    """One eye and one look point that keep every subject in frame at all of these ticks."""
    lo, hi = band
    pts = [[p[0] + dx, p[1] + y * tr.h, p[2] + dz] for tr in tracks for p in map(tr.raw, ts) for y in (lo, hi)
           for dx, dz in ((tr.w, 0), (-tr.w, 0), (0, tr.w), (0, -tr.w))]
    look = [(min(p[i] for p in pts) + max(p[i] for p in pts)) / 2 for i in range(3)]
    away = max([STILL_MIN] + [STILL_BODIES * max(tr.h, 2 * tr.w) for tr in tracks])
    # "never closer than" counts from the subjects, not from the middle of the place they move around in
    a = math.radians(az)
    front = max((p[0] - look[0]) * math.cos(a) + (p[2] - look[2]) * math.sin(a) for p in pts)
    d, need = fit(pts, look, az, el, fov, aspect, margin, away + max(0.0, front))
    eye = [look[i] + d[i] * need for i in range(3)]
    eye[1] = max(eye[1], min(p[1] for tr in tracks for p in map(tr.raw, ts)) + 0.4)
    return eye, look


def pair(v, default):
    if v is None:
        v = default
    return (float(v[0]), float(v[1])) if isinstance(v, list) else (float(v), float(v))


def resolve(cam, plan, log):
    fr = cam["frame"]
    subjects = fr.get("subjects") or ["player"]
    tracks = tracks_for(subjects, log, fr.get("scale"))
    lo, hi, margin = SIZES.get(fr.get("size", "full"), SIZES["full"])
    margin = float(fr.get("margin", margin))
    a0, a1 = pair(fr.get("angle"), 0)
    e0, e1 = pair(fr.get("height"), 10)
    fov = float(cam.get("fov", 60))
    w = int(fr.get("smooth", 6))
    width = cam.get("width", plan.get("export", {}).get("width", 1080))
    height = cam.get("height", plan.get("export", {}).get("height", 1920))
    t0 = int(cam.get("from", 0))
    t1 = int(cam.get("to", plan.get("length", 100)))
    relative = fr.get("around", "player") == "player"
    base_az = player_facing_az(log, t0) if relative else 0.0
    out = {k: v for k, v in cam.items() if k not in ("frame", "pos", "look", "keys")}
    if fr.get("still"):
        eye, look = still(tracks, range(t0, t1 + 1), base_az + (a0 + a1) / 2, (e0 + e1) / 2, fov, width / height, (lo, hi), margin)
        key = {"pos": [round(v, 3) for v in eye], "look": [round(v, 3) for v in look], "fov": round(fov, 2)}
        out["keys"] = [{"t": t0, **key}, {"t": t1, **key}]
        return out
    shots = []
    step = 2
    ts = list(range(t0, t1, step)) + [t1]
    for t in ts:
        u = smoothstep((t - t0) / max(1, t1 - t0))
        az = base_az + a0 + (a1 - a0) * u
        el = e0 + (e1 - e0) * u
        pts, mid, floor = [], [], None
        for tr in tracks:
            # the smoothed position steers the camera; the real one must stay in frame too (a sudden knockback)
            calm = tr.smooth(t, w)
            mid.append([calm[0], calm[1] + (lo + hi) / 2 * tr.h, calm[2]])
            for p in (calm, tr.raw(t)):
                floor = p[1] if floor is None else min(floor, p[1])
                for y in (lo, hi):
                    for dx, dz in ((tr.w, 0), (-tr.w, 0), (0, tr.w), (0, -tr.w)):
                        pts.append([p[0] + dx, p[1] + y * tr.h, p[2] + dz])
        look = [sum(m[i] for m in mid) / len(mid) for i in range(3)]   # smoothed positions only: no jolt on a knockback
        d, need = fit(pts, look, az, el, fov, width / height, margin)
        shots.append((t, look, d, need, floor))
    keys = []
    for (t, look, d, _, floor), need in zip(shots, glide([s[3] for s in shots], max(1, w // step))):
        eye = [look[i] + d[i] * need for i in range(3)]
        eye[1] = max(eye[1], floor + 0.4)
        keys.append({"t": t, "pos": [round(v, 3) for v in eye], "look": [round(v, 3) for v in look], "fov": round(fov, 2)})
    out["keys"] = keys
    return out


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    base = argv[argv.index("--base") + 1] if "--base" in argv else None
    if base:
        args.remove(base)
    if len(args) != 3:
        raise SystemExit(__doc__)
    plan = json.load(open(args[0], encoding="utf-8"))
    log = json.load(open(args[1], encoding="utf-8"))
    cams = json.load(open(base, encoding="utf-8")) if base else plan.get("cameras", [])
    out = [resolve(c, plan, log) if "frame" in c else c for c in cams]
    json.dump(out, open(args[2], "w", encoding="utf-8"), indent=1)
    n = sum(1 for c in cams if "frame" in c)
    print(f"frame cameras: {n} worked out from the log ({', '.join(c['name'] for c in cams if 'frame' in c) or 'none'})")


if __name__ == "__main__":
    main(sys.argv[1:])
