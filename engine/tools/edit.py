#!/usr/bin/env python3
"""The editor: voice + recorded scenes -> a finished vertical Short (1080x1920, 60 fps, -14 LUFS; EDIT_FPS=30 for 30).

  python3 tools/edit.py edit.json            -> the Short, plus <out>_qc.jpg (3 labelled frames per shot) and <out>_qc.json
  python3 tools/edit.py edit.json --no-check -> the same without the final check (then <out>_cuts.png: a frame per cut)

tools/qc.py checks the edit twice: before rendering (enough recorded video for every shot, the named things really in
the picture, text that fits) and after it (size, length, held or black picture, loudness). A FAIL ends with exit code 1;
one found before rendering stops there, so a bad shot costs nothing.

Everything is timed on the voice. Each shot starts on a word of the script (a phrase you quote), shows the recorded
moment you name, and lasts until the next shot starts, so every cut lands on the words and the picture always matches
what's being said.

edit.json:
{
  "voice": "voice.wav",                       // your recorded or generated narration
  "script": "script.txt",                     // optional: fixes the spelling of the word timings
  "words": "words.json",                      // optional: [{"w", "t0", "t1"}]; made with whisper.cpp if missing
  "out": "short.mp4",
  "scenes": "../out",                         // where scene.py put the recordings (default: out/ next to tools/)
  "shots": [
    {"at": 0, "src": "scene1/hook", "start": 8},
    {"at": "the fuse starts", "src": "scene1/pov", "start": "creeper#1.swell_start-0.3", "band": "scene1/pov"},
    {"at": "level ten", "src": "scene2/orbit", "start": "xpLevel@big_orb-1.0", "whip": true, "speed": 0.5}
  ],
  "captions": {"style": "minecraft", "keywords": {"creeper": "g", "boom": "r"}, "y": 1150, "max_words": 3},
  "sounds": [{"at": "level ten", "sound": "levelup", "vol": 0.8}, {"at": 12.4, "sound": "pop"}],
  "game_audio_db": -14,
  "lang": "tr",                               // language of the voice: capitals (i -> İ) and whisper; default tr, "en" for English
  "music": {"file": "track.mp3", "vol": 0.16},// optional: looped under the voice, ducks while someone speaks, fades out
  "banner": {"text": "play.example.net", "color": "y", "size": 6, "y": 110}   // optional: one line on screen the whole time; or "image": "x.png"
}
Shot fields:
  at      where it starts: 0, a phrase from the script ("the fuse starts"; add "#2" for its second time), or seconds
  src     "<scene>/<camera>": a camera video scene.py exported; or {"file": "clip.mp4"}: any video from outside (path
          relative to edit.json, any size: it's scaled and cropped to fill 1080x1920; no sound track = silence)
  start   what the first frame shows: a scene tick, a logged event ("big_orb", "creeper#1.swell_start"), plus or
          minus seconds ("big_orb-0.3"), or "<column>@<event>" = the first tick after the event where that log
          column changes ("xpLevel@big_orb": the moment the level number changes). For a "file": seconds into the clip
  shows   ["zoglin#1", "player", ...]: what the viewer must see in this shot, by its label in log.json (a bare type,
          "zoglin", = any of them). The check fails when it isn't really in the picture; [] = nothing to check.
          Without "shows" the mob names spoken during the shot are looked for, and only warn
  crop    "menu": the middle of a 1620-wide pov export (an open chest or inventory). Without it such an export shows
          its lower middle, where the hotbar is
  speed   0.5 = half-speed slow motion: export that camera at "fps": 120 (60 / speed). With fewer frames the missing
          ones are blended in, which is smooth but softer
  band    "<scene>/<pov camera>": the real HUD (hearts, XP bar, hotbar) from a first-person export, doubled in size
          along the bottom, at the same moment; or {"src": ..., "start": ...} for another moment or a 1620x2880 "file"
  whip    a fast blurred whip into this shot, with a whoosh (use at a new place or section, about 3 per Short)
  burst   a white pixel burst over the cut into this shot, with a pop (a punchy reveal; use it once or twice)
  grade   an extra ffmpeg filter for this shot (e.g. "eq=gamma=1.2"); experimental: not used in a test edit yet
  shake   [seconds into the shot, ...]: an impact shake that dies away
  punch   [seconds into the shot, ...]: a quick zoom punch-in that eases back
  split   {"src": "<scene>/<camera>" or {"file": ...}, "start": ...}: two views side by side (the middle half of each)
Captions: "y" is the top of the caption line (default 1150, just above the HUD band, which starts at 1310). "minecraft" (the game's own font, from your installed game) or "plain"; key words in colour:
  w white, y yellow, a aqua, r red, g green, p purple, o orange.
Graphics ("graphics": [...]), drawn in the game's own font, each with "at" and "until" (a phrase) or "dur" (seconds):
  {"kind": "text", "text": "25x", "color": "y", "size": 12, "x": 540, "y": 700}   big text that pops in and out
  {"kind": "death_screen", "score": 0}       the death screen; the cursor clicks Respawn (with the real click sound)
  {"kind": "chat", "text": "<Friend> bro"}   a chat line
  {"kind": "iris", "x": 540, "y": 760, "radius": 260}   a spyglass iris closing on a point, then opening
  {"kind": "flash", "dur": 0.2}              a white flash on an impact
  {"kind": "image", "file": "logo.png", "x": 540, "y": 700, "width": 420}   a picture that pops in and out
  {"kind": "card", "lines": ["PLAY NOW", "play.example.net", "Java + Bedrock"], "y": 760, "image": "logo.png"}
                                             a closing card: up to 3 lines on a see-through panel, the 2nd the big one
                                             (a line can be {"text", "color", "size"}); stays to the end without dur/until
  Text wider than the frame is made smaller, one whole step at a time, with a note.
Sounds: whoosh, pop, click, levelup, orb, hit, explode, a file path, or any sound of your installed game, by its file
("mob/ravager/roar1") or event ("entity.ravager.roar"). An unknown name stops with the nearest ones. Music is left out.
"""
import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1080, 1920, int(os.environ.get("EDIT_FPS", "60"))
CUT_LEAD = 0.08        # a cut lands just before its word
CAP_LEAD = 0.15        # captions lead their first word a little (exactly on the onset they read as late)
COL = {"w": (255, 255, 255), "y": (255, 222, 40), "a": (64, 230, 240), "r": (255, 72, 72), "g": (90, 230, 90),
       "p": (200, 110, 255), "o": (255, 160, 40)}


FFMPEG = ["ffmpeg", "-v", "error", "-y", "-filter_threads", "4", "-filter_complex_threads", "8"]
MAIN_DECODER = ["-threads:v", "4"]
NVENC = ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr", "-cq", "15", "-b:v", "0"]
X264 = ["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-threads:v", "12"]


def run(cmd):
    subprocess.run(cmd, check=True)


def encode_batch(jobs, encoder, cwd=None):
    """Use one encoder for all shots in a concat, even if the GPU becomes unavailable."""
    for inputs, output in jobs:
        cmd = [*FFMPEG, *inputs, *encoder, "-pix_fmt", "yuv420p", *output]
        result = subprocess.run(cmd, cwd=cwd, stderr=subprocess.PIPE)
        if result.returncode:
            error = result.stderr.decode(errors="replace")
            if encoder == NVENC and re.search(r"nvenc|nvcuda|libcuda|cuda_error", error, re.I):
                print(f"{error.strip()}\nNVENC unavailable, retrying with limited CPU encoding.", file=sys.stderr)
                return encode_batch(jobs, X264, cwd)
            print(error, file=sys.stderr)
            result.check_returncode()
    return encoder


