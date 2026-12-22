#!/usr/bin/env python3
"""The check of a Short: is the recorded picture long enough, is what the voice names really in it, does the text fit,
and is the finished file sound? tools/edit.py runs it by itself; for a finished video:

  python3 tools/qc.py short.mp4 [edit.json]      (without edit.json: the one next to the video, if there is one)

Writes <video>_qc.json and <video>_qc.jpg (3 labelled frames per shot, a red border on a FAIL, orange on a WARN),
prints one PASS / WARN / FAIL line and ends with exit code 1 on a FAIL.

Before rendering (from edit.json, words.json, log.json and cameras_used.json, so it costs nothing):
  footage   every shot, split and band has video for its whole length (else the picture would freeze, or end early)
  picture   the labels in a shot's "shows" are in frame for a quarter of the shot, alive, and neither a speck nor so
            close that only a part shows. Without "shows", mob names spoken during the shot are looked for: WARN only
  text      captions, banner and graphics stay inside the frame and don't cover each other
  words     words.json belongs to this voice file
After rendering: 1080x1920, frame rate, video as long as the sound, held (repeated) or black picture, silence inside
the speech, loudness -14 LUFS, true peak.

It can't see walls or trees in front of a subject, nor blocks and props: look at the sheet for those.
"""
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":   # run under the engine's own Python (pyenv/: numpy + Pillow), made by `scene.py setup`
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import _pyenv
    _pyenv.reexec()

import numpy as np

import edit
import frame_cameras

W, H = edit.W, edit.H
SLACK = 0.05              # seconds a shot may run past its video: 3 frames, nobody sees it
IN_FRAME = 0.25           # share of the shot a named subject must be in the picture
TINY, SMALL = 0.04, 0.08  # its height as a share of the frame: a speck, and rather small
HUGE, PART = 1.3, 0.6     # ... or taller than the frame with less than this share of the body showing: only legs or a flank
HOLD = 0.3                # seconds of repeated frames that count as a held picture
SW, SH = 240, 426         # the size the finished video is looked at
MOMENTS = 12              # how many times in a shot the picture is worked out

# Mob names as they're spoken -> entity types. Only a fallback for shots without "shows". Turkish words take endings
# (golemin, zombiler, kurda), so those are matched too, but only real ones: "kurtul" (escape) isn't a wolf.
SAME = {n: [n] for n in ("creeper enderman blaze ghast warden wither hoglin zoglin ravager vindicator evoker pillager slime "
                         "phantom breeze allay shulker panda").split()}
NAMES = {
    "tr": {**SAME, "demir golem": ["iron_golem"], "kardan adam": ["snow_golem"], "golem": ["iron_golem", "snow_golem"],
           "wither iskelet": ["wither_skeleton"], "iskelet": ["skeleton", "stray", "bogged", "wither_skeleton"],
           "zombi piglin": ["zombified_piglin"], "piglin brute": ["piglin_brute"], "brute": ["piglin_brute"],
           "piglin": ["piglin", "piglin_brute", "zombified_piglin"], "zombi": ["zombie", "husk", "drowned", "zombie_villager", "giant"],
           "kutup ayı": ["polar_bear"], "ayı": ["polar_bear", "panda"], "kurt": ["wolf"], "kurd": ["wolf"], "köpek": ["wolf"],
           "köpeğ": ["wolf"], "kedi": ["cat", "ocelot"], "köylü": ["villager"], "inek": ["cow", "mooshroom"], "ineğ": ["cow", "mooshroom"],
           "koyun": ["sheep"], "tavuk": ["chicken"], "tavuğ": ["chicken"], "domuz": ["pig"], "tilki": ["fox"], "cadı": ["witch"],
           "mağara örümceğ": ["cave_spider"], "örümcek": ["spider", "cave_spider"], "örümceğ": ["spider", "cave_spider"],
           "ejderha": ["ender_dragon"], "yağmacı": ["pillager"]},
    "en": {**SAME, "iron golem": ["iron_golem"], "snow golem": ["snow_golem"], "golem": ["iron_golem", "snow_golem"],
           "wither skeleton": ["wither_skeleton"], "skeleton": ["skeleton", "stray", "bogged", "wither_skeleton"], "stray": ["stray"],
           "zombified piglin": ["zombified_piglin"], "piglin brute": ["piglin_brute"], "brute": ["piglin_brute"],
           "piglin": ["piglin", "piglin_brute", "zombified_piglin"], "zombie": ["zombie", "husk", "drowned", "zombie_villager", "giant"],
           "husk": ["husk"], "drowned": ["drowned"], "polar bear": ["polar_bear"], "bear": ["polar_bear", "panda"], "wolf": ["wolf"],
           "wolve": ["wolf"], "dog": ["wolf"], "cat": ["cat", "ocelot"], "villager": ["villager"], "cow": ["cow", "mooshroom"],
           "sheep": ["sheep"], "chicken": ["chicken"], "pig": ["pig"], "fox": ["fox"], "witch": ["witch"],
           "cave spider": ["cave_spider"], "spider": ["spider", "cave_spider"], "dragon": ["ender_dragon"]}}
