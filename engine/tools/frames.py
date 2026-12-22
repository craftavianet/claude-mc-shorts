#!/usr/bin/env python3
"""Pull still frames out of the exported camera MP4s at the moments the log names.

Usage: python3 tools/frames.py out/<scene>
Writes out/<scene>/frames/<camera>_t<tick>_<event>.png for t = 0, every event, and the end.
Where a moment sits in a video is worked out as the editor does it (edit.Scene.seconds), so a camera with its own
"from" and "to" gets the right stills, and none for moments outside its video.
"""
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import edit

out = sys.argv[1]
log = json.load(open(os.path.join(out, "log.json"), encoding="utf-8"))
scene = edit.Scene(Path(out).resolve())
moments = []
for e in log["events"]:
    if e["name"].endswith(".appear"):
        continue
    moments.append((e["rec"], e["t"], e["name"]))
if len(moments) > 150:   # a rig logs every block's in/landed/gone (1,000+ moments): one still per tick is plenty
    by_rec = {}
    for rec, t, name in moments:
        by_rec.setdefault(rec, (rec, t, name))
    moments = sorted(by_rec.values())
os.makedirs(os.path.join(out, "frames"), exist_ok=True)
for mp4 in sorted(glob.glob(os.path.join(out, "*.mp4"))):
    cam = os.path.basename(mp4)[:-4]
    length = edit.probe(mp4)["video"]
    if length is None:
        print(f"{mp4}: no picture in it, skipped")
        continue
    for rec, t, name in moments:
        sec = (rec - scene.video_start(cam)) / 20 + 0.1
        if sec < 0 or sec > length + 0.05:
            continue
        sec = min(sec, length - 0.02)
        png = os.path.join(out, "frames", f"{cam}_t{t:03d}_{name.replace('#', '')}.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{sec:.3f}", "-i", mp4, "-frames:v", "1",
                        "-vf", "scale=540:-1", png], check=False)
        print(png, f"({sec:.2f} s)")