def composite(joined, layers, tmp, encoder):
    """Stack effects in their original order and encode the complete video only once."""
    if not layers:
        return joined
    inputs = [*MAIN_DECODER, "-i", str(joined)]
    filters = []
    last = "0:v"
    for i, (path, offset, options) in enumerate(layers, 1):
        if offset is not None:
            inputs += ["-itsoffset", f"{offset:.3f}"]
        # Limit per-layer decoder buffers. Short relative names keep Windows commands small.
        inputs += ["-threads:v", "1", "-i", str(path.relative_to(tmp))]
        filters.append(f"[{last}][{i}:v]overlay={options}[v{i}]")
        last = f"v{i}"
    graph = Path(tmp) / "layers.txt"
    graph.write_text(";".join(filters), encoding="utf-8")
    inputs += ["-/filter_complex", str(graph), "-map", f"[{last}]", "-map", "0:a?"]
    out = Path(tmp) / "composite.mp4"
    encode_batch([(inputs, ["-c:a", "copy", str(out)])], encoder, cwd=tmp)
    return out


def dur(f):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]).decode())


_PROBED = {}


def probe(f):
    """Size, frame rate, video and audio length of a file, read once: {"w", "h", "fps", "video", "audio"} (None = none)."""
    f = str(f)
    if f not in _PROBED:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate,duration:"
                            "stream_side_data=rotation:format=duration", "-of", "json", f], capture_output=True)
        d = json.loads(r.stdout or b"{}")
        out = {"w": 0, "h": 0, "fps": 0.0, "video": None, "audio": None}
        for s in d.get("streams", []):
            n = float(s.get("duration") or d["format"].get("duration") or 0)
            if s["codec_type"] == "video" and out["video"] is None:
                a, b = s["r_frame_rate"].split("/")
                out.update(w=s["width"], h=s["height"], fps=float(a) / float(b or 1) if float(b) else 0.0, video=n)
                if any(abs(int(x.get("rotation", 0))) % 180 == 90 for x in s.get("side_data_list", [])):   # a phone clip
                    out.update(w=s["height"], h=s["width"])
            elif s["codec_type"] == "audio" and out["audio"] is None:
                out["audio"] = n
        _PROBED[f] = out
    return _PROBED[f]


def norm(s):
    # Turkish-aware: keep letters like ç ğ ı ö ş ü (the original kept only a-z)
    s = s.replace("İ", "i").replace("I", "ı").lower()
    return re.sub(r"[^\w]|_", "", s)


LANG = os.environ.get("EDIT_LANG")


def lang():
    return LANG or "tr"


def tr_upper(s):
    if lang() != "tr":
        return s.upper()
    return s.replace("i", "İ").replace("ı", "I").upper()


# ------------------------------------------------------------------ game assets (from the user's own game, never shipped)
GRADLE = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")   # where the dev game's files are
# the normal Minecraft launcher's folder, a second place to look: macOS ~/Library/Application Support/minecraft,
# Windows %APPDATA%\.minecraft
def launcher_dir(windows=os.name == "nt", env=os.environ):
    if windows:
        return Path(env.get("APPDATA") or Path.home() / "AppData" / "Roaming") / ".minecraft"
    return Path.home() / "Library/Application Support/minecraft"


LAUNCHER = launcher_dir()


def game_jar():
    mc = [l.split("=", 1)[1].strip() for l in open(ROOT / "gradle.properties", encoding="utf-8") if l.startswith("minecraft_version")][0]
    for p in (GRADLE / f"caches/fabric-loom/{mc}/minecraft-client.jar",
              LAUNCHER / f"versions/{mc}/{mc}.jar"):
        if p.exists():
            return p
    return None


_SOUNDS = None


def sound_index():
    """Every sound of the installed game: {name: file}, by file ("mob/ravager/roar1") and by the game's own event name
    ("entity.ravager.roar": its first file). Empty when the game's assets aren't on this computer."""
    global _SOUNDS
    if _SOUNDS is None:
        _SOUNDS = {}
        for base in (GRADLE / "caches/fabric-loom/assets", LAUNCHER / "assets"):
            for idx in sorted(base.glob("indexes/*.json"), key=os.path.getmtime, reverse=True):
                objs = json.load(open(idx, encoding="utf-8")).get("objects", {})

                def path(key):
                    return base / "objects" / objs[key]["hash"][:2] / objs[key]["hash"]
                for k in objs:
                    if k.startswith("minecraft/sounds/") and k.endswith(".ogg"):
                        _SOUNDS.setdefault(k[17:-4], path(k))
                events = path("minecraft/sounds.json") if "minecraft/sounds.json" in objs else None
                if events and events.exists():
                    for ev, d in json.load(open(events, encoding="utf-8")).items():
                        first = next((x if isinstance(x, str) else x["name"] for x in d.get("sounds", [])
                                      if isinstance(x, str) or x.get("type") != "event"), None)
                        if first and first.split(":")[-1] in _SOUNDS:
                            _SOUNDS.setdefault(ev, _SOUNDS[first.split(":")[-1]])
    return _SOUNDS


def game_sound(name, tmp):
    """A vanilla sound (e.g. 'random/levelup') from the game's downloaded assets, as wav; None if not found."""
    f = sound_index().get(name)
    if not f or not f.exists():
        return None
    out = Path(tmp) / (name.replace("/", "_") + ".wav")
    run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-ac", "2", "-ar", "48000", str(out)])
    return out


NAMED = {"whoosh": None, "pop": None, "click": "random/click", "levelup": "random/levelup", "orb": "random/orb",
         "hit": "damage/hit1", "explode": "random/explode1"}      # whoosh and pop are made here, the rest is the game's


def find_sound(name, here, tmp):
    """The wav for a "sounds" entry: one of NAMED, a file, or any sound of the game. A wrong name stops the edit with
    the nearest ones (a skipped sound is easy to miss)."""
    if name in NAMED:
        src = game_sound(NAMED[name], tmp) if NAMED[name] else name
        if src is None:
            print(f"note: sound {name} not found (start the game once, it downloads them), skipped")
        return src
    if (here / name).is_file():
        return here / name
    want = re.sub(r"^(mc|minecraft):", "", name)
    if re.match(r"(music|records|music_disc)[./]", want):
        sys.exit(f'sound "{name}" is the game\'s music: it gets videos claimed. For music use "music" with a track you may use')
    src = game_sound(want, tmp)
    if src:
        return src
    known = [k for k in sound_index() if not re.match(r"(music|records|music_disc)[./]", k)]
    if not known:
        sys.exit(f'sound "{name}": no such file, and the game\'s own sounds aren\'t on this computer (start the game once)')
    tail = [t for t in re.split(r"[/.]", want.lower()) if len(t) > 2]
    near = difflib.get_close_matches(want, known, 5, 0.6)
    near += sorted((k for k in known if k not in near and tail and all(t in k for t in tail[-2:])), key=len)[:5]
    sys.exit(f'no sound called "{name}"' + (f'. Near it: {", ".join(near)}' if near else "") + f' (or use one of {", ".join(NAMED)}, or a file)')


_FONT = None