V = "[ıiuü]"
ENDING = {"en": r"(e?s)?",
          "tr": rf"(l[ae]r)?({V}|[sy]{V}|{V}[mn]|{V}m{V}z)?(n?{V}n|n?[dt][ae]n?|[nsy]?[ae]|y?l[ae]|[yn]{V}|[dt]{V}r)?"}


# ------------------------------------------------------------------ findings
def new():
    return {"problems": [], "shots": [], "unchecked": [], "measured": {}}


def add(found, level, shot, what):
    """shot: its number (1 = the first), or None for the whole video."""
    p = {"level": level, "shot": shot, "what": what}
    if p not in found["problems"]:       # "kutup ayı ... ayı" names one bear twice
        found["problems"].append(p)


def verdict(found, shot=None):
    levels = {p["level"] for p in found["problems"] if shot is None or p["shot"] == shot}
    return "FAIL" if "FAIL" in levels else "WARN" if "WARN" in levels else "PASS"


def shot_at(e, t):
    return next((k + 1 for k, s in reversed(list(enumerate(e["shots"]))) if t >= s["t"] - 0.001), 1) if e else None


# ------------------------------------------------------------------ where things are in the picture
def camera_at(sc, cam, t):
    """(eye, look, vertical fov) of a camera at scene tick t, in stage coordinates; None when it isn't known."""
    c = sc.cams.get(cam)
    if not c:
        return None
    if c.get("pov"):
        o = sc.log["origin"]
        r = min(sc.rows, key=lambda r: abs(r[0] - t))
        x, y, z, yaw, pitch = (r[sc.cols.index(k)] for k in ("x", "y", "z", "yaw", "pitch"))
        yaw, pitch, eye = math.radians(yaw), math.radians(pitch), [x - o[0], y - o[1] + 1.62, z - o[2]]
        ahead = [-math.sin(yaw) * math.cos(pitch), -math.sin(pitch), math.cos(yaw) * math.cos(pitch)]
        return eye, [p + q for p, q in zip(eye, ahead)], c.get("fov") or 70
    fov, ks = c.get("fov") or 70, c.get("keys")
    if ks:
        b = next((i for i, k in enumerate(ks) if k["t"] >= t), len(ks) - 1)
        a = b - 1 if b and ks[b]["t"] > t else b
        u = (t - ks[a]["t"]) / (ks[b]["t"] - ks[a]["t"]) if b > a else 0.0
        eye, look_at = ([p + (q - p) * u for p, q in zip(ks[a][k], ks[b][k])] for k in ("pos", "look"))
        return eye, look_at, ks[a].get("fov", fov) * (1 - u) + ks[b].get("fov", fov) * u
    return (c["pos"], c["look"], fov) if c.get("pos") and c.get("look") else None   # a "frame" or "move" not worked out


def window(view, crop):
    """The part of the exported picture the Short shows, in -1..1 screen units: (left, right, bottom, top)."""
    if crop == "menu":
        return -2 / 3, 2 / 3, -2 / 3, 2 / 3
    c = view.scene.cams.get(view.cam, {})
    return (-2 / 3, 2 / 3, -1, 1 / 3) if c.get("pov") and c.get("width") == 1620 else (-1, 1, -1, 1)


def tick_at(view, sec):
    """The scene tick shown at a second of a camera's video (edit.Scene.seconds the other way round)."""
    sc = view.scene
    return float(np.interp(sc.video_start(view.cam) + (sec - 0.1) * 20, [r[1] for r in sc.rows], [r[0] for r in sc.rows]))


def kind_of(label, e):
    return "player" if label == "player" else str(e.get("type") or label).split(":")[-1].split("#")[0]


class Subject:
    """One logged entity (or the player, or a fixed point): its body over time, and when it died."""

    def __init__(self, log, label):
        self.fixed, self.dead = None, None
        if isinstance(label, list):
            self.fixed = [float(v) for v in label]
            return
        e, o = log["player"] if label == "player" else log["entities"][label], log["origin"]
        self.t = np.array([r[0] for r in e["rows"]], float)
        self.xyz = np.array([[r[e["columns"].index(k)] - o[i] for i, k in enumerate("xyz")] for r in e["rows"]], float)
        kind = kind_of(label, e)
        w, h = 2 * frame_cameras.WIDTHS.get(kind, 0.45), frame_cameras.HEIGHTS.get(kind, 1.0)
        if e.get("size"):        # the engine's own measure, scale included (older logs don't have it). It's the hitbox: a
            hit = [float(v) for v in e["size"]]                    # ravager's head and back stick out of it, so keep our width
            w, h = max(hit[0], w * hit[1] / h) if kind in frame_cameras.WIDTHS else hit[0], hit[1]
        self.size = w, h
        self.dead = min((ev["t"] for ev in log["events"] if ev["name"] in (f"{label}.death", f"{label}.gone")), default=None)

    def points(self, t):
        """Points all through its body at scene tick t, feet first; None when it isn't there."""
        if self.fixed:
            return np.array([self.fixed])
        if t < self.t[0] - 1 or t > self.t[-1] + 1 or (self.dead is not None and t > self.dead + 20):   # a body falls for a second
            return None
        p, (w, h) = self.xyz[int(np.abs(self.t - t).argmin())], self.size
        return np.array([[p[0] + dx * w / 2, p[1] + y * h, p[2] + dz * w / 2] for y in np.linspace(0, 1, 11) for dx in (-1, 0, 1) for dz in (-1, 0, 1)])


def seen(points, cam, aspect, win):
    """What the picture shows of a body: the share of it in frame, the share of the frame it covers, its height in
    frames, and whether its upper third is in frame."""
    eye, fov = np.array(cam[0], float), float(cam[2])
    f = np.array(cam[1], float) - eye
    f /= np.linalg.norm(f) or 1.0
    r = np.array([-f[2], 0.0, f[0]])
    r /= np.linalg.norm(r) or 1.0
    q = points - eye
    z = q @ f
    front = z > 0.05
    if not front.any():
        return 0.0, 0.0, 0.0, False
    tv = math.tan(math.radians(fov / 2))
    x, y = (q @ r)[front] / (z[front] * tv * aspect), (q @ np.cross(r, f))[front] / (z[front] * tv)
    left, right, bottom, top = win
    ok = (x >= left) & (x <= right) & (y >= bottom) & (y <= top)
    area = max(0.0, min(right, x.max()) - max(left, x.min())) * max(0.0, min(top, y.max()) - max(bottom, y.min()))
    upper = np.arange(len(points))[front] >= len(points) * 0.65
    return ok.sum() / len(points), area / ((right - left) * (top - bottom)), (y.max() - y.min()) / (top - bottom), bool(ok[upper].any())


def look(view, crop, half, subject, t0, t1):
    """How a subject shows between two scene ticks of a view; None when the camera isn't known."""
    left, right, bottom, top = window(view, crop)
    if half:                      # a split shows the middle half of each picture
        left, right = left / 2, right / 2
    hits = []
    for i in range(MOMENTS):
        t = t0 + (t1 - t0) * (i + 0.5) / MOMENTS
        cam, pts = camera_at(view.scene, view.cam, t), subject.points(t)
        if cam is None:
            return None
        if pts is None:
            continue
        share, area, height, head = seen(pts, cam, view.info["w"] / view.info["h"], (left, right, bottom, top))
        if share >= 0.3 or area >= 0.35:
            hits.append((height, share, head))
    height, share, head = (float(x) for x in np.median(np.array(hits, float), 0)) if hits else (0.0, 0.0, 0.0)
    tall = not subject.fixed and subject.size[1] >= 1.5 * subject.size[0]      # its head is on top: a face close-up is fine
    return {"in_frame": round(len(hits) / MOMENTS, 2), "height": round(height, 3), "gone": subject.dead is not None and subject.dead <= t0,
            "part": height > HUGE and share < PART and not (tall and head)}


def spoken(words, lang):
    """Mob names said in these words: [(name, [types])]. Longer names first, so "zombi piglin" isn't also a zombie."""
    names, ending = NAMES.get(lang, NAMES["en"]), ENDING.get(lang, ENDING["en"])
    toks, out = [edit.norm(w["w"]) for w in words], []
    for name, types in sorted(names.items(), key=lambda n: -len(n[0].split())):
        parts = name.split()
        for i in range(len(toks) - len(parts) + 1):
            here = toks[i:i + len(parts)]
            if all(here) and here[:-1] == parts[:-1] and re.fullmatch(re.escape(parts[-1]) + ending, here[-1]):
                out.append((name, types))
                toks[i:i + len(parts)] = [""] * len(parts)
    return out