def font_glyph(ch):
    """A glyph from the game's own bitmap font providers (ascii, accented, nonlatin_european), so Turkish letters
    draw too. Returns (RGBA image cropped to its width, y offset from the ascii top line)."""
    global _FONT
    from PIL import Image
    import io
    if _FONT is None:
        _FONT = {}
        with zipfile.ZipFile(game_jar()) as z:
            provs = json.loads(z.read("assets/minecraft/font/include/default.json"))["providers"]
            for p in provs:
                if p.get("type") != "bitmap":
                    continue
                f = p["file"].split(":", 1)[-1]
                img = Image.open(io.BytesIO(z.read("assets/minecraft/textures/" + f))).convert("RGBA")
                rows = p["chars"]
                cw, chh = img.width // len(rows[0]), img.height // len(rows)
                h, asc = p.get("height", 8), p["ascent"]
                for r, row in enumerate(rows):
                    for c, cc in enumerate(row):
                        if cc in _FONT or cc == "\u0000":
                            continue
                        _FONT[cc] = (img, (c * cw, r * chh, c * cw + cw, r * chh + chh), h, asc)
    if ch not in _FONT:
        ch = "?"
    img, box, h, asc = _FONT[ch]
    g = img.crop(box)
    if g.height != h:
        g = g.resize((max(1, round(g.width * h / g.height)), h), Image.NEAREST)
    cols = [i for i in range(g.width) if any(g.getpixel((i, j))[3] > 0 for j in range(g.height))]
    g = g.crop((0, 0, (max(cols) + 1) if cols else 3, g.height))
    return g, 7 - asc


def font_sheet():
    jar = game_jar()
    if not jar:
        return None
    from PIL import Image
    import io
    with zipfile.ZipFile(jar) as z:
        return Image.open(io.BytesIO(z.read("assets/minecraft/textures/font/ascii.png"))).convert("RGBA")


# ------------------------------------------------------------------ word timings
def whisper_words(voice, tmp):
    # the .en model only hears English; any other language needs the multilingual one
    model = Path(os.environ.get("SCENE_WHISPER_MODEL", ROOT / "models" / ("ggml-base.en.bin" if lang() == "en" else "ggml-base.bin")))
    cli = shutil.which("whisper-cli") or next((str(p) for p in [ROOT / "whisper" / "Release" / "whisper-cli.exe"] if p.exists()), None)
    if not model.exists() or not cli:
        if os.name == "nt":   # Windows: setup --whisper fetches whisper.cpp's Windows build into whisper/
            sys.exit('no word timings: give "words", or run `python tools/scene.py setup --whisper`')
        sys.exit('no word timings: give "words", or install whisper.cpp (brew install whisper-cpp) and run '
                 "`python3 tools/scene.py setup --whisper`")
    w16, base = Path(tmp) / "a16.wav", Path(tmp) / "wh"
    run(["ffmpeg", "-v", "error", "-y", "-i", str(voice), "-ar", "16000", "-ac", "1", str(w16)])
    subprocess.run([cli, "-m", str(model), "-f", str(w16), "-ml", "1", "-oj", "-of", str(base), "-l", lang(), "-np"],
                   capture_output=True, check=True)
    out = []
    for s in json.load(open(str(base) + ".json", encoding="utf-8"))["transcription"]:
        raw = s["text"]
        if not raw.strip() or raw.strip().startswith("["):
            continue
        t0, t1 = s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000
        if raw.startswith(" ") or not out:
            out.append({"w": raw.strip(), "t0": t0, "t1": t1})
        else:
            out[-1]["w"] += raw.strip()
            out[-1]["t1"] = max(out[-1]["t1"], t1)
    return out


def fix_spelling(words, script):
    """Give the timed words the script's spelling ("10" -> "ten", "Gasts" -> "Ghasts"), keeping the times."""
    toks = script.split()
    a, b = [norm(w["w"]) for w in words], [norm(t) for t in toks]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    out = []
    for op, i0, i1, j0, j1 in sm.get_opcodes():
        if op == "equal" or (i1 - i0) == (j1 - j0):
            for k in range(i1 - i0):
                out.append({**words[i0 + k], "w": toks[j0 + k]})
        elif j1 > j0 and i1 > i0:      # a different split: spread the script words over the whisper span
            t0, t1 = words[i0]["t0"], words[i1 - 1]["t1"]
            for k in range(j1 - j0):
                out.append({"w": toks[j0 + k], "t0": t0 + (t1 - t0) * k / (j1 - j0), "t1": t0 + (t1 - t0) * (k + 1) / (j1 - j0)})
        elif j1 > j0:                  # script words whisper missed: squeeze in at the previous word's end
            t = out[-1]["t1"] if out else 0.0
            for k in range(j1 - j0):
                out.append({"w": toks[j0 + k], "t0": t, "t1": t})
    return out


def phrase_time(words, phrase):
    """Start time of a quoted phrase ("the fuse starts", "level ten#2" = its second time)."""
    n = 1
    if "#" in phrase:
        phrase, n = phrase.rsplit("#", 1)
        n = int(n)
    want = [norm(x) for x in phrase.split() if norm(x)]
    seen = 0
    for i in range(len(words) - len(want) + 1):
        if [norm(words[i + k]["w"]) for k in range(len(want))] == want:
            seen += 1
            if seen == n:
                return words[i]["t0"]
    sys.exit(f'phrase not found in the voice: "{phrase}"' + (f" (time {n})" if n > 1 else ""))


# ------------------------------------------------------------------ finding moments in the recordings
class Scene:
    def __init__(self, folder):
        self.dir = folder
        self.log = json.load(open(folder / "log.json", encoding="utf-8"))
        plan = folder / "plan.json"
        self.plan = json.load(open(plan, encoding="utf-8")) if plan.exists() else find_plan(folder.name)
        used = folder / "cameras_used.json"
        self.cams = {c["name"]: c for c in (json.load(open(used, encoding="utf-8")) if used.exists() else self.plan.get("cameras", []))}
        self.rows = self.log["player"]["rows"]
        self.cols = self.log["player"]["columns"]

    def rec_at(self, anchor):
        """Replay tick for a start anchor, plus an offset in seconds."""
        off = 0.0
        if isinstance(anchor, (int, float)):
            return next((r[1] for r in self.rows if r[0] >= anchor), self.rows[-1][1]), 0.0
        m = re.match(r"^(.*?)([+-][\d.]+)?$", anchor)
        name, off = m.group(1), float(m.group(2) or 0)
        col = None
        if "@" in name:
            col, name = name.split("@", 1)
        ev = next((e for e in self.log["events"] if e["name"] == name), None)
        if ev is None:
            sys.exit(f'event "{name}" not in {self.dir.name}/log.json (logged: {", ".join(sorted({e["name"] for e in self.log["events"]}))})')
        rec = ev["rec"]
        if col:
            if col not in self.cols:
                sys.exit(f'"{col}" isn\'t a log column (columns: {", ".join(self.cols)})')
            c = self.cols.index(col)
            after = [r for r in self.rows if r[0] >= ev["t"]]
            rec = next((b[1] for a, b in zip(after, after[1:]) if b[c] != a[c]), rec)
        return rec, off

    def video_start(self, cam):
        """Replay tick of the first frame of this camera's video."""
        c = self.cams.get(cam, {})
        if "from" in c:
            f = c["from"]
            first = self.rows[0]
            return next((r[1] for r in self.rows if r[0] == f), first[1] - (first[0] - f))
        return max(0, self.log["lead"] - 10)

    def seconds(self, cam, anchor):
        rec, off = self.rec_at(anchor)
        return (rec - self.video_start(cam)) / 20 + 0.1 + off


def find_plan(name):
    for p in glob.glob(str(ROOT / "plans" / "**" / "*.json"), recursive=True):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if isinstance(d, dict) and d.get("name") == name:
            return d
    return {}