def judge(v, declared):
    """[(level, what)] for one subject as look() saw it."""
    bad = "FAIL" if declared else "WARN"
    if v["gone"]:
        return [(bad, "is already dead or gone when the shot starts")]
    if v["in_frame"] < IN_FRAME:
        return [(bad, f"is in the picture for only {v['in_frame'] * 100:.0f}% of the shot" if v["in_frame"] else "is never in the picture")]
    if v["part"]:
        return [(bad, f"is {v['height'] * 100:.0f}% of the frame height, so only a part of it shows (legs, a flank): use a wider camera")]
    if 0 < v["height"] < TINY:
        return [(bad, f"is a speck ({v['height'] * 100:.0f}% of the frame height)")]
    return [("WARN", f"is small ({v['height'] * 100:.0f}% of the frame height)")] if 0 < v["height"] < SMALL and declared else []


def picture(e, k, s, said, found, rec):
    """Is what shot k is about in the picture?"""
    shows = s.get("shows")
    if shows == []:
        return
    cams = [(s["views"][n], s.get("crop") if n == "main" else None, "split" in s["views"]) for n in ("main", "split") if n in s["views"]]
    cams = [c for c in cams if c[0].scene]
    if not cams:
        if shows:
            found["unchecked"].append(f"shot {k}: {', '.join(map(str, shows))} (a clip from outside has no log: look at the sheet)")
        return
    for name, types in ([(x, None) for x in shows] if shows else spoken(said, e["lang"])):
        spots = []                       # every logged thing this name can mean, through every camera of the shot
        for v, crop, half in cams:
            ents = {n: en for n, en in v.scene.log.get("entities", {}).items() if en["rows"]}
            if isinstance(name, list) or name == "player" or name in ents:
                labels = [name]
            else:
                labels = [n for n, en in ents.items() if kind_of(n, en) in (types or [name.split(":")[-1]])]
            spots += [(v, crop, half, n) for n in labels]
        if not spots:
            if shows:
                logged = ", ".join(["player", *sorted({n for v, _, _ in cams for n in v.scene.log.get("entities", {})})])
                add(found, "FAIL", k, f'"{name}" isn\'t in the log of {cams[0][0].name}: add its type to the plan\'s "watch" list and record again (logged: {logged})')
            continue
        best = None                      # of several it's enough that one shows well
        for v, crop, half, label in spots:
            if label == "player" and v.scene.cams.get(v.cam, {}).get("pov"):    # we look through their eyes
                best = ((True, True, 1.0), label, {"in_frame": 1.0, "height": 0.0, "gone": False, "part": False})
                break
            r = look(v, crop, half, Subject(v.scene.log, label), tick_at(v, v.ss), tick_at(v, v.ss + s["d"] * s["speed"]))
            if r:
                key = (not judge(r, bool(shows)), not r["gone"], r["in_frame"])
                if best is None or key > best[0]:
                    best = (key, label, r)
        if best is None:
            found["unchecked"].append(f"shot {k}: {name} (camera {spots[0][0].name} isn't in cameras_used.json)")
            continue
        _, label, r = best
        rec["shows"][str(name)] = {"label": str(label), **r}
        for level, what in judge(r, bool(shows)):
            if shows or not r["gone"]:       # "the ravager is down" is said about a mob that has just gone
                add(found, level, k, (f'"{name}" ' if shows else f'the voice says "{name}", and {label} ') + f"{what} ({spots[0][0].name})")


# ------------------------------------------------------------------ before rendering
def footage(k, s, which, v, found):
    """Does this video last as long as shot k?"""
    where = v.name if which == "main" else f"{which} {v.name}"
    if v.raw < -SLACK:
        first = v.scene.cams.get(v.cam, {}).get("from") if v.scene else None
        add(found, "WARN", k, f"{where}: its start is {-v.raw:.2f} s before the video begins, so the picture runs that much late: "
            + (f'lower the camera\'s "from" by {min(first, math.ceil(-v.raw * 20))} ticks and export it again, or start later' if first else "start later"))
    end, have = v.ss + s["d"] * s["speed"], v.info["video"]
    missing = end - have
    if missing <= SLACK:
        return
    fix, n = [], math.ceil(missing * 20) + 1
    if v.scene:
        to, length = v.scene.cams.get(v.cam, {}).get("to"), v.scene.log.get("length", 0)
        if to is not None and to + n <= length:
            fix.append(f'extend the camera\'s "to" by {n} ticks (to {to + n}) and export it again')
        else:
            fix.append(f'the scene ends there: make its "length"{"" if to is None else " and the camera" + chr(39) + "s " + chr(34) + "to" + chr(34)} {n} ticks longer and record it again')
    if v.ss >= missing:
        fix.append(f"start {missing:.2f} s earlier")
    if not fix:
        fix.append("use a longer clip, or let the next shot start sooner")
    add(found, "FAIL", k, f"{where}: {missing:.2f} s of video missing (the shot needs {v.ss:.2f}-{end:.2f} s, the file ends at {have:.2f} s): " + ", or ".join(fix))


def text(e, found):
    """Text cut off at the frame's edge, or two texts on top of each other."""
    items = [o for o in e["overlays"] + e["graphics"] if o.get("box")]
    for o in items:
        x0, y0, x1, y1 = o["box"]
        out = max(-x0, -y0, x1 - W, y1 - H)
        if out > 4:
            add(found, "WARN" if o["what"] == "image" else "FAIL", shot_at(e, o["t0"]), f'{o["what"]} "{o["text"]}" sticks {out:.0f} px out of the frame')
    pairs = {}
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            t0, t1 = max(a["t0"], b["t0"]), min(a["t1"], b["t1"])
            w, h = (min(a["box"][j + 2], b["box"][j + 2]) - max(a["box"][j], b["box"][j]) for j in (0, 1))
            if t1 - t0 > 0.15 and w > 6 and h > 6:
                key = tuple("caption" if o["what"] == "caption" else id(o) for o in (a, b))       # a graphic over ten captions: one line
                pairs.setdefault(key, []).append((t0, a, b))
    for hits in pairs.values():
        t, a, b = min(hits, key=lambda x: x[0])
        add(found, "WARN", shot_at(e, t), f'{a["what"]} "{a["text"]}" and {b["what"]} "{b["text"]}" cover each other at {t:.1f} s'
            + (f" (and {len(hits) - 1} more times)" if len(hits) > 1 else "") + ': move one ("y") or change its time')


def before(e, video=None):
    """Everything that can be known before rendering. video: a finished one (recordings newer than it aren't judged)."""
    found, words, name = new(), e["words"], e["words_path"].name
    if words:
        over = words[-1]["t1"] - e["voice_len"]
        if over > 0.3:
            add(found, "FAIL", None, f"the last word in {name} ends {over:.2f} s after the voice file does: it belongs to another take. Time the words again (delete {name} and it's made by whisper)")
        elif over > 0.1:
            add(found, "WARN", None, f"the last word in {name} ends {over:.2f} s after the voice file does")
        elif over < -1.5:
            add(found, "WARN", None, f"the voice file goes on for {-over:.1f} s after the last word in {name}: silence at its end, or words of another take")
        if e["words_path"].exists() and e["voice"].stat().st_mtime - e["words_path"].stat().st_mtime > 600:
            add(found, "WARN", None, f"{e['voice'].name} is newer than {name}: if the voice was made again, time the words again")
    for k, s in enumerate(e["shots"], 1):
        said = [w for w in words if s["t"] - 0.05 <= w["t0"] < s["t"] + s["d"] - 0.05]
        rec = {"n": k, "t": round(s["t"], 2), "d": round(s["d"], 2), "src": s["src"] if isinstance(s["src"], str) else s["src"]["file"],
               "said": " ".join(w["w"] for w in said), "shows": {}}
        found["shots"].append(rec)
        if not s["views"] or any(not v.info for v in s["views"].values()):
            found["unchecked"].append(f"shot {k}: {s.get('gone', 'its recording is gone')}")
            continue
        if video and any(v.path.stat().st_mtime > video.stat().st_mtime + 1 for v in s["views"].values()):
            found["unchecked"].append(f"shot {k}: its recording was exported again after this video was made")
            continue
        for which, v in s["views"].items():
            footage(k, s, which, v, found)
            if v.scene is None and which == "main" and not s.get("crop"):
                shape = (v.info["w"] / v.info["h"]) / (W / H)
                if min(shape, 1 / shape) < 0.5:
                    add(found, "WARN", k, f"{v.name} is {v.info['w']}x{v.info['h']}: only the middle {min(shape, 1 / shape) * 100:.0f}% of it is left in a vertical video")
        picture(e, k, s, said, found, rec)
    text(e, found)
    return found