# ------------------------------------------------------------------ captions
def mc_caption(sheet, words, scale):
    from PIL import Image, ImageFilter

    TOP = 3                                   # room above the ascii line for accents (İ Ğ Ş Ç Ö Ü)

    def glyph(ch):
        g, oy = font_glyph(ch)
        return g, oy + TOP
    gs = []
    for i, (w, c) in enumerate(words):
        if i:
            gs.append((None, None))
        for ch in w:
            gs.append((glyph(ch), COL.get(c, COL["w"])))
    img = Image.new("RGBA", (sum((g[0].width + 1) if g else 4 for g, _ in gs) + 1, 9 + TOP + 2))
    for layer in (0, 1):                     # the game's own drop shadow, then the letters
        x = 0
        for g, c in gs:
            if g is None:
                x += 4
                continue
            g, oy = g
            col = tuple(v // 4 for v in c) if layer == 0 else c
            img.paste(Image.new("RGBA", g.size, (*col, 255)), (x + 1 - layer, oy + 1 - layer), g)
            x += g.width + 1
    out = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    soft = 3
    halo = Image.new("RGBA", (out.width + 4 * soft, out.height + 4 * soft))
    halo.paste(Image.new("RGBA", out.size, (0, 0, 0, 180)), (2 * soft, 2 * soft), out.split()[3])
    halo = halo.filter(ImageFilter.GaussianBlur(soft))
    halo.alpha_composite(out, (2 * soft, 2 * soft))
    return halo


def plain_font(size):
    from PIL import ImageFont
    fonts = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
             str(Path(os.environ.get("WINDIR") or "C:/Windows") / "Fonts" / "arialbd.ttf")]
    return next((ImageFont.truetype(p, size) for p in fonts if os.path.exists(p)), ImageFont.load_default(size))


def plain_caption(words, font_size=78):
    from PIL import Image, ImageDraw
    f = plain_font(font_size)
    text = " ".join(w for w, _ in words)
    d0 = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bw = int(d0.textlength(text, font=f)) + 40
    img = Image.new("RGBA", (bw, font_size + 40))
    d = ImageDraw.Draw(img)
    x = 20
    for i, (w, c) in enumerate(words):
        d.text((x, 10), w, font=f, fill=(*COL.get(c, COL["w"]), 255), stroke_width=7, stroke_fill=(0, 0, 0, 255))
        x += int(d.textlength(w + " ", font=f))
    return img


HALO = 12              # mc_caption's soft shadow around the letters (6 px a side): it may leave the frame, letters may not


def fit_text(sheet, words, size, limit):
    """The text at this size, or at the largest smaller whole step that fits (half a step would blur the pixel font)."""
    im = mc_caption(sheet, words, size)
    while im.width - HALO > limit and size > 2:
        size -= 1
        im = mc_caption(sheet, words, size)
    return im, size


def shrunk(what, want, got):
    """The note about a text fit_text() had to make smaller (an empty list when it fitted)."""
    return [] if got == want else [f"{what} is too wide at size {want}, drawn at {got}" + (": hard to read on a phone, shorten it" if got < 4 else "")]


# ------------------------------------------------------------------ graphics
def write_overlay(mov, frames):
    """Stream RGBA frames into a lossless alpha movie, without a PNG round trip."""
    cmd = [*FFMPEG, "-f", "rawvideo", "-pixel_format", "rgba", "-video_size", f"{W}x{H}",
           "-framerate", str(FPS), "-i", "pipe:0", "-c:v", "qtrle", "-pix_fmt", "argb", str(mov)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for frame in frames:
            proc.stdin.write(frame.tobytes())
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd)
    return mov


def burst_frames(frames=10):
    """A white blocky burst (big square pixels flying out from the middle and fading) as a see-through video, laid
    over a cut: the punchy reveal the best Minecraft explainers use."""
    import math
    import random
    from PIL import Image
    rnd, B = random.Random(1), 60
    cx, cy = W / 2, H / 2
    cells = [(x, y) for x in range(0, W, B) for y in range(0, H, B)]
    keep = {c: rnd.random() for c in cells}
    for f in range(frames):
        u = f / (frames - 1)
        r_out, alpha = 160 + 1100 * u ** 0.7, int(255 * (1 - u) ** 0.9)
        r_in = r_out * (0.1 + 0.8 * u)
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for (x, y) in cells:
            d = math.hypot(x + B / 2 - cx, y + B / 2 - cy)
            if r_in <= d <= r_out and keep[(x, y)] < 0.9 - 0.5 * u:
                im.paste((255, 255, 255, alpha), (x, y, min(W, x + B), min(H, y + B)))
        yield im


def ease_out_back(u, k=1.9):
    u = min(1.0, max(0.0, u))
    return 1 + (k + 1) * (u - 1) ** 3 + k * (u - 1) ** 2


def mc_line(sheet, words, scale):
    """Words [(text, colour)] in the game font at an integer scale, with its drop shadow (no halo)."""
    from PIL import Image
    im = mc_caption(sheet, words, 1)
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST)


def button(sheet, label, w, hover, pressed):
    from PIL import Image, ImageDraw
    h = 80
    im = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((4, 4, w - 5, h - 5), fill=(90, 90, 90, 255) if pressed else (120, 120, 120, 255))
    d.rectangle((4, 4, w - 5, 9), fill=(170, 170, 170, 255))
    d.rectangle((4, h - 10, w - 5, h - 5), fill=(70, 70, 70, 255))
    if hover:
        d.rectangle((0, 0, w - 1, h - 1), outline=(255, 255, 255, 255), width=4)
    t = mc_caption(sheet, [(label, "w")], 4)
    im.alpha_composite(t, ((w - t.width) // 2, (h - t.height) // 2 + 2))
    return im


POINTER = ["X..........", "XX.........", "XWX........", "XWWX.......", "XWWWX......", "XWWWWX.....", "XWWWWWX....", "XWWWWWWX...",
           "XWWWWWWWX..", "XWWWWWWWWX.", "XWWWWWXXXXX", "XWWXWWX....", "XWX.XWWX...", "XX..XWWX...", "X....XWWX..", ".....XWWX..", "......XX..."]


def pointer():
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (11 * 6, 17 * 6))
    d = ImageDraw.Draw(im)
    for y, row in enumerate(POINTER):
        for x, ch in enumerate(row):
            if ch != ".":
                d.rectangle((x * 6, y * 6, x * 6 + 5, y * 6 + 5), fill=(0, 0, 0, 255) if ch == "X" else (255, 255, 255, 255))
    return im


CARD_LINES = [("w", 7), ("y", 11), ("w", 5)]      # colour and size of a card's lines: what, the address, the small print


def card_image(g, sheet, here):
    """The closing card: an optional picture and up to 3 lines, centred on a see-through black panel."""
    from PIL import Image, ImageDraw
    lines = g.get("lines") or []
    if not 1 <= len(lines) <= 3:
        sys.exit('a "card" takes 1 to 3 "lines"')
    rows, notes, gap, pad = [], [], 18, 44
    if g.get("image"):
        rows.append(picture(here / g["image"], int(g.get("image_width", 300))))
    for l, (col, size) in zip(lines, CARD_LINES if len(lines) > 1 else CARD_LINES[1:]):
        l = l if isinstance(l, dict) else {"text": l}
        want = int(l.get("size", size))
        im, got = fit_text(sheet, [(str(l["text"]), l.get("color", col))], want, W - 80 - 2 * pad)
        notes += shrunk(f'card line "{l["text"]}"', want, got)
        rows.append(im)
    w, h = max(r.width for r in rows) + 2 * pad, sum(r.height for r in rows) + gap * (len(rows) - 1) + 2 * pad
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((0, 0, w - 1, h - 1), fill=(0, 0, 0, int(255 * float(g.get("opacity", 0.6)))), outline=(255, 255, 255, 110), width=4)
    y = pad
    for r in rows:
        im.alpha_composite(r, ((w - r.width) // 2, y))
        y += r.height + gap
    return im, notes


def picture(path, width):
    from PIL import Image
    if not path.exists():
        sys.exit(f"image not found: {path}")
    im = Image.open(path).convert("RGBA")
    # small pixel art (an item texture) stays sharp, anything else is scaled smoothly
    return im.resize((width, max(1, round(im.height * width / im.width))), Image.NEAREST if width >= 4 * im.width else Image.LANCZOS)


def graphic_art(g, sheet, here):
    """The still picture of a graphic and where its middle goes: (image, (x, y), notes); (None, None, []) for effects."""
    from PIL import Image
    kind = g.get("kind", "text")
    if kind == "text":
        x, y, size = g.get("x", W // 2), g.get("y", 700), int(g.get("size", 12))
        img, got = fit_text(sheet, [(str(g["text"]), g.get("color", "y"))], size, 2 * min(x, W - x) - 24)
        return img, (x, y), shrunk(f'"{g["text"]}"', size, got)
    if kind == "chat":
        t, got = fit_text(sheet, [(str(g["text"]), "w")], 5, W - 60)
        bar = Image.new("RGBA", (max(t.width + 20, 640), t.height + 6), (0, 0, 0, 128))
        bar.alpha_composite(t, (10, 3))
        return bar, (20 + bar.width / 2, g.get("y", 1000) + bar.height / 2), shrunk(f'chat line "{g["text"]}"', 5, got)
    if kind == "image":
        x, want = g.get("x", W // 2), int(g.get("width", 400))
        width = min(want, 2 * min(x, W - x))
        return picture(here / g["file"], width), (x, g.get("y", 700)), [f'{g["file"]} is wider than the frame, drawn {width} px wide'] if width != want else []
    if kind == "card":
        img, notes = card_image(g, sheet, here)
        return img, (W // 2, g.get("y", 760)), notes
    if kind not in ("death_screen", "iris", "flash"):
        sys.exit(f'no graphic kind "{kind}" (text, chat, image, card, death_screen, iris, flash)')
    return None, None, []


def graphic_frames(g, sheet, length, img=None, at=None):
    """Yield transparent frames at the configured edit frame rate. img, at: what graphic_art() drew, and its middle."""
    from PIL import Image
    kind = g.get("kind", "text")
    n = max(1, int(round(length * FPS)))
    if kind == "chat":
        fr = Image.new("RGBA", (W, H))
        fr.alpha_composite(img, (int(at[0] - img.width / 2), int(at[1] - img.height / 2)))
        for _ in range(n):
            yield fr
        return
    for f in range(n):
        u = f / FPS
        if kind not in ("iris", "flash"):
            fr = Image.new("RGBA", (W, H))
        if kind in ("text", "image", "card"):   # pops in with an overshoot and pops out at the end (a card stays)
            k = ease_out_back(u / 0.22) if u < 0.22 else (max(0.0, 1 - (u - (length - 0.15)) / 0.15) if u > length - 0.15 else 1.0)
            if kind == "card" and u >= 0.22:
                k = 1.0
            if k > 0.02:
                im = img if k == 1.0 else img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.NEAREST)
                x, y = int(at[0] - im.width / 2), int(at[1] - im.height / 2)
                fr.alpha_composite(im, (max(0, x), max(0, y)), (max(0, -x), max(0, -y)))   # past the edge: cut, not an error
        elif kind == "death_screen":  # the game's death screen: red fade, "You Died!", the cursor clicks Respawn
            k = min(1.0, u / 0.18)
            grad = Image.new("RGBA", (1, 256))
            for y in range(256):
                q = y / 255
                grad.putpixel((0, y), (int(80 + 48 * q), int(48 * q), int(48 * q), int((96 + 64 * q) * k)))
            fr.alpha_composite(grad.resize((W, H)))
            if u >= 0.12:
                t = mc_caption(sheet, [(g.get("text", "You Died!"), "w")], 9)
                fr.alpha_composite(t, ((W - t.width) // 2, 470))
                sc = mc_caption(sheet, [("Score:", "w"), (str(g.get("score", 0)), "y")], 4)
                fr.alpha_composite(sc, ((W - sc.width) // 2, 640))
                fr.alpha_composite(button(sheet, "Respawn", 800, u >= 0.47, 0.58 <= u < 0.7), ((W - 800) // 2, 860))
                fr.alpha_composite(button(sheet, "Title Screen", 800, False, False), ((W - 800) // 2, 960))
                if g.get("click", True) and u >= 0.22:
                    m = min(1.0, (u - 0.22) / 0.25)
                    m = m * m * (3 - 2 * m)
                    fr.alpha_composite(pointer(), (int(760 + (600 - 760) * m), int(1240 + (895 - 1240) * m)))
        elif kind == "iris":          # a spyglass-style iris: black closes to a circle on the subject, holds, opens
            from PIL import ImageDraw
            cx, cy, r_end = g.get("x", W // 2), g.get("y", 760), g.get("radius", 260)
            close, opn = 0.35, 0.25
            k = min(1.0, u / close) if u < length - opn else max(0.0, (length - u) / opn)
            k = k * k * (3 - 2 * k)
            r = int(r_end + (1400 - r_end) * (1 - k))
            fr = Image.new("RGBA", (W, H), (0, 0, 0, 255))
            ImageDraw.Draw(fr).ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 0, 0, 0))
        elif kind == "flash":         # a white flash on an impact, fading out
            a = int(255 * max(0.0, 1 - u / max(0.05, length)) * g.get("strength", 0.85))
            fr = Image.new("RGBA", (W, H), (255, 255, 255, a))
        yield fr


# ------------------------------------------------------------------ main
def main():
    args = [a for a in sys.argv[1:] if a != "--no-check"]
    if len(args) != 1:
        sys.exit(__doc__)
    cfg_path = Path(args[0]).resolve()
    cfg = json.load(open(cfg_path, encoding="utf-8"))
    here = cfg_path.parent
    out = here / cfg.get("out", "short.mp4")
    tmp = tempfile.mkdtemp(prefix="edit-")
    try:
        ok = build(cfg, here, out, tmp, check="--no-check" not in sys.argv)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    sys.exit(0 if ok else 1)


def retime(src, speed):
    """The filter that brings a (slowed) clip to the edit's frame rate. Slow motion with too few recorded frames would
    repeat every other one, which reads as stutter: blend the in-between frames instead."""
    if speed >= 1:
        return f"fps={FPS}"
    info = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src)], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    m = re.search(r"([\d.]+) fps", info)
    rate = float(m[1]) if m else 60.0
    if rate * speed >= FPS - 0.5:
        return f"fps={FPS}"
    print(f'note: {Path(src).stem} has {rate:g} fps; at speed {speed:g} the missing frames are blended. Export it at "fps": {round(FPS / speed)} for a sharp slow motion')
    return f"framerate=fps={FPS}:interp_start=0:interp_end=255:scene=100"


class View:
    """One recorded picture a shot uses: a camera of a scene, or a video file from outside. `raw` is the second of the
    video its first frame comes from, `ss` the same but never before the video starts."""

    def __init__(self, spec, start, here, scenes_dir, scenes, strict=True):
        self.scene, self.cam, self.info = None, None, {}
        if isinstance(spec, dict) and "file" in spec:
            self.name, self.path = spec["file"], here / spec["file"]
            if not isinstance(start, (int, float)):
                sys.exit(f'"start" of {self.name} is seconds into the clip, not "{start}": it has no scene log')
            self.raw = float(start)
        else:
            self.name = spec
            sc_name, self.cam = spec.split("/", 1)
            if sc_name not in scenes:
                f = scenes_dir / sc_name
                if not (f / "log.json").exists():
                    sys.exit(f"no recording for scene {sc_name} in {scenes_dir} (run scene.py first)")
                scenes[sc_name] = Scene(f)
            self.scene = scenes[sc_name]
            self.path = self.scene.dir / f"{self.cam}.mp4"
            self.raw = self.scene.seconds(self.cam, start)
        self.ss = max(0.0, self.raw)
        if self.path.exists():
            self.info = probe(self.path)
        if self.info.get("video") is None:
            self.info = {}
            if strict:
                sys.exit(f"no video {self.path}" + (" (was the camera exported?)" if self.scene else ""))

    def fit(self, crop=None):
        """The filter that makes this picture 1080x1920."""
        if crop not in (None, "menu"):
            sys.exit(f'no crop "{crop}" (there is "menu")')
        if crop == "menu":       # the middle of a 1620x2880 first-person export, pixel for pixel: an open chest
            return f"crop=iw*2/3:ih*2/3:iw/6:ih/6,scale={W}:{H}"
        if self.scene is None:   # an outside clip: fill the frame, cut what sticks out
            return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
        c = self.scene.cams.get(self.cam, {})
        return ("crop=1080:1920:270:960," if c.get("pov") and c.get("width") == 1620 else "") + f"scale={W}:{H}"


def views(s, here, scenes_dir, scenes, strict=True):
    """The pictures of one shot: {"main", "split", "band"} -> View."""
    out = {"main": View(s["src"], s.get("start", 0), here, scenes_dir, scenes, strict)}
    for k in ("split", "band"):
        if s.get(k):
            v = s[k]
            v = v if isinstance(v, dict) and "src" in v else {"src": v}
            if "start" not in v and isinstance(v["src"], dict) != isinstance(s["src"], dict):
                sys.exit(f'the {k} of the shot at "{s.get("at", 0)}" needs its own "start": seconds of a file and moments of a scene don\'t mix')
            out[k] = View(v["src"], v.get("start", s.get("start", 0)), here, scenes_dir, scenes, strict)
    if "band" in out and out["band"].scene is None and out["band"].info and (out["band"].info["w"], out["band"].info["h"]) != (1620, 2880):
        sys.exit(f'band {out["band"].name}: the HUD is cut out of a 1620x2880 first-person export, this is {out["band"].info["w"]}x{out["band"].info["h"]}')
    return out


def ink(img, x, y):
    """The box of the visible part of a picture placed at x, y (without the soft halo and empty edges)."""
    b = img.getchannel("A").point(lambda a: 255 if a > 100 else 0).getbbox() or (0, 0, 0, 0)
    return [x + b[0], y + b[1], x + b[2], y + b[3]]


def prepare(cfg, here, tmp, strict=True):
    """Everything about the edit that can be known before rendering: the words, the shots with their pictures and times,
    and every caption, banner and graphic with the box it covers. build() renders it, qc.py checks it.
    strict=False (a check of a finished video) goes on when a recording is gone."""
    global LANG
    LANG = LANG or cfg.get("lang")
    voice = here / cfg["voice"]
    words_path = here / (cfg.get("words") or "words.json")
    notes = []
    if words_path.exists() and (cfg.get("words") or not strict):
        words = json.load(open(words_path, encoding="utf-8"))
    else:
        words = whisper_words(voice, tmp)
        if cfg.get("script"):
            words = fix_spelling(words, (here / cfg["script"]).read_text(encoding="utf-8"))
        json.dump(words, open(words_path, "w", encoding="utf-8"), indent=0)
    voice_len = dur(voice)
    total = voice_len + float(cfg.get("tail", 0.35))
    scenes_dir = (here / cfg["scenes"]) if cfg.get("scenes") else ROOT / "out"

    # shots on the voice clock
    shots = []
    for k, s in enumerate(cfg["shots"]):
        at = s.get("at", 0)
        t = 0.0 if k == 0 else (float(at) if isinstance(at, (int, float)) else phrase_time(words, at) - CUT_LEAD)
        shots.append({**s, "t": max(0.0, t)})
    for a, b in zip(shots, shots[1:]):
        if b["t"] <= a["t"] + 0.2:
            sys.exit(f'shot at "{b.get("at")}" starts before or right on the previous one ({b["t"]:.2f} s vs {a["t"]:.2f} s)')
    scenes = {}
    for k, s in enumerate(shots):
        s["d"] = (shots[k + 1]["t"] if k + 1 < len(shots) else total) - s["t"]
        s["speed"] = float(s.get("speed", 1.0))
        try:
            s["views"] = views(s, here, scenes_dir, scenes, strict)
        except SystemExit as e:
            if strict:
                raise
            s["views"], s["gone"] = {}, str(e)

    # captions
    overlays = []          # {"what", "img", "x", "y", "t0", "t1", "box"}: what's drawn over the picture, bottom one first
    cc = cfg.get("captions", {})
    style, keys, ycap, maxw = cc.get("style", "minecraft"), {norm(k): v for k, v in cc.get("keywords", {}).items()}, cc.get("y", 1150), cc.get("max_words", 3)
    sheet = font_sheet() if style == "minecraft" else None
    if style == "minecraft" and sheet is None:
        print("note: Minecraft font not found (start the game once); using plain captions")
        style = "plain"
    chunks, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        if w["w"][-1] in ".,:;?!" or len(cur) == maxw or i == len(words) - 1:
            chunks.append(cur)
            cur = []
    for ci, ch in enumerate(chunks):
        t0 = 0.0 if ci == 0 else max(0.0, words[ch[0]]["t0"] - CAP_LEAD)
        t1 = words[chunks[ci + 1][0]]["t0"] - CAP_LEAD if ci + 1 < len(chunks) else min(total, words[ch[-1]]["t1"] + 0.6)
        ws = [(tr_upper(re.sub(r"[.,:;?!\"]+$", "", re.sub(r"^[\"']+", "", words[i]["w"]))), keys.get(norm(words[i]["w"]), "w")) for i in ch]
        text = " ".join(w for w, _ in ws)
        if style == "minecraft":
            im = mc_caption(sheet, ws, 7)
            if im.width > 1000:
                im, got = fit_text(sheet, ws, 5, W - 24)
                if got != 5:
                    notes.append(f'caption "{text}" is too wide, drawn at size {got}: a smaller "max_words" keeps it readable')
        else:
            im, size = plain_caption(ws), 78
            while im.width > W and size > 30:
                size -= 6
                im = plain_caption(ws, size)
        x = (W - im.width) // 2
        overlays.append({"what": "caption", "text": text, "img": im, "x": x, "y": ycap, "t0": t0, "t1": t1, "box": ink(im, x, ycap)})

    ban = cfg.get("banner")
    if ban:   # one line on screen from the first frame to the last (a server address, a channel name)
        if ban.get("image"):
            from PIL import Image
            if not (here / ban["image"]).exists():
                sys.exit(f"banner image not found: {here / ban['image']}")
            im = Image.open(here / ban["image"]).convert("RGBA")
            if im.width > W:
                notes.append(f"banner image is {im.width} px wide, drawn {W} px wide")
                im = im.resize((W, round(im.height * W / im.width)), Image.LANCZOS)
        else:
            want = int(ban.get("size", 6))
            im, got = fit_text(sheet or font_sheet(), [(str(ban["text"]), ban.get("color", "y"))], want, W - 24)
            notes += shrunk(f'banner "{ban["text"]}"', want, got)
        x, y = (W - im.width) // 2, int(ban.get("y", 110))
        overlays.append({"what": "banner", "text": str(ban.get("text") or ban.get("image")), "img": im, "x": x, "y": y, "t0": 0.0, "t1": total, "box": ink(im, x, y)})

    # graphics: big pop-in text, pictures, the closing card, the death screen, chat lines (drawn in the game's own font)
    graphics = []
    for g in cfg.get("graphics", []):
        sheet = sheet or font_sheet()
        t0 = float(g["at"]) if isinstance(g["at"], (int, float)) else phrase_time(words, g["at"]) + float(g.get("offset", 0))
        if "until" in g:
            t1 = float(g["until"]) if isinstance(g["until"], (int, float)) else phrase_time(words, g["until"]) - CUT_LEAD
        else:
            t1 = t0 + float(g["dur"]) if "dur" in g else total if g.get("kind") == "card" else t0 + 2.0
        img, at, more = graphic_art(g, sheet, here)
        notes += more
        o = {"what": g.get("kind", "text"), "text": str(g.get("text", g.get("file", g.get("kind", "")))), "g": g, "img": img, "at": at, "t0": t0, "t1": t1}
        if img:
            o["box"] = ink(img, int(at[0] - img.width / 2), int(at[1] - img.height / 2))
        graphics.append(o)
    return {"words": words, "words_path": words_path, "voice": voice, "voice_len": voice_len, "total": total, "shots": shots,
            "overlays": overlays, "graphics": graphics, "notes": notes, "lang": lang()}


def build(cfg, here, out, tmp, check=True):
    """Render the edit. Returns False when the check failed (before rendering: nothing is written but <out>_qc.json)."""
    from PIL import Image
    import qc
    for old in ("_qc.json", "_qc.jpg", "_cuts.png"):      # a sheet or verdict of an earlier render would mislead
        out.with_name(out.stem + old).unlink(missing_ok=True)
    e = prepare(cfg, here, tmp)
    words, total, shots, voice = e["words"], e["total"], e["shots"], e["voice"]
    for n in e["notes"]:
        print("note: " + n)
    sounds = [(sd, find_sound(sd["sound"], here, tmp)) for sd in cfg.get("sounds", [])]   # a wrong name stops here, not after rendering
    found = None
    if check:
        found = qc.before(e)
        if qc.verdict(found) == "FAIL":
            qc.report(out, found, "nothing rendered: fix these, or --no-check to render anyway")
            return False

    parts, jobs = [], []
    for k, s in enumerate(shots):
        d, speed, v = s["d"], s["speed"], s["views"]
        src, ss = v["main"].path, v["main"].ss
        ins = ["-ss", f"{ss:.3f}", "-t", f"{d * speed + 0.2:.3f}", *MAIN_DECODER, "-i", str(src)]
        top = f"{v['main'].fit(s.get('crop'))},setsar=1,setpts=(PTS-STARTPTS)/{speed},{retime(src, speed)}"
        if s.get("whip"):        # the incoming half of the whip: 2 frames of heavy motion blur on the game picture
            top += ",gblur=sigma=55:sigmaV=1.5:enable='lt(t,0.067)'"
        if k + 1 < len(shots) and shots[k + 1].get("whip"):
            top += f",gblur=sigma=55:sigmaV=1.5:enable='gt(t,{d - 0.067:.3f})'"
        fc = f"[0:v]{top}[top]"
        last = "top"
        if s.get("split"):   # two views side by side: the middle half of each
            sv = v["split"]
            ins += ["-ss", f"{sv.ss:.3f}", "-t", f"{d * speed + 0.2:.3f}", *MAIN_DECODER, "-i", str(sv.path)]
            ni = len([x for x in ins if x == "-i"]) - 1
            fc += (f";[top]crop=540:1920:270:0[ta];[{ni}:v]{sv.fit()},setsar=1,setpts=(PTS-STARTPTS)/{speed},{retime(sv.path, speed)},crop=540:1920:270:0[tb]"
                   f";[ta][tb]hstack=2,drawbox=x=538:y=0:w=4:h=1920:color=white@0.9:t=fill[split]")
            last = "split"
        if s.get("band"):
            bv = v["band"]
            ins += ["-ss", f"{bv.ss:.3f}", "-t", f"{d * speed + 0.2:.3f}", "-threads:v", "2", "-i", str(bv.path)]
            # the real HUD from a 1620x2880 first-person export (HUD at 5x): hearts, XP bar and level, hotbar; doubled
            bi = len([x for x in ins if x == "-i"]) - 1
            fc += (f";[{bi}:v]crop=540:210:330:2670,scale=1080:420:flags=neighbor,setpts=(PTS-STARTPTS)/{speed}[band]"
                   f";[{last}][band]overlay=0:1310:shortest=1[vb]")
            last = "vb"
        post = [f"fps={FPS}"]
        # impact shake and zoom punch (seconds into this shot), done as one per-frame zoom/pan
        shakes, punches = [float(x) for x in s.get("shake", [])], [float(x) for x in s.get("punch", [])]
        if shakes or punches:
            z = "1.05" if shakes else "1"
            for pt in punches:
                z += f"+if(gte(in_time,{pt:.3f}),0.12*exp(-(in_time-{pt:.3f})*9),0)"
            sx = "".join(f"+if(gte(in_time,{st:.3f}),26*sin(in_time*61)*exp(-(in_time-{st:.3f})*7),0)" for st in shakes)
            sy = "".join(f"+if(gte(in_time,{st:.3f}),26*cos(in_time*53)*exp(-(in_time-{st:.3f})*7),0)" for st in shakes)
            post.append(f"zoompan=z='{z}':x='iw/2-(iw/zoom/2){sx}':y='ih/2-(ih/zoom/2){sy}':d=1:s={W}x{H}:fps={FPS}")
        if s.get("grade"):
            post.append(s["grade"])
        sound = f"[0:a]atempo={max(0.5, speed)},aresample=48000,apad" if v["main"].info["audio"] else "anullsrc=r=48000:cl=stereo"
        fc += f";[{last}]{','.join(post)}[vo];{sound}[ao]"
        p = Path(tmp) / f"s{k:02d}.mp4"
        jobs.append(([*ins, "-filter_complex", fc, "-map", "[vo]", "-map", "[ao]", "-t", f"{d:.3f}"],
                     ["-c:a", "aac", "-ar", "48000", "-ac", "2", str(p)]))
        parts.append(p)
        print(f"shot {k + 1}: {s['t']:6.2f}-{s['t'] + d:6.2f} s  {v['main'].name} from {ss:.2f} s"
              + (f" + HUD {v['band'].name}" if s.get('band') else "") + (" whip" if s.get('whip') else "") + (f" x{speed}" if speed != 1 else ""))
    encoder = encode_batch(jobs, NVENC)
    lst = Path(tmp) / "list.txt"
    # forward slashes (ffmpeg takes them on Windows too) and ' escaped, so any folder name works in the list
    lst.write_text("".join("file '" + p.as_posix().replace("'", "'\\''") + "'\n" for p in parts), encoding="utf-8")
    joined = Path(tmp) / "joined.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])
    layers = []
    bursts = [s["t"] for s in shots if s.get("burst")]
    if bursts:   # white pixel bursts over those cuts (drawn once, laid over each)
        bmov = write_overlay(Path(tmp) / "burst.mov", burst_frames())
        for bt in bursts:
            layers.append((bmov, max(0.0, bt - 2 / FPS), "0:0:eof_action=pass"))

    for i, o in enumerate(e["overlays"]):    # captions and the banner
        p = Path(tmp) / f"c{i:03d}.png"
        o["img"].save(p)
        when = "" if o["what"] == "banner" else f":enable='between(t,{o['t0']:.3f},{o['t1']:.3f})'"
        layers.append((p, None, f"x={o['x']}:y={o['y']}{when}"))

    # where the edit moves the picture on purpose (cuts, whips, bursts, shakes, punches, iris/flash): written next to
    # the Short as <out>_fx.json so tools/check_smooth.py doesn't report those as jumpy motion
    fx_windows = []
    for k, s in enumerate(shots):
        if k:
            fx_windows.append([round(s["t"] - 0.15, 3), round(s["t"] + 0.15, 3), "whip" if s.get("whip") else "cut"])
        if s.get("burst"):
            fx_windows.append([round(s["t"], 3), round(s["t"] + 0.5, 3), "burst"])
        for st in s.get("shake", []):
            fx_windows.append([round(s["t"] + float(st), 3), round(s["t"] + float(st) + 0.9, 3), "shake"])
        for pt in s.get("punch", []):
            fx_windows.append([round(s["t"] + float(pt), 3), round(s["t"] + float(pt) + 0.6, 3), "punch"])
    sheet = font_sheet() if e["graphics"] else None
    for gi, o in enumerate(e["graphics"]):
        g, t0, t1 = o["g"], o["t0"], o["t1"]
        mov = write_overlay(Path(tmp) / f"g{gi}.mov", graphic_frames(g, sheet, t1 - t0, o["img"], o["at"]))
        layers.append((mov, t0, "0:0:eof_action=pass"))
        if g.get("kind") == "death_screen" and g.get("click", True):
            sounds.append(({"at": t0 + 0.58, "sound": "click", "vol": 0.9}, find_sound("click", here, tmp)))
        if g.get("kind") in ("iris", "flash", "death_screen"):   # whole-picture effects: the smoothness check skips them
            fx_windows.append([round(t0, 3), round(t1, 3), g["kind"]])
        print(f"graphic {gi + 1}: {g.get('kind', 'text')} {t0:.2f}-{t1:.2f} s")

    cur_v = composite(joined, layers, tmp, encoder)

    # sound: game audio under the voice, whooshes on whips, placed sounds, then loudness
    fx = []

    def place(src, t, vol=1.0):
        w = Path(tmp) / f"fx{len(fx)}.wav"
        ms = int(max(0, t) * 1000)
        run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", f"volume={vol},adelay={ms}|{ms}", "-ac", "2", "-ar", "48000", str(w)])
        fx.append(w)
    whoosh = Path(tmp) / "whoosh.wav"
    run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=0.45:c=pink:a=0.5", "-af",
         "highpass=f=300,lowpass=f=5000,afade=t=in:d=0.15:curve=exp,afade=t=out:st=0.18:d=0.25,volume=0.8", "-ac", "2", "-ar", "48000", str(whoosh)])
    pop = Path(tmp) / "pop.wav"
    run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=520:d=0.09", "-af", "volume=0.4,afade=t=in:d=0.004,afade=t=out:st=0.02:d=0.07",
         "-ac", "2", "-ar", "48000", str(pop)])
    for s in shots:
        if s.get("whip"):
            place(whoosh, s["t"] - 0.22, 0.9)
        if s.get("burst"):
            place(pop, s["t"] - 0.02, 1.2)
    for sd, src in sounds:
        if src is None:
            continue
        t = float(sd["at"]) if isinstance(sd["at"], (int, float)) else phrase_time(words, sd["at"])
        place({"whoosh": whoosh, "pop": pop}.get(src, src), t + float(sd.get("offset", 0)), float(sd.get("vol", 1.0)))
    gdb = float(cfg.get("game_audio_db", -14))
    ins = ["-i", str(cur_v), "-i", str(voice)] + sum((["-i", str(p)] for p in fx), [])
    n = 2 + len(fx)
    fl = [f"[0:a]aresample=48000:async=1:first_pts=0,volume={gdb}dB[g]", "[1:a]aresample=48000[vo]"] + [f"[{i}:a]anull[x{i}]" for i in range(2, n)]
    mus = cfg.get("music")
    bed = ""
    if mus:   # looped, quiet, ducked by the voice, faded out at the end
        mf = here / mus["file"]
        if not mf.exists():
            sys.exit(f"music file not found: {mf}")
        ins += ["-stream_loop", "-1", "-i", str(mf)]
        fl[1] = "[1:a]aresample=48000,asplit=2[vo][key0]"
        fl.append(f"[key0]apad=whole_dur={total:.3f}[key]")   # the duck ends with its key: keep it going to the end
        fl.append(f"[{n}:a]aresample=48000,volume={float(mus.get('vol', 0.16))},atrim=0:{total:.3f},asetpts=PTS-STARTPTS[m0]")
        fl.append("[m0][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=300[m1]")
        fl.append(f"[m1]afade=t=out:st={max(0.0, total - 1.2):.3f}:d=1.2[mus]")
        bed = "[mus]"
        n += 1
    fl.append("[g][vo]" + "".join(f"[x{i}]" for i in range(2, 2 + len(fx))) + bed + f"amix=inputs={n}:normalize=0,asetpts=N/SR/TB,apad=whole_dur={total:.3f},"
              f"atrim=0:{total:.3f},loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")   # loudnorm runs at 192 kHz: resample back
    run([*FFMPEG, *ins, "-filter_complex", ";".join(fl), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
         "-ar", "48000", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(out)])

    out.with_name(out.stem + "_fx.json").write_text(json.dumps({"skip": fx_windows}, indent=0), encoding="utf-8")
    if check:
        found = qc.after(out, e, found, FPS)
        qc.report(out, found)
        return qc.verdict(found) != "FAIL"
    # not checked: a frame just after every cut, to look at before anyone watches it
    ims = []
    for k, s in enumerate(shots):
        p = Path(tmp) / f"k{k}.png"
        run([*FFMPEG, "-ss", f"{min(total - 0.05, s['t'] + 0.3):.3f}", "-threads:v", "2", "-i", str(out), "-frames:v", "1", "-vf", "scale=216:384", "-threads:v", "1", str(p)])
        ims.append(Image.open(p).convert("RGB"))
    cols = min(8, len(ims))
    sheet_img = Image.new("RGB", (216 * cols, 384 * ((len(ims) + cols - 1) // cols)))
    for i, im in enumerate(ims):
        sheet_img.paste(im, ((i % cols) * 216, (i // cols) * 384))
    sheet_path = out.with_name(out.stem + "_cuts.png")
    sheet_img.save(sheet_path)
    print(f"wrote {out}: {dur(out):.2f} s, {len(shots)} shots, NOT CHECKED (--no-check); frames at each cut: {sheet_path}")
    return True


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _pyenv
    _pyenv.reexec()   # the engine's own Python (pyenv/: numpy + Pillow), made by `scene.py setup`
    main()