# ------------------------------------------------------------------ after rendering
def frames(path, fps, start=None, length=None, fit=""):
    """The video at a fixed frame rate as small RGB pictures; a hole in the file comes out as repeated frames."""
    cmd = ["ffmpeg", "-v", "error", *(["-ss", f"{start:.3f}", "-t", f"{length:.3f}"] if length else []), "-i", str(path), "-an",
           "-vf", f"{fit}scale={SW}:{SH}:flags=area", "-fps_mode", "cfr", "-r", f"{fps:g}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
        while len(b := p.stdout.read(SW * SH * 3)) == SW * SH * 3:
            yield np.frombuffer(b, np.uint8).reshape(SH, SW, 3)


def change(a, b):
    """How much each of 32 tiles changed from frame a to frame b (0-255)."""
    h = SH // 8 * 8
    return np.abs(a[:h].astype(np.int16) - b[:h]).mean(2).reshape(8, h // 8, 4, SW // 4).mean((1, 3))


STILL, MOVES = 0.02, 0.25     # a tile that changes less stands still (that's the encoder's noise), one that changes more moves


def spans(flags, gap=0):
    """[first, one past last] of the True stretches; up to `gap` False in between (a key frame) don't end one."""
    out = []
    for i in np.flatnonzero(flags):
        if out and i - out[-1][1] <= gap:
            out[-1][1] = int(i) + 1
        else:
            out.append([int(i), int(i) + 1])
    return out


def lost_motion(v, crop, start, length, out):
    """Tiles that move in the recording but stand still in the finished picture. out: change() of its frames there."""
    prev, moves = None, []
    for f in frames(v.path, min(60, v.info["fps"] or 60), start, max(0.2, length), v.fit(crop) + ","):
        if prev is not None:
            moves.append(change(prev, f) > MOVES)
        prev = f
    if not moves:
        return 0
    return int(((np.mean(moves, 0) >= 0.5) & (np.mean(np.array(out) > STILL, 0) < 0.2)).sum())


def after(video, e, found=None, fps=None):
    """The finished file. e: what edit.prepare() gave (None: a video without its edit.json)."""
    found = found or new()
    edit._PROBED.pop(str(video), None)
    info, last = edit.probe(video), len(e["shots"]) if e else None
    v, a = info["video"], info["audio"]
    found["measured"].update(size=[info["w"], info["h"]], fps=round(info["fps"], 2), video_s=v, audio_s=a)
    if v is None:
        add(found, "FAIL", None, "no picture in the file")
        return found
    if (info["w"], info["h"]) != (W, H):
        add(found, "FAIL", None, f"{info['w']}x{info['h']} instead of {W}x{H}")
    if fps and abs(info["fps"] - fps) > 0.1:
        add(found, "FAIL", None, f"{info['fps']:g} fps instead of {fps}")
    elif round(info["fps"]) not in (30, 60):
        add(found, "WARN", None, f"{info['fps']:g} fps (a Short is 60, or 30)")
    if a is None:
        add(found, "FAIL", None, "no sound in the file")
    elif round(abs(v - a), 2) > 0.1:
        add(found, "FAIL" if v < a or v - a > HOLD else "WARN", last, f"the picture is {v:.2f} s long and the sound {a:.2f} s: no {'picture' if v < a else 'sound'} for the last {abs(v - a):.2f} s")
    if e and a and abs(a - e["total"]) > 0.15:
        add(found, "WARN", None, f"the file is {a:.2f} s long and this edit {e['total']:.2f} s: was it made from another voice or edit.json?")
    watch(video, e, found, round(info["fps"]) or 60)
    if a:
        listen(video, e, found)
    return found


def watch(video, e, found, fps):
    """One pass over the picture: held and black stretches, and the stills for the sheet."""
    m = found["measured"]
    n = int(m["video_s"] * fps)
    stills = {}                          # frame number -> which cells of the sheet it fills
    for k, s in enumerate(e["shots"] if e else [{"t": m["video_s"] * j / 6, "d": m["video_s"] / 6} for j in range(6)]):
        for j, u in enumerate((0.12, 0.5, 0.88)):
            stills.setdefault(int((s["t"] + s["d"] * u) * fps), []).append((k, j))
    grab, prev, moved, black = {}, None, [], []
    for i, f in enumerate(frames(video, fps)):
        moved.append(change(prev, f) if prev is not None else np.ones(32))
        black.append(bool((f.max(2) < 8).mean() > 0.85))
        for cell in stills.get(i, []):
            grab[cell] = f.copy()
        prev = f
    found["_grab"] = grab
    if len(moved) < n - fps // 5:
        add(found, "WARN", None, f"only {len(moved)} of {n} frames could be read")
    iris = [(o["t0"], o["t1"]) for o in e["graphics"] if o["what"] == "iris"] if e else []       # black on purpose
    for a, b in spans(black):
        if (b - a) / fps >= 0.05 and not any(a / fps < y and b / fps > x for x, y in iris):
            add(found, "FAIL" if (b - a) / fps >= HOLD else "WARN", shot_at(e, a / fps), f"black picture for {(b - a) / fps:.2f} s at {a / fps:.2f} s")
    # a hole in the file (frames never written) is certain; frames that repeat need a second look at the recording
    pts = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True).stdout.replace(",", " ").split()
    pts = sorted(float(x) for x in pts if x != "N/A")
    m["held"] = [[round(a, 2), round(b - a, 2)] for a, b in zip(pts, pts[1:]) if b - a >= 0.1]
    for t, d in m["held"]:
        add(found, "FAIL" if d >= HOLD else "WARN", shot_at(e, t + 0.05), f"the picture stands still for {d:.2f} s at {t:.2f} s (frames are missing)")
    known = [(t, t + d) for t, d in m["held"]] + iris
    # most tiles still are enough here, so a caption changing over a held picture doesn't hide it
    for a, b in spans([(d <= STILL).mean() >= 0.8 for d in moved], gap=2):
        t, d = (a - 1) / fps, (b - a + 1) / fps
        if d < HOLD or any(t < y and t + d > x for x, y in known):
            continue
        k, what = shot_at(e, t + 0.05), f"the same frame for {d:.2f} s at {t:.2f} s"
        m["held"].append([round(t, 2), round(d, 2)])
        s = e["shots"][k - 1] if e else None
        v = s["views"].get("main") if s else None
        if not v or not v.info:
            add(found, "WARN", k, what + ": a freeze, or a still picture on purpose?")
            continue
        start = v.ss + max(0.0, t - s["t"]) * s["speed"]
        if start > v.info["video"] - 0.1 or ("split" not in s["views"] and lost_motion(v, s.get("crop"), start, d * s["speed"], moved[a:b]) >= 4):
            add(found, "FAIL", k, what + f", while the recording {v.name} moves on or has ended")
        elif (np.mean(np.array(moved[a:b]) > MOVES, 0) >= 0.3).any():
            m["held"].pop()              # a locked camera on a still background, and somebody walking in it
        elif v.scene and d >= 1:         # a short still moment is fine, and an outside clip may stand still (an open menu)
            add(found, "WARN", k, what + f": the recording {v.name} stands still there too")


def listen(video, e, found):
    """Loudness, peak, and silence where someone should be speaking."""
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    lufs, peak = re.findall(r"I:\s+(-?[\d.]+) LUFS", log), re.findall(r"Peak:\s+(-?[\d.]+) dBFS", log)
    if lufs:
        i = found["measured"]["lufs"] = float(lufs[-1])
        if abs(i + 14) > 1.05:
            add(found, "FAIL" if abs(i + 14) > 4 else "WARN", None, f"loudness {i:g} LUFS (should be -14 +/-1)")
    if peak:
        p = found["measured"]["peak_db"] = float(peak[-1])
        if p > -0.5:
            add(found, "WARN", None, f"true peak {p:g} dB: it can crackle on a phone (stay under -1)")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    x = x[:len(x) // 800 * 800].reshape(-1, 800)                            # 50 ms each
    quiet = np.sqrt((x ** 2).mean(1)) < 10 ** (-50 / 20)
    t0, t1 = (e["words"][0]["t0"], e["words"][-1]["t1"]) if e and e["words"] else (0.0, len(x) * 0.05 - 0.5)
    for a, b in spans(quiet):
        a, b = max(a * 0.05, t0), min(b * 0.05, t1)
        if b - a >= 0.7:
            add(found, "FAIL" if b - a >= 1.5 else "WARN", shot_at(e, a), f"silence for {b - a:.1f} s in the middle of the speech, at {a:.1f} s")


# ------------------------------------------------------------------ the report
COLOR = {"PASS": (255, 255, 255), "WARN": (255, 170, 40), "FAIL": (255, 60, 60)}


def sheet(out, found):
    """<out>_qc.jpg: 3 frames per shot, with its number, time, words and verdict above them."""
    from PIL import Image, ImageDraw
    grab = found.pop("_grab", None)
    if not grab:
        return None
    small, bold, head, gap = edit.plain_font(17), edit.plain_font(22), 96, 12
    shots = found["shots"] or [None] * 6                                     # without an edit.json: 18 frames, evenly spaced
    im = Image.new("RGB", (6 * SW + gap, (len(shots) + 1) // 2 * (SH + head)), (24, 24, 24))
    d = ImageDraw.Draw(im)

    def line(x, y, s, font, fill):
        if d.textlength(s, font=font) > 3 * SW - 16:
            while d.textlength(s + "...", font=font) > 3 * SW - 16:
                s = s[:-1]
            s += "..."
        d.text((x + 8, y), s, font=font, fill=fill)
    for i, s in enumerate(shots):
        x, y, v = i % 2 * (3 * SW + gap), i // 2 * (SH + head), verdict(found, i + 1) if s else "PASS"
        if s:
            line(x, y + 8, f"{s['n']}   {s['t']:.2f}-{s['t'] + s['d']:.2f} s   {s['src']}   {v}", bold, COLOR[v])
            line(x, y + 40, s["said"], small, (210, 210, 210))
            line(x, y + 66, "; ".join(p["what"] for p in found["problems"] if p["shot"] == s["n"]), small, COLOR[v])
        else:
            line(x, y + 8, f"{found['measured']['video_s'] * i / 6:.2f} s", bold, COLOR[v])
        for j in range(3):
            if (i, j) in grab:
                im.paste(Image.fromarray(grab[(i, j)]), (x + j * SW, y + head))
            else:                        # the picture ended before this moment
                d.text((x + j * SW + 60, y + head + 200), "no picture", font=bold, fill=COLOR["FAIL"])
        if v != "PASS":
            d.rectangle((x, y + 1, x + 3 * SW - 1, y + head + SH - 2), outline=COLOR[v], width=5)
    path = out.with_name(out.stem + "_qc.jpg")
    im.save(path, quality=86)
    return path


def report(out, found, tail=""):
    """Write <out>_qc.json and the sheet, print the problems and the one line that counts."""
    out, m, v = Path(out), found["measured"], verdict(found)
    for s in found["shots"]:
        s["verdict"] = verdict(found, s["n"])
    path = sheet(out, found)
    out.with_name(out.stem + "_qc.json").write_text(
        json.dumps({"video": out.name, "verdict": v, "rendered": bool(m), **found}, indent=1, ensure_ascii=False), encoding="utf-8")
    for p in sorted(found["problems"], key=lambda p: (p["level"] != "FAIL", p["shot"] or 0)):
        print(f"  {p['level']} " + (f"shot {p['shot']}: " if p["shot"] else "") + p["what"])
    for u in found["unchecked"]:
        print("  not checked: " + u)
    parts = [f"{n} {l}" for l in ("FAIL", "WARN") if (n := sum(p["level"] == l for p in found["problems"]))]
    parts += [f"{len(found['shots'])} shots"] if found["shots"] else []
    parts += [f"{m['video_s']:.2f} s", f"{m.get('lufs', '?')} LUFS"] if m.get("video_s") else []
    parts += [f"{len(found['unchecked'])} not checked"] if found["unchecked"] else []
    print(f"QC {v} {out}: " + ", ".join(parts) + (f"; sheet: {path}" if path else "") + (f"; {tail}" if tail else ""))


def main():
    import shutil
    import tempfile
    args = sys.argv[1:]
    if not 1 <= len(args) <= 2 or args[0].startswith("-"):
        sys.exit(__doc__)
    video = Path(args[0]).resolve()
    cfg = Path(args[1]).resolve() if len(args) == 2 else video.parent / "edit.json"
    if not video.exists() or (len(args) == 2 and not cfg.exists()):
        sys.exit(f"no file {cfg if video.exists() else video}")
    e, found = None, None
    if cfg.exists():
        tmp = tempfile.mkdtemp(prefix="qc-")
        try:
            e = edit.prepare(json.load(open(cfg, encoding="utf-8")), cfg.parent, tmp, strict=False)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        found = before(e, video)
    else:
        print("no edit.json next to the video: only the file itself is checked")
    found = after(video, e, found)
    report(video, found)
    sys.exit(1 if verdict(found) == "FAIL" else 0)


if __name__ == "__main__":
    main()
