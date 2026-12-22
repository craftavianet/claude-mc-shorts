#!/usr/bin/env python3
"""One command for everything the Scene Engine needs. Python 3.9+, standard library only. macOS or Windows.

  python3 tools/scene.py setup               download what's missing: a private Java 25 (into jdk/) and Flashback (into run/mods/)
  python3 tools/scene.py doctor              check everything is in place; exit 1 if something required is missing
  python3 tools/scene.py start               start the game in the background and wait until it's ready for plans
  python3 tools/scene.py run PLAN.json ...   record + export each plan: out/<plan name>/ gets replay.zip, log.json,
                                             <camera>.mp4 and frames/
      --record          only record (replay + log), no videos
      --export          only export the cameras again from out/<name>/replay.zip (e.g. after editing cameras.json)
      --preview         framing check before the real export: every camera without shaders, quarter size, 10 fps,
                        into out/<name>/preview/ with a contact sheet per camera (<camera>_sheet.jpg). Uses the
                        recording if there is one (records first if not). Seconds per camera instead of minutes.
      --cameras a,b     only these cameras; the other videos stay
      --edit EDIT.json  only the cameras and moments this edit uses (plus a second on each side); can be given twice
      --resume          skip what is already done: videos (or, with --record, recordings) newer than their plan
      --no-check        skip the smoothness check; --no-frames: skip the still frames (a batch that is checked later anyway)
      --retakes N       record again up to N times if the machine was too busy and the timing drifted (default 3)
      --keep-open       leave the game running afterwards (faster next time; stop it with `stop`)
      --wait-lock MIN   if another game holds the lock, wait up to MIN minutes instead of giving up
  python3 tools/scene.py status              is the game running, who holds the lock, what's in the inbox
  python3 tools/scene.py stop                close the game

Several plans: all of them are recorded first, then all are exported, so the game restarts for shaders once and not per
plan. If the game crashes or hangs during an export it is restarted and gets the missing cameras once more. The still
frames and the smoothness check run in the background while the game films the next plan; their results come at the end,
with a table of every plan (also in out/run_status.json, kept up to date during the run).

How it works: the game runs the mod in watch-folder mode. This script copies each plan into
run/scene-engine/inbox/, waits for run/scene-engine/out/<name>/status.json to say "done" or "failed", checks the
timing, and moves the videos to out/<name>/ (with copies of the replay and the log). The game is started with the
project's own Gradle ("dev run"): it downloads Minecraft by itself the first time (about 1 GB with the build tools) and needs no launcher.
Never runs two games at once: it holds a lock file while the game is open (run/.game-lock, or $GAME_LOCK).
On Windows, type `python` where this says `python3`.
"""
import argparse
import concurrent.futures
import hashlib
import json
import ntpath
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "run"
ENGINE = RUN / "scene-engine"
INBOX = ENGINE / "inbox"
GAME_OUT = ENGINE / "out"
GAME_LOG = ENGINE / "game.log"
JDK = ROOT / "jdk"
LOCK = Path(os.environ.get("GAME_LOCK") or RUN / ".game-lock")
FLASHBACK_TESTED = "0.50.0"          # the Flashback version this engine is written for (older ones miss what it calls)
UA = {"User-Agent": "scene-engine-setup"}
WINDOWS_NOTE = ("note: Windows support is new. If something breaks, open an issue on GitHub "
                "(https://github.com/tenaxtime/claude-mc-shorts/issues) and it gets fixed.")
MARK = f"scene.home={ROOT}"          # the game process carries this (build.gradle), so we can find it
WIN = os.name == "nt"
EXE = ".exe" if WIN else ""
PYCMD = "python" if WIN else "python3"    # what to type: Windows' Python installer makes `python`, not `python3`


def say(*a):
    print(*a, flush=True)


def props():
    p = {}
    for line in (ROOT / "gradle.properties").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            p[k.strip()] = v.strip()
    return p


# ------------------------------------------------------------------ java, flashback, tools
def java_home():
    """The Java 25 to use: the private one in jdk/, else $JAVA_HOME, else (Mac) the system's own java_home -v 25."""
    cands = [JDK / "Contents" / "Home", JDK]
    if os.environ.get("SCENE_PRIVATE_JAVA"):   # testing: ignore any Java installed on the machine
        cands = cands[:2]
    elif os.environ.get("JAVA_HOME"):
        cands.append(Path(os.environ["JAVA_HOME"]))
    if not os.environ.get("SCENE_PRIVATE_JAVA") and platform.system() == "Darwin":
        try:
            cands.append(Path(subprocess.run(["/usr/libexec/java_home", "-v", "25"], capture_output=True, text=True).stdout.strip()))
        except OSError:
            pass
    for c in cands:
        java = c / "bin" / f"java{EXE}"
        if c != Path("") and java.exists() and java_version(java) >= 25:
            return c
    return None


def java_version(java):
    try:
        out = subprocess.run([str(java), "-version"], capture_output=True, text=True).stderr
        v = out.split('"')[1]
        return int(v.split(".")[0])
    except Exception:
        return 0


def flashback_version(jar):
    """(0, 50, 0) from Flashback-0.50.0-for-MC26.3.jar"""
    m = re.match(r"flashback-(\d+(?:\.\d+)*)", jar.name if isinstance(jar, Path) else f"flashback-{jar}", re.I)
    return tuple(int(x) for x in m[1].split(".")) if m else (0,)


def flashback_jars():
    """every Flashback in run/mods, oldest first"""
    return sorted((RUN / "mods").glob("Flashback-*.jar"), key=flashback_version) if (RUN / "mods").is_dir() else []


def flashback_jar():
    jars = flashback_jars()
    return jars[-1] if jars else None


def flashback_old():
    """The installed Flashback if it's older than the one this engine is written for, else None."""
    fb = flashback_jar()
    return fb if fb and flashback_version(fb) < flashback_version(FLASHBACK_TESTED) else None


def shelve_flashback(keep):
    """Two Flashbacks in run/mods can't load together: move every one but `keep` to run/mods-old/ (never deleted, so an
    old replay can still be opened with the version that recorded it)."""
    for old in flashback_jars():
        if old.name != keep:
            (RUN / "mods-old").mkdir(parents=True, exist_ok=True)
            os.replace(old, RUN / "mods-old" / old.name)
            say(f"flashback: moved {old.name} to run/mods-old/")


def fetch_json(url):
    """curl, not urllib: the python.org Python on a Mac can't check HTTPS certificates until its extra
    "Install Certificates" step has been run, and macOS always has curl (so does Windows 10 and later). Without curl,
    urllib (Windows' Python checks certificates against the system's own list)."""
    if not shutil.which("curl"):
        return json.loads(_urlopen(url).read().decode("utf-8"))
    r = subprocess.run(["curl", "-sfL", "-A", UA["User-Agent"], url], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SystemExit(f"couldn't reach {url.split('/')[2]} (curl exit {r.returncode}): check the internet connection")
    return json.loads(r.stdout)


def _urlopen(url):
    import urllib.request
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60)
    except Exception as e:
        raise SystemExit(f"couldn't reach {url.split('/')[2]} ({e}): check the internet connection")


def download(url, dest, sha512=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    if shutil.which("curl"):
        r = subprocess.run(["curl", "-fL", "--progress-bar", "-A", UA["User-Agent"], "-o", str(tmp), url])
        if r.returncode != 0:
            tmp.unlink(missing_ok=True)
            raise SystemExit(f"download failed: {url} (curl exit {r.returncode})")
    else:
        with _urlopen(url) as resp, open(tmp, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 20)
    if sha512:
        h = hashlib.sha512()
        with open(tmp, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        if h.hexdigest() != sha512:
            tmp.unlink()
            raise SystemExit(f"download check failed for {dest.name}: the file doesn't match its published hash")
    os.replace(tmp, dest)
    return dest


def jdk_url():
    """Temurin 25 from Adoptium for this system: a .tar.gz on the Mac (and Linux), a .zip on Windows."""
    osname = {"Darwin": "mac", "Windows": "windows", "Linux": "linux"}.get(platform.system(), platform.system().lower())
    m = platform.machine().lower()
    arch = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": "x64", "amd64": "x64"}.get(m, m)
    if osname == "windows" and arch == "aarch64":
        arch = "x64"   # Adoptium has no Java 25 for Windows on ARM; Windows 11 runs the x64 one (and Minecraft) emulated
    return arch, f"https://api.adoptium.net/v3/binary/latest/25/ga/{osname}/{arch}/jdk/hotspot/normal/eclipse"


def unpack_jdk(archive, dest):
    """Unpack a JDK archive (.zip or .tar.gz) into dest without its top folder (jdk-25.../)."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir()
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                parts = Path(m.filename).parts
                if len(parts) < 2 or ".." in parts or m.is_dir():
                    continue
                target = dest.joinpath(*parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                mode = (m.external_attr >> 16) & 0o777
                if mode:
                    os.chmod(target, mode)
        return
    with tarfile.open(archive) as t:
        for m in t.getmembers():
            parts = Path(m.name).parts
            if len(parts) < 2 or ".." in parts:
                continue
            m.name = str(Path(*parts[1:]))
            t.extract(m, dest)


def setup(_args):
    if platform.system() not in ("Darwin", "Windows"):
        say("note: this is made for macOS and Windows")
    if java_home():
        say(f"java: OK ({java_home()})")
    else:
        arch, url = jdk_url()
        say(f"java: downloading Temurin 25 for {arch} into jdk/ ...")
        with tempfile.TemporaryDirectory() as td:
            unpack_jdk(download(url, Path(td) / "jdk.archive"), JDK)
        say(f"java: OK ({java_home()})" if java_home() else "java: download finished but Java 25 still isn't usable")
    if flashback_jar() and not flashback_old():
        shelve_flashback(flashback_jar().name)
        say(f"flashback: OK ({flashback_jar().name})")
    else:
        if game_running():
            raise SystemExit(f"flashback: close the game first (`{PYCMD} tools/scene.py stop`), its mods are being replaced")
        mc = props()["minecraft_version"]
        q = f'game_versions=["{mc}"]&loaders=["fabric"]'.replace('"', "%22").replace("[", "%5B").replace("]", "%5D")
        versions = fetch_json(f"https://api.modrinth.com/v2/project/flashback/version?{q}")
        if not versions:
            raise SystemExit(f"flashback: Modrinth has no Flashback for Minecraft {mc} yet")
        v = next((v for v in versions if v["version_number"] == FLASHBACK_TESTED), versions[0])
        if v["version_number"] != FLASHBACK_TESTED:
            say(f"flashback: {FLASHBACK_TESTED} isn't available for {mc}; using {v['version_number']} (not tested with this engine)")
        f = next(x for x in v["files"] if x["primary"])
        if not (RUN / "mods" / f["filename"]).exists():
            say(f"flashback: downloading {f['filename']} ({f['size'] // 1_000_000} MB) from Modrinth ...")
            download(f["url"], RUN / "mods" / f["filename"], f["hashes"]["sha512"])
        shelve_flashback(f["filename"])   # only after the new one is in place
        say(f"flashback: OK ({f['filename']})")
    if getattr(_args, "whisper", False) and WIN and not whisper_cli():
        whisper_windows()
    if getattr(_args, "whisper", False):   # word timings for the edit (whisper.cpp's small English model, MIT)
        # .en hears English only; the edit uses the multilingual one for every other language ("lang" in edit.json)
        for f in ("ggml-base.en.bin", "ggml-base.bin"):
            if not (ROOT / "models" / f).exists():
                say(f"whisper model: downloading {f} (about 150 MB) ...")
                download(f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{f}", ROOT / "models" / f)
        say("whisper models: OK")
    if getattr(_args, "shaders", False):
        mc = props()["minecraft_version"]
        iris_needs = set()
        for slug, dest in (("iris", RUN / "optional-mods"), ("sodium", RUN / "optional-mods"), ("complementary-reimagined", RUN / "shaderpacks")):
            have = list(dest.glob("*")) if dest.is_dir() else []
            loaders = '["fabric"]' if slug != "complementary-reimagined" else '["iris"]'
            q = f'game_versions=["{mc}"]&loaders={loaders}'.replace('"', "%22").replace("[", "%5B").replace("]", "%5D")
            vs = fetch_json(f"https://api.modrinth.com/v2/project/{slug}/version?{q}")
            mine = next((x for x in vs for f in have if any(ff["filename"] == f.name for ff in x["files"])), None)
            if slug == "iris" and mine:
                iris_needs = {dep["version_id"] for dep in mine.get("dependencies", []) if dep.get("version_id")}
            if mine and not (slug == "sodium" and iris_needs and mine["id"] not in iris_needs):
                say(f"{slug}: OK"); continue
            for f in have:                      # a version that doesn't fit: replace it
                if slug.split("-")[0] in f.name.lower():
                    f.unlink()
            if not vs:
                raise SystemExit(f"{slug}: nothing on Modrinth for Minecraft {mc}")
            v = next((v for v in vs if v.get("version_type") == "release"), vs[0])   # a stable release over a beta
            if slug == "sodium" and iris_needs:   # the exact Sodium that this Iris was built against
                v = next((x for x in vs if x["id"] in iris_needs), v)
            f = next(x for x in v["files"] if x["primary"])
            say(f"{slug}: downloading {f['filename']} from Modrinth ...")
            download(f["url"], dest / f["filename"], f["hashes"]["sha512"])
            if slug == "iris":
                iris_needs = {dep["version_id"] for dep in v.get("dependencies", []) if dep.get("version_id")}
    sys.path.insert(0, str(ROOT / "tools"))
    import _pyenv
    try:
        _pyenv.make(say)
    except Exception as e:
        say(f"python packages: couldn't install numpy + Pillow ({e}); the editor and the smoothness check need them")
    say(f"setup done. Run `{PYCMD} tools/scene.py doctor` to check the rest.")


WHISPER_DIR = ROOT / "whisper"    # Windows: whisper.cpp's own Windows build, downloaded by `setup --whisper`


def whisper_cli():
    """whisper.cpp's command line program: on PATH (Homebrew on the Mac), or the Windows build in whisper/."""
    found = shutil.which("whisper-cli")
    if found:
        return found
    exe = WHISPER_DIR / "Release" / "whisper-cli.exe"
    return str(exe) if exe.exists() else None


def whisper_windows():
    """Windows has no Homebrew: fetch whisper.cpp's Windows build (whisper-bin-x64.zip, about 9 MB, MIT) from its GitHub
    releases into whisper/. Only the numbered builds carry the downloads, so take the newest release that has it."""
    want = "whisper-bin-win-cpu-arm64.zip" if platform.machine().lower() in ("arm64", "aarch64") else "whisper-bin-x64.zip"
    rels = fetch_json("https://api.github.com/repos/ggml-org/whisper.cpp/releases?per_page=30")
    asset = next((a for r in rels for a in r.get("assets", []) if a["name"] == want), None)
    if not asset:
        say(f"whisper.cpp: no {want} on its releases page right now; word timings need \"words\" in the edit instead")
        return
    say(f"whisper.cpp: downloading {want} ({asset['size'] // 1_000_000} MB) from GitHub ...")
    with tempfile.TemporaryDirectory() as td:
        z = download(asset["browser_download_url"], Path(td) / want)
        if WHISPER_DIR.exists():
            shutil.rmtree(WHISPER_DIR)
        with zipfile.ZipFile(z) as zf:
            for m in zf.infolist():
                parts = Path(m.filename).parts
                if ".." in parts or m.is_dir():
                    continue
                target = WHISPER_DIR.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    say("whisper.cpp: OK" if whisper_cli() else f"whisper.cpp: downloaded, but whisper-cli.exe isn't where expected in {WHISPER_DIR}")


def set_shaders(on):
    """Shaders (Iris + Sodium + a shader pack, from `setup --shaders`) are only loaded for exports that ask for them."""
    opt = RUN / "optional-mods"
    jars = list(opt.glob("*.jar")) if opt.is_dir() else []
    packs = sorted((RUN / "shaderpacks").glob("*.zip")) if (RUN / "shaderpacks").is_dir() else []
    if on and (not jars or not packs):
        raise SystemExit(f"this plan wants shaders: run `{PYCMD} tools/scene.py setup --shaders` first")
    (RUN / "mods").mkdir(parents=True, exist_ok=True)
    names = {j.name for j in jars}
    for old in (RUN / "mods").glob("*.jar"):   # older Iris/Sodium copies left from a previous setup
        if old.name.split("-")[0] in ("iris", "sodium") and old.name not in names:
            old.unlink()
    for j in jars:
        target = RUN / "mods" / j.name
        if on and not target.exists():
            shutil.copy(j, target)
        elif not on and target.exists():
            target.unlink()
    if on:
        (RUN / "config").mkdir(parents=True, exist_ok=True)
        (RUN / "config" / "iris.properties").write_text(
            f"enableShaders=true\nshaderPack={packs[-1].name}\ndisableUpdateMessage=true\n", encoding="utf-8")


def doctor(_args):
    bad = 0

    def line(ok, what, fix="", required=True):
        nonlocal bad
        tag = "OK  " if ok else ("MISSING" if required else "optional, missing")
        say(f"[{tag}] {what}" + ("" if ok or not fix else f"\n          fix: {fix}"))
        if not ok and required:
            bad += 1

    system = {"Darwin": "macOS", "Windows": "Windows"}.get(platform.system(), platform.system())
    line(system in ("macOS", "Windows"), system, "this is made for macOS and Windows", required=False)
    if WIN:
        say(WINDOWS_NOTE)
    line(sys.version_info >= (3, 9), f"Python {platform.python_version()}", "install Python 3.9 or newer")
    j = java_home()
    line(j is not None, f"Java 25 ({j})" if j else "Java 25", f"{PYCMD} tools/scene.py setup")
    fb = flashback_jar()
    if flashback_old():
        say(f"[OLD ] Flashback in run/mods ({fb.name}): this engine needs {FLASHBACK_TESTED}\n          fix: export the replays you still "
            f"need, then {PYCMD} tools/scene.py setup (the old jar moves to run/mods-old/)")
        bad += 1
    else:
        line(fb is not None, f"Flashback in run/mods ({fb.name})" if fb else "Flashback in run/mods", f"{PYCMD} tools/scene.py setup")
    if len(flashback_jars()) > 1:
        say(f"[OLD ] {len(flashback_jars())} Flashback jars in run/mods: the game can't start with two\n          fix: {PYCMD} tools/scene.py setup")
        bad += 1
    if WIN:
        line((ROOT / "gradlew.bat").exists(), "gradlew.bat", "gradlew.bat is missing: download the skill again")
        ff = "winget install Gyan.FFmpeg (then open a new terminal so it's found)"
        wh = f"{PYCMD} tools/scene.py setup --whisper (only needed for word timings in the edit)"
    else:
        line(os.access(ROOT / "gradlew", os.X_OK), "gradlew is executable", f"chmod +x {ROOT / 'gradlew'}")
        ff, wh = "brew install ffmpeg", "brew install whisper-cpp (only needed for word timings in the edit)"
    for tool, fix, req in [("ffmpeg", ff, True), ("ffprobe", ff, True)]:
        line(shutil.which(tool) is not None, tool, fix, required=req)
    line(whisper_cli() is not None, "whisper-cli", wh, required=False)
    sys.path.insert(0, str(ROOT / "tools"))
    import _pyenv
    miss = _pyenv.missing()
    line(not miss, "Python packages numpy + Pillow (the editor, the smoothness check)" + (f": missing {', '.join(miss)}" if miss else ""),
         f"{PYCMD} tools/scene.py setup")
    opt = RUN / "optional-mods"
    shaders_ok = (opt.is_dir() and any(opt.glob("iris*.jar")) and any(opt.glob("sodium*.jar"))
                  and (RUN / "shaderpacks").is_dir() and any((RUN / "shaderpacks").glob("*.zip")))
    line(shaders_ok, "shaders (Iris, Sodium, Complementary): only for plans with \"export\": {\"shaders\": true}",
         f"{PYCMD} tools/scene.py setup --shaders", required=False)
    free = shutil.disk_usage(ROOT).free / 1e9
    line(free > 5, f"disk space: {free:.0f} GB free", "free at least 5 GB (the first start downloads about 1 GB)")
    say("game: running" if game_running() else "game: not running (`run` starts it by itself)")
    if LOCK.exists():
        say(f"lock: held: {LOCK.read_text(encoding='utf-8').strip()}")
    say("all required parts are in place" if bad == 0 else f"{bad} required part(s) missing or out of date")
    return 1 if bad else 0


# ------------------------------------------------------------------ looks: skins, people, custom textures
LOOKS = RUN / "resourcepacks" / "scene-engine-looks"
# The offline player's default skin is picked from its name; these names give a wide-arm and a slim-arm default
# (checked against Minecraft's DefaultPlayerSkin list), whose texture the pack then replaces with the user's skin.
USERNAMES = {"wide": ("Actor", "entity/player/wide/noor"), "slim": ("Actor4", "entity/player/slim/efe")}


def build_looks(plans):
    """Writes the looks resource pack from the plans' "looks" blocks. Returns (username, fingerprint)."""
    skin, model, people, textures = None, "wide", {}, {}
    for path, _, d in plans:
        lk = d.get("looks") or {}
        base = path.parent
        if lk.get("skin"):
            skin, model = (base / lk["skin"]).resolve(), lk.get("model", "wide")
        for pid, pv in (lk.get("people") or {}).items():
            people[pid] = (base / (pv["skin"] if isinstance(pv, dict) else pv)).resolve()
        for tex, f in (lk.get("textures") or {}).items():
            textures[tex] = (base / f).resolve()
        for pe in d.get("people", []):
            if pe.get("skin", True) and pe["id"] not in people:
                raise SystemExit(f'person "{pe["id"]}" needs a skin: add it under "looks": {{"people": {{"{pe["id"]}": "skin.png"}}}}'
                                 f' (or set "skin": false for a default skin)')
    if model not in USERNAMES:
        raise SystemExit('"model" must be "wide" or "slim"')
    files = {}
    index = {}      # acting players: the mod finds a skin by the player's name in assets/sceneengine/cast.json
    for path, _, d in plans:
        for c in d.get("cast") or []:
            if not c.get("skin"):
                continue
            who, png = str(c.get("name") or c["id"]), (path.parent / c["skin"]).resolve()
            tex = re.sub(r"[^a-z0-9_.-]", "_", str(c["id"]).lower())     # what the game allows in a texture name
            while files.get(f"assets/sceneengine/textures/entity/cast/{tex}.png", png) != png:
                tex += "_"
            entry = {"texture": f"sceneengine:entity/cast/{tex}", "slim": bool(c.get("slim"))}
            if index.setdefault(who, entry) != entry:
                raise SystemExit(f'cast: "{who}" has two different skins in the plans of this run: give one of them another "name", or run those plans separately')
            files[f"assets/sceneengine/textures/entity/cast/{tex}.png"] = png
    if skin:
        files[f"assets/minecraft/textures/{USERNAMES[model][1]}.png"] = skin
    for pid, f in people.items():
        files[f"assets/sceneengine/textures/entity/people/{pid}.png"] = f
    if any('"dice"' in json.dumps(d) or "sceneengine:entity/die" in json.dumps(d) for _, _, d in plans):
        import die      # the die texture is drawn from code (tools/die.py), only when a plan rolls a die
        RUN.mkdir(parents=True, exist_ok=True)
        die.write_die_png(RUN / "die.png")
        files["assets/sceneengine/textures/entity/die.png"] = RUN / "die.png"
    for tex, f in textures.items():
        ns, _, rest = tex.rpartition(":")
        files[f"assets/{ns or 'minecraft'}/textures/{rest}.png"] = f
    for dest, f in files.items():
        if not f.exists():
            raise SystemExit(f"looks: file not found: {f}"
                             + (" (run make.py in that folder first: it draws the picture)" if (f.parent.parent / "make.py").exists() else ""))
    if index:
        files["assets/sceneengine/cast.json"] = json.dumps(index, indent=1, sort_keys=True).encode("utf-8")
    h = hashlib.sha1()
    for dest in sorted(files):
        h.update(dest.encode()); h.update(files[dest] if isinstance(files[dest], bytes) else files[dest].read_bytes())
    if LOOKS.exists():
        shutil.rmtree(LOOKS)
    (LOOKS).mkdir(parents=True)
    (LOOKS / "pack.mcmeta").write_text(json.dumps({"pack": {"description": "Scene Engine looks (made by scene.py)", "min_format": 84, "max_format": 999}}), encoding="utf-8")
    for dest, f in files.items():
        (LOOKS / dest).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(f, bytes):
            (LOOKS / dest).write_bytes(f)
        else:
            shutil.copy(f, LOOKS / dest)
    return USERNAMES[model][0], (h.hexdigest()[:12] if files else "")


def use_looks_pack():
    """Turn the looks pack on in the game's options (before the game starts)."""
    opt = RUN / "options.txt"
    line = 'resourcePacks:["vanilla","file/scene-engine-looks"]'
    if opt.exists():
        lines = [l for l in opt.read_text(encoding="utf-8").splitlines() if not l.startswith("resourcePacks:")]
        opt.write_text("\n".join(lines + [line]) + "\n", encoding="utf-8")
    else:
        RUN.mkdir(parents=True, exist_ok=True)
        opt.write_text(line + "\n", encoding="utf-8")


# ------------------------------------------------------------------ the game process
# Windows: the mod writes its own process id to run/scene-engine/game.pid (Inbox.java). That is checked with the
# Windows API (cheap enough for every 2 seconds while a scene records, unlike starting PowerShell to search command
# lines). macOS: pgrep finds the game by the scene.home=... mark that build.gradle puts on its command line.
GAME_PID = ENGINE / "game.pid"


def _win_kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    k.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    return ctypes, wintypes, k


def _win_process(pid):
    """(alive, image file name, creation time as a Unix timestamp) for a Windows process id."""
    ctypes, wintypes, k = _win_kernel32()
    h = k.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5, "", 0.0   # 5 = access denied: it exists but belongs to someone else
    try:
        code = wintypes.DWORD()
        alive = bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        name = ntpath.basename(buf.value) if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
        t = [wintypes.FILETIME() for _ in range(4)]
        created = 0.0
        if k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            created = ((t[0].dwHighDateTime << 32 | t[0].dwLowDateTime) - 116444736000000000) / 1e7
        return alive, name, created
    finally:
        k.CloseHandle(h)


def pid_alive(pid):
    if WIN:
        return _win_process(pid)[0]
    try:
        os.kill(int(pid), 0)    # (on Windows os.kill would end the process instead of testing it)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill(pid, tree=False, hard=False):
    """End a process. Windows: taskkill (/T = with everything it started). macOS: a signal to the process, or to its
    whole process group with tree=True (the game is started in a group of its own)."""
    if WIN:
        subprocess.run(["taskkill", "/F"] + (["/T"] if tree else []) + ["/PID", str(int(pid))], capture_output=True)
        return
    try:
        if tree:
            os.killpg(int(pid), signal.SIGTERM)
        else:
            os.kill(int(pid), signal.SIGKILL if hard else signal.SIGTERM)
    except (ProcessLookupError, PermissionError, ValueError):
        pass


def keep_awake(pid):
    """Keep the computer from sleeping while the process runs (the Mac's caffeinate -w; on Windows a small helper
    that holds SetThreadExecutionState until the process ends)."""
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if WIN:
        helper = ("import ctypes,sys\n"
                  "k=ctypes.WinDLL('kernel32')\n"
                  "k.SetThreadExecutionState(0x80000003)\n"   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
                  "k.OpenProcess.restype=ctypes.c_void_p\n"
                  "h=k.OpenProcess(0x00100000,False,int(sys.argv[1]))\n"   # SYNCHRONIZE
                  "k.WaitForSingleObject.argtypes=(ctypes.c_void_p,ctypes.c_uint32)\n"
                  "h and k.WaitForSingleObject(h,0xFFFFFFFF)\n")
        flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([sys.executable, "-c", helper, str(pid)], creationflags=flags, **quiet)
    elif shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-dimsu", "-w", str(pid)], start_new_session=True, **quiet)


def game_pids():
    if WIN:
        try:
            pid = int(GAME_PID.read_text(encoding="utf-8").split()[0])
        except (OSError, ValueError, IndexError):
            return []
        alive, name, created = _win_process(pid)
        # a process id can be reused after the game is gone: it must be a java process started before the file
        ours = alive and name.lower().startswith("java") and created <= GAME_PID.stat().st_mtime + 2
        return [pid] if ours else []
    r = subprocess.run(["pgrep", "-f", MARK], capture_output=True, text=True)
    return [int(p) for p in r.stdout.split()]


def game_running():
    return bool(game_pids())


def lock_is_ours():
    # this process's own lock: two sessions using the same engine folder used to both pass the folder-only check,
    # run at once and kill each other's game (11-30: river Short runs + kit test runs)
    return LOCK.exists() and LOCK.read_text(encoding="utf-8").startswith(f"scene-engine scene.py {ROOT} (pid {os.getpid()})")


def take_lock(wait_min=0):
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    waited = 0
    while True:
        if lock_is_ours():
            return
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"scene-engine scene.py {ROOT} (pid {os.getpid()}) since {time.strftime('%H:%M:%S')}\n".encode())
            os.close(fd)
            return
        except FileExistsError:
            holder = LOCK.read_text(encoding="utf-8").strip() if LOCK.exists() else "?"
            m = re.match(r"scene-engine scene\.py .* \(pid (\d+)\)", holder)
            if m and not game_running():   # left behind by a scene.py that was killed: take it over
                if not pid_alive(int(m.group(1))):
                    say(f"removing a stale lock: {holder}")
                    LOCK.unlink(missing_ok=True)
                    continue
            if waited >= wait_min * 60:
                raise SystemExit(f"another game is running (lock {LOCK}: {holder}). Try again later, or use --wait-lock MINUTES.")
            if waited == 0:
                say(f"waiting for the game lock: {holder}")
            time.sleep(10)
            waited += 10


def release_lock():
    if lock_is_ours():
        LOCK.unlink()


def gradle_cmd():
    """The project's Gradle wrapper. Windows: gradlew.bat through cmd, run in the engine folder (cwd), so a path with
    spaces never goes through cmd's quoting. macOS: ./gradlew."""
    return ["cmd", "/c", ".\\gradlew.bat"] if WIN else [str(ROOT / "gradlew")]


def new_group():
    """Start the game in a process group of its own, so stopping it takes Gradle and the game together."""
    return {"creationflags": 0x00000200} if WIN else {"start_new_session": True}   # CREATE_NEW_PROCESS_GROUP


def start(args=None, quiet=False, username="Actor", looks="", shaders=False):
    state_file = ENGINE / "game.json"
    want = {"username": username, "looks": looks, "shaders": shaders}
    if game_running():
        have = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
        if have == want:
            if not quiet:
                say("game: already running")
            return
        say("game: restarting (skins, textures or shaders changed)")
        stop(None)
    j = java_home()
    if not j or not flashback_jar():
        raise SystemExit(f"not set up yet: run `{PYCMD} tools/scene.py setup` first")
    if flashback_old():
        say(f"note: {flashback_jar().name} is older than {FLASHBACK_TESTED}, which this engine is written for: run `{PYCMD} tools/scene.py setup` if the start fails")
    take_lock(getattr(args, "wait_lock", 0) or 0)
    INBOX.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, JAVA_HOME=str(j))
    gradle_home = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
    first = not (gradle_home / "caches" / "fabric-loom" / props()["minecraft_version"]).is_dir()
    say("game: starting" + (" (this first start downloads Minecraft and the build tools: a few minutes)" if first else "") + " ...")
    log = open(GAME_LOG, "w")
    use_looks_pack()
    set_shaders(shaders)
    ENGINE.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(want), encoding="utf-8")
    GAME_PID.unlink(missing_ok=True)
    p = subprocess.Popen(gradle_cmd() + ["--console=plain", "runClient", f"-Pusername={username}"], cwd=ROOT, env=env, stdout=log,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **new_group())
    (ENGINE / "gradle.pid").write_text(str(p.pid))
    keep_awake(p.pid)   # the computer must not sleep while the game runs
    t0 = time.time()
    while True:
        time.sleep(2)
        text = GAME_LOG.read_text(encoding="utf-8", errors="ignore")
        if "SceneEngine: watching" in text:
            say(f"game: ready after {time.time() - t0:.0f} s")
            return
        fatal = next((m for m in ("BUILD FAILED", "Incompatible mods found", "Mod resolution failed", "Could not execute entrypoint",
                                  "---- Minecraft Crash Report", "Exception in thread \"main\"") if m in text), None)
        if fatal and p.poll() is None:   # the game shows an error window and would wait there forever
            for pid in game_pids():
                kill(pid, hard=True)
            kill(p.pid, tree=True)
        if p.poll() is not None or fatal:
            release_lock()
            tail = "\n".join(text.splitlines()[-25:])
            raise SystemExit(f"game: failed to start. Last lines of {GAME_LOG}:\n{tail}")
        if time.time() - t0 > 30 * 60:
            stop(None)
            raise SystemExit(f"game: not ready after 30 minutes, see {GAME_LOG}")


def stop(_args=None):
    if game_running():
        INBOX.mkdir(parents=True, exist_ok=True)
        (INBOX / "QUIT").write_text("")
        t0 = time.time()
        while game_running() and time.time() - t0 < 60:
            time.sleep(2)
        if game_running():
            for pid in game_pids():
                kill(pid)
            time.sleep(3)
        (INBOX / "QUIT").unlink(missing_ok=True)
    gp = ENGINE / "gradle.pid"
    if gp.exists():
        try:
            pid = int(gp.read_text(encoding="utf-8"))
        except ValueError:
            pid = None
        if pid and (not WIN or pid_alive(pid)):   # Windows: a dead id may already belong to something else
            kill(pid, tree=True)
        gp.unlink()
    GAME_PID.unlink(missing_ok=True)
    release_lock()
    say("game: stopped")


def status(_args):
    say("game: running" if game_running() else "game: not running")
    say(f"lock: {LOCK.read_text(encoding='utf-8').strip()}" if LOCK.exists() else "lock: free")
    waiting = sorted(p.name for p in INBOX.glob("*.json")) if INBOX.is_dir() else []
    say(f"inbox: {', '.join(waiting) if waiting else 'empty'}")
    for st in sorted(GAME_OUT.glob("*/status.json")) if GAME_OUT.is_dir() else []:
        s = json.loads(st.read_text(encoding="utf-8"))
        say(f"  {s['plan']}: {s['state']}" + (f" ({s.get('error') or s.get('note')})" if s.get("error") or s.get("note") else ""))


# ------------------------------------------------------------------ filming in a copy of a real map ("stage": {"type": "world"})
SAVES = RUN / "saves"
MAP_PREFIX = "scene-world-"
MAP_TRIM, MAP_WARN, MAP_CHUNKS = 300e6, 1e9, 16     # over 300 MB only the chunks around "at" are copied: this far each way
DIMENSION_DIRS = {"overworld": (".", "dimensions/minecraft/overworld"),     # before 26.x, and from 26.x on
                  "nether": ("DIM-1", "dimensions/minecraft/the_nether"), "end": ("DIM1", "dimensions/minecraft/the_end")}


def map_files(save, stage):
    """What to copy of a save: ([(path inside the save, bytes)], bytes of the whole save, chunk radius or None = all of it)."""
    every = []
    for folder, _, names in os.walk(save):
        for n in names:
            if n != "session.lock":      # a game that has the save open holds this one
                f = Path(folder) / n
                every.append((f.relative_to(save), f.stat().st_size))
    total, want = sum(b for _, b in every), stage.get("regions")
    if want is False or (want is None and total <= MAP_TRIM):
        return every, total, None
    radius = MAP_CHUNKS if want is None or want is True else int(want)
    cx, cz = map_chunk(stage)
    here = DIMENSION_DIRS[map_dimension(stage)]

    def keep(rel):
        m = re.fullmatch(r"([rc])\.(-?\d+)\.(-?\d+)\.mc[ac]", rel.name)
        if m and rel.parent.name in ("region", "entities", "poi"):
            side = 32 if m[1] == "r" else 1      # r.X.Z.mca holds 32 x 32 chunks, c.X.Z.mcc one very big chunk
            return rel.parent.parent.as_posix() in here and all(
                int(v) * side <= c + radius and int(v) * side + side - 1 >= c - radius for v, c in ((m[2], cx), (m[3], cz)))
        return (rel.as_posix() == "level.dat" or rel.parts[0] in ("data", "datapacks", "generated")
                or (rel.parts[0] in ("dimensions", "DIM-1", "DIM1") and "data" in rel.parts[1:-1]))
    return [(rel, b) for rel, b in every if keep(rel)], total, radius


def map_chunk(stage):
    return int(stage["at"][0] // 16), int(stage["at"][-1] // 16)


def map_dimension(stage):
    dim = str(stage.get("dimension", "overworld")).lower().replace("minecraft:", "").replace("the_", "")
    if dim not in DIMENSION_DIRS:
        raise SystemExit(f'stage "dimension" must be overworld, nether or end, not "{stage["dimension"]}"')
    return dim


def map_save(name, d, base):
    """Check a "world" stage and give the plan the name of the copy. Returns the save folder (which is only ever read)."""
    stage = d["stage"]
    if not stage.get("save"):
        raise SystemExit(f'{name}: a "world" stage needs "save": the folder of the map to film in')
    save = (base / stage["save"]).resolve()
    if not (save / "level.dat").is_file():
        raise SystemExit(f"{name}: no Minecraft save at {save} (it has no level.dat)")
    if not (isinstance(stage.get("at"), list) and len(stage["at"]) in (2, 3)):
        raise SystemExit(f'{name}: a "world" stage needs "at": [x, z] or [x, y, z], the spot on the map where the scene is')
    map_dimension(stage)
    d["world"] = MAP_PREFIX + re.sub(r"[^A-Za-z0-9_-]", "_", name)
    dest = (SAVES / d["world"]).resolve()
    if dest == save or dest in save.parents or save in dest.parents:
        raise SystemExit(f"{name}: {save} is the place for the copy itself; give the original map")
    return save


def copy_map(job, quiet=False):
    """A fresh copy of the map in run/saves for this take (every take changes it: mobs, builds, time)."""
    stage, dest = job.d["stage"], SAVES / job.d["world"]
    drop_map(job)
    files, total, radius = map_files(job.save, stage)
    size = sum(b for _, b in files)
    if not quiet:
        say(f"  map: copying {job.save.name}, {size / 1e6:.0f} MB"
            + (f" of {total / 1e6:.0f} MB (only the chunks within {radius} of \"at\")" if radius is not None else ""))
        if size > MAP_WARN:
            say('  map: WARNING: that is over 1 GB for every take. Leave "regions": false out of the stage to copy only the part around "at"'
                if radius is None else '  map: WARNING: that is over 1 GB for every take. A smaller number in "regions" (chunks around "at") copies less')
        cx, cz = map_chunk(stage)
        spot = {(p + "/" if p != "." else "") + f"region/r.{cx // 32}.{cz // 32}.mca" for p in DIMENSION_DIRS[map_dimension(stage)]}
        if not any(rel.as_posix() in spot for rel, _ in files):
            say(f'  map: WARNING: the save has nothing at "at" {stage["at"]}: check the coordinates')
    SAVES.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(SAVES).free
    if free < size + 2e9:
        raise RuntimeError(f"not enough disk space to copy the map ({size / 1e9:.1f} GB, {free / 1e9:.1f} GB free)")
    for rel, _ in files:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(job.save / rel, dest / rel)
        except PermissionError:
            raise RuntimeError(f"can't read {job.save / rel}: is the map open in a game? Close it first")


def drop_map(job):
    """Delete the copy, and nothing else."""
    dest = SAVES / job.d.get("world", "")
    if not job.save or not dest.name.startswith(MAP_PREFIX):
        return
    for _ in range(20):      # the game can take a moment to let go of the files
        shutil.rmtree(dest, ignore_errors=True)
        if not dest.exists():
            return
        time.sleep(0.5)
    say(f"  map: couldn't delete the copy {dest} (still in use?); the next run of this plan does")


# ------------------------------------------------------------------ running plans
def run_step(plan_file, name, step, limit_s):
    """Copy the plan into the inbox as <name>.<step>.json and wait for its status. Returns (ok, error)."""
    st = GAME_OUT / name / "status.json"
    st.unlink(missing_ok=True)
    dropped = INBOX / f"{name}.{step}.json"
    for old in (ENGINE / "failed" / dropped.name, ENGINE / "done" / dropped.name):
        old.unlink(missing_ok=True)
    written = video_bytes(name)
    shutil.copy(plan_file, dropped)
    last, last_change, quiet = None, time.time(), limit_s
    while True:
        time.sleep(2)
        if not game_running():
            return False, "the game closed unexpectedly (see run/scene-engine/game.log)"
        if st.exists():
            try:
                s = json.loads(st.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if s["state"] != last:
                last, last_change = s["state"], time.time()
                say(f"  {name}: {s['state']}")
            if s["state"] == "done":
                return True, None
            if s["state"] == "failed":
                return False, s.get("error", "failed")
        now = video_bytes(name) if step == "export" else written
        if now != written:      # a video is growing. Once that has been seen, 5 quiet minutes mean the export hangs
            written, last_change, quiet = now, time.time(), min(limit_s, 300)
        failed_copy = ENGINE / "failed" / dropped.name
        if failed_copy.exists() and not st.exists():   # the game rejected it before writing a status (e.g. a bad plan)
            return False, f"the game rejected the plan (see {GAME_LOG})"
        if last is None and not dropped.exists() and time.time() - last_change > 60:
            return False, "the plan left the inbox but no status appeared within a minute"
        if time.time() - last_change > quiet:
            return False, f"stuck for {quiet // 60} minutes at '{last or 'waiting in the inbox'}'"


def video_bytes(name):
    total = 0
    for f in (GAME_OUT / name).glob("*.mp4"):
        try:
            total += f.stat().st_size
        except OSError:      # replaced at this very moment
            pass
    return total


def crashed(err):
    return "stuck" in (err or "") or "closed" in (err or "")


def tool(script, *args, background=False):
    """Run one of the tools next to this file. In the background it gets a low priority, so the game stays fast."""
    cmd, extra = [sys.executable, str(ROOT / "tools" / script)] + [str(a) for a in args], {}
    if background and WIN:
        extra["creationflags"] = 0x00004000      # BELOW_NORMAL_PRIORITY_CLASS (its ffmpeg inherits it)
    elif background and shutil.which("nice"):
        cmd = ["nice", "-n", "10"] + cmd
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=dict(os.environ, PYTHONUTF8="1"), **extra)


def read_json(f, default=None):
    try:
        return json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(f, data):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return f


def sync(src, dst, skip=()):
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.is_file() and f.name not in skip:
            new, old = f.stat(), (dst / f.name).stat() if (dst / f.name).exists() else None
            if not old or old.st_size != new.st_size or abs(old.st_mtime - new.st_mtime) > 2:
                shutil.copy2(f, dst / f.name)


def move(src, dst):
    """Move a file over whatever is there: instant on the same drive, a copy to another one (--out)."""
    try:
        os.replace(src, dst)
    except OSError:
        part = dst.with_name(dst.name + ".part")
        shutil.copy2(src, part)
        os.replace(part, dst)
        src.unlink()


def playable(mp4):
    """A finished video: one that was cut off by a crash has no index, and ffprobe can't read it."""
    if not mp4.exists():
        return False
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return r.returncode == 0 and float(r.stdout.strip()) > 0
    except ValueError:
        return False


def forget(*names):
    """Take these plans out of the game's folders: a game that starts again would pick up the plan it died on by
    itself, at the same time as our own new try."""
    for n in names:
        for folder in (ENGINE / "running", INBOX):
            for step in ("record", "export"):
                (folder / f"{n}.{step}.json").unlink(missing_ok=True)


def restart(*names):
    say("  restarting the game ...")
    have = read_json(ENGINE / "game.json", {})
    stop(None)
    forget(*names)
    start(None, quiet=True, username=have.get("username", "Actor"), looks=have.get("looks", ""), shaders=have.get("shaders", False))


PREVIEW_SCALE, PREVIEW_FPS = 4, 10


def small(c):
    """a camera (or the plan's export block) at preview size: a quarter of the width and height, 10 fps"""
    c = dict(c)
    for k in ("width", "height"):
        if c.get(k):
            c[k] = max(16, int(c[k]) // PREVIEW_SCALE // 2 * 2)
    if c.get("fps"):
        c["fps"] = PREVIEW_FPS
    return c


def preview_plan(path, d):
    """the same plan with a light export: no shaders, quarter size, 10 fps"""
    p = json.loads(json.dumps(d))
    x = p.get("export", {})
    p["export"] = {**x, "shaders": False, "width": max(16, int(x.get("width", 1080)) // PREVIEW_SCALE // 2 * 2),
                   "height": max(16, int(x.get("height", 1920)) // PREVIEW_SCALE // 2 * 2), "fps": PREVIEW_FPS}
    p["cameras"] = [small(c) for c in p.get("cameras", [])]
    return write_json(ENGINE / "expanded" / f"{path.stem}.preview.json", p)


def contact_sheets(gout, dest, cams):
    """move the preview videos to out/<name>/preview/ and lay 8 evenly spaced frames of each side by side"""
    # a sheet still open in a viewer (or a slow Windows delete) can leave the folder behind: that's fine, files are replaced
    shutil.rmtree(dest, ignore_errors=True)
    for k in range(20):
        try:
            dest.mkdir(parents=True, exist_ok=True)
            break
        except OSError:
            if k == 19:
                raise
            time.sleep(0.25)
    for c in cams:
        mp4 = dest / f"{c['name']}.mp4"
        move(gout / mp4.name, mp4)
        info = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(mp4)], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
        dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
        if dur <= 0:
            continue
        sheet = dest / f"{c['name']}_sheet.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-vf", f"fps=8/{dur:.3f},scale=270:-2,tile=8x1",
                        "-frames:v", "1", "-q:v", "3", str(sheet)], capture_output=True)
        times = ", ".join(f"{dur * (k + 0.5) / 8:.1f}" for k in range(8))
        say(f"  preview {c['name']}: {sheet}  (frames at {times} s)")
    say("  look at every sheet: subject in frame, nothing blocking the view (trees, walls, the player's back), props where "
        "they should be. Fix cameras in out/<name>/cameras.json and --preview again; real export only once they're right.")


def load_plan(p):
    """Read a plan and make it ready for the game: visuals and moves worked out, skins with full paths, a map's copy named."""
    src = Path(p).resolve()
    try:
        d = json.loads(src.read_text(encoding="utf-8"))
        cams = d.get("cameras", [])
    except Exception as e:
        raise SystemExit(f"can't read plan {p}: {e}")
    rewritten = not d.get("name")      # the mod would take the name from the inbox file, "x.record"
    name = d["name"] = d.get("name") or src.stem
    for i, c in enumerate(cams):
        c.setdefault("name", f"cam{i + 1}")      # as the mod names them
    if d.get("looks"):      # looks paths are relative to the plan's own folder, also in the worked-out copy
        lk = d["looks"]
        if lk.get("skin"):
            lk["skin"] = str((src.parent / lk["skin"]).resolve())
        if lk.get("people"):
            lk["people"] = {k: str((src.parent / (v["skin"] if isinstance(v, dict) else v)).resolve()) for k, v in lk["people"].items()}
        if lk.get("textures"):
            lk["textures"] = {k: str((src.parent / v).resolve()) for k, v in lk["textures"].items()}
    check_cast(name, d)
    for c in d.get("cast") or []:
        if c.get("skin"):
            c["skin"] = str((src.parent / c["skin"]).resolve())
    save = None
    if (d.get("stage") or {}).get("type") == "world":
        save, rewritten = map_save(name, d, src.parent), True
    elif d.get("world") and not str(d["world"]).startswith("scene-"):
        raise SystemExit(f'{name}: "world" must start with "scene-" (the game deletes and rebuilds that save)')
    if d.get("visuals") or any("move" in c for c in cams):   # ready-made visuals + camera moves (tools/visuals.py, tools/moves.py)
        sys.path.insert(0, str(ROOT / "tools"))
        import visuals
        d, rewritten = visuals.expand(d), True
    path = write_json(ENGINE / "expanded" / f"{name}.json", d) if rewritten else src
    return SimpleNamespace(src=src, path=path, name=name, d=d, save=save, out=None, gout=GAME_OUT / name, only=None, windows={},
                           checks=[], record="-", export="-", smooth="-", videos=[], error="", told=False, seconds=0.0)


def check_cast(name, d):
    """Mistakes in "cast" that would otherwise only show up halfway through a recording."""
    ids = [c.get("id") for c in d.get("cast") or []]
    if not all(ids) or len(set(ids)) != len(ids) or "player" in ids:
        raise SystemExit(f'{name}: every "cast" member needs an "id" of its own ("player" is the main player)')
    names = [str(c.get("name", c["id"])) for c in d.get("cast") or []]
    for n in names:
        if not 1 <= len(n) <= 16 or re.fullmatch(r"Actor\d+", n) or names.count(n) > 1:
            raise SystemExit(f'{name}: cast name "{n}": 1 to 16 characters, not Actor<number>, and different for everyone')
    for a in d.get("actions", []) if ids else []:
        if a.get("who") and a.get("do") in ("walk", "sprint") and len(a.get("to") or []) != 3:
            raise SystemExit(f'{name}: a {a["do"]} needs "to": [x, y, z]: {json.dumps(a)}')
        for key in ("who", "with", "winner"):          # "with" may also be a mob: a logged label or a type
            mob = key != "who" and ("#" in str(a.get(key)) or str(a.get(key)) in d.get("watch", []))
            if key in a and not mob and a[key] not in ids + ["player"]:
                raise SystemExit(f'{name}: "{key}": "{a[key]}" is not in the cast ({", ".join(ids)}): {json.dumps(a)}')


# ------------------------------------------------------------------ what an edit uses
EDIT_MARGIN = 20       # ticks kept on each side of a shot, for whips and small changes to the cut


def edit_needs(files, out_root, quiet=False):
    """{scene: {camera: [(from, to), ...] in scene ticks, or None = the whole video}} for these edit.json files."""
    sys.path.insert(0, str(ROOT / "tools"))
    import edit
    needs = {}
    for f in files:
        f = Path(f).resolve()
        cfg = read_json(f)
        if not isinstance(cfg, dict) or not cfg.get("shots"):
            raise SystemExit(f"--edit: can't read {f} (or it has no shots)")
        shots, words, starts = cfg["shots"], read_json(f.parent / (cfg.get("words") or "words.json")), None
        try:      # when each shot starts and the last one ends, in seconds of the voice
            if not words:
                raise ValueError("no words.json yet: edit.py makes it")
            starts = [0.0 if k == 0 else float(s["at"]) if isinstance(s.get("at"), (int, float)) else edit.phrase_time(words, s["at"])
                      for k, s in enumerate(shots)]
            starts.append((edit.dur(f.parent / cfg["voice"]) if (f.parent / cfg["voice"]).exists() else words[-1]["t1"] + 0.5)
                          + float(cfg.get("tail", 0.35)))
        except (Exception, SystemExit) as e:
            starts = None
            if not quiet:
                say(f"edit {f.name}: can't time its shots ({e}); exporting its cameras in full")
        for k, s in enumerate(shots):
            views = [(s.get("src"), s.get("start", 0))]
            for v in (s.get("band"), s.get("split")):       # both as "scene/cam" or as {"src": ..., "start": ...}
                if v:
                    v = v if isinstance(v, dict) else {"src": v}
                    views.append((v.get("src"), v.get("start", s.get("start", 0))))
            for src, anchor in views:
                if not isinstance(src, str) or "/" not in src:      # none, or a clip from outside
                    continue
                scene, cam = src.split("/", 1)
                span = shot_ticks(edit, out_root / scene, anchor, (starts[k + 1] - starts[k]) * float(s.get("speed", 1))) if starts else None
                cams = needs.setdefault(scene, {})
                cams[cam] = None if span is None or cams.get(cam, ()) is None else cams.get(cam, []) + [span]
    return needs


def shot_ticks(edit, folder, anchor, seconds):
    """The scene ticks a shot shows, or None if that can't be told (no recording yet, an event that isn't in the log)."""
    try:
        sc = edit.Scene(folder)
        rec, off = sc.rec_at(anchor)
        row = min(sc.rows, key=lambda r: abs(r[1] - rec))
        first = row[0] + (rec - row[1]) + off * 20
        return int(first) - EDIT_MARGIN, int(first + seconds * 20) + EDIT_MARGIN + 1
    except (Exception, SystemExit):
        return None


def trim(c, spans, log):
    """Narrow a camera's from/to to what the edit shows (one range per camera: starting another export costs seconds)."""
    if not spans:
        return c
    rows = log["player"]["rows"]
    lo = c.get("from", rows[0][0] - (rows[0][1] - max(0, log["lead"] - 10)))      # what a camera without from/to covers (Exporter.java)
    hi = c.get("to", rows[-1][0] + 10)
    a, b = max(lo, min(s[0] for s in spans)), min(hi, max(s[1] for s in spans))
    return {**c, "from": int(a), "to": int(b)} if b - a >= 10 else c


# ------------------------------------------------------------------ one plan: record, export, check
def record(job, args, begin):
    """Record a plan (again if the timing drifted or the game died). begin() makes sure the right game is running."""
    ticks, slow = sum(job.d.get(k, v) for k, v in (("warmup", 60), ("lead", 20), ("length", 0), ("tail", 20))), job.d.get("slow", [])
    for w in ([slow] if isinstance(slow, dict) else slow):   # "slow" windows take (20 / rate) times longer in real time
        ticks += int((w["to"] - w["from"]) * (20 / w.get("rate", 4) - 1))
    ok, err = False, "not recorded"
    begin()
    try:
        for take in range(1, args.retakes + 1):
            if job.save:
                copy_map(job, quiet=take > 1)
            ok, err = run_step(job.path, job.name, "record", 300 + ticks // 20 * 4)
            if not ok:
                say(f"  record failed: {err}")
                if crashed(err):
                    restart(job.name)
                    continue
                break
            t = tool("check_timing.py", job.gout / "log.json")
            say("  " + t.stdout.strip())
            if t.returncode == 0:
                break
            ok, err = False, 'the timing drifted in every take (a busy machine, or a scene that needs a "slow" window)'
            if take < args.retakes:
                say("  retake: the machine was too busy and the game ran unevenly")
    except (RuntimeError, OSError) as e:      # the map couldn't be copied
        ok, err = False, str(e)
        say(f"  record failed: {err}")
    finally:
        drop_map(job)
    if not ok:
        job.record, job.error = "FAILED", err
        return
    for f in ("replay.zip", "log.json"):
        shutil.copy2(job.gout / f, job.out / f)
    job.record = "ok"
    log = read_json(job.out / "log.json", {})
    tell_events(job, log)
    problems = log.get("problems", [])
    for p in problems[:15]:
        say(f"  PROBLEM: {p}")
    if len(problems) > 15:
        say(f'  ... and {len(problems) - 15} more ("problems" in {job.out / "log.json"})')


def tell_events(job, log):
    if not job.told:
        job.told = True
        for e in log.get("events", []):
            say(f"    t={e.get('t')} {e.get('name')}")


def work_out_cameras(job):
    """The cameras to export, as the game gets them: "frame" cameras aimed with the log, all of them trimmed to the edit."""
    override = job.out / "cameras.json"               # camera overrides go in out/<name>/cameras.json
    cams = json.loads(override.read_text(encoding="utf-8")) if override.exists() else job.d.get("cameras", [])
    if job.only is not None:                          # --cameras, --edit, --resume: export just these, keep the other videos
        unknown = job.only - {c["name"] for c in cams}
        if unknown:
            raise ValueError(f"no camera called {', '.join(sorted(unknown))} (there are: {', '.join(c['name'] for c in cams)})")
        cams = [c for c in cams if c["name"] in job.only]
    if not cams:
        raise ValueError("no cameras to export")
    if any("frame" in c for c in cams):               # "frame" cameras: worked out from where things really were
        base = write_json(ENGINE / "expanded" / f"{job.name}.cameras.json", cams)
        fc = tool("frame_cameras.py", job.path, job.gout / "log.json", job.gout / "cameras.json", "--base", base)
        if fc.returncode != 0:
            raise ValueError("frame cameras: " + (fc.stderr.strip() or "failed")[-400:])
        say("  " + (fc.stderr.strip() + "\n  " if fc.stderr.strip() else "") + fc.stdout.strip())
        cams = json.loads((job.gout / "cameras.json").read_text(encoding="utf-8"))
    if job.windows:
        log = json.loads((job.gout / "log.json").read_text(encoding="utf-8"))
        cams = [trim(c, job.windows.get(c["name"]), log) for c in cams]
    return cams


def export(job, args, pool, begin):
    """Export a plan's cameras, with a second try for the missing ones if the game dies, and queue the checks."""
    out, gout, preview = job.out, job.gout, args.preview
    gout.mkdir(parents=True, exist_ok=True)
    for f in ("replay.zip", "log.json"):              # export only: bring the recording to the game side
        if not (gout / f).exists() and (out / f).exists():
            shutil.copy2(out / f, gout / f)
    if not (gout / "log.json").exists():
        raise ValueError("no recording yet: run it without --export first")
    used = work_out_cameras(job)
    begin()                                           # only now: a mistake in the cameras doesn't need the game
    names = {c["name"] for c in used}
    for n in sorted(names):
        real, mine = gout / f"{n}.mp4", out / f"{n}.mp4"
        if preview and real.exists() and not mine.exists():     # a preview never touches the real videos: older versions of this
            move(real, mine)                          # tool left some on the game's side only, bring those to safety
        real.unlink(missing_ok=True)
    path = preview_plan(job.path, job.d) if preview else job.path
    left = [small(c) for c in used] if preview else used
    for attempt in (1, 2):
        write_json(gout / "cameras.json", left)
        ok, err = run_step(path, job.name, "export", 600 + 180 * len(left))
        if not ok:
            say(f"  export failed: {err}")
        if ok or not crashed(err):
            break
        left = [c for c in left if not playable(gout / f"{c['name']}.mp4")]
        ok = not left                                 # it died after the last one
        if ok or attempt == 2:
            stop(None)                                # the next plan starts the game again
            forget(job.name)
            break
        say(f"  trying once more: {', '.join(c['name'] for c in left)}")
        restart(job.name)
    write_json(gout / "cameras.json", used)
    done = [c for c in used if playable(gout / f"{c['name']}.mp4")]
    for c in used:
        if c not in done:                             # cut off by a crash: it mustn't pass for a finished video
            (gout / f"{c['name']}.mp4").unlink(missing_ok=True)
    if ok and len(done) < len(used):
        ok, err = False, "the game finished without a video for " + ", ".join(c["name"] for c in used if c not in done)
        say(f"  export failed: {err}")
    job.export = "FAILED" if not ok else "preview" if preview else "ok"
    job.error = "" if ok else err
    if preview or not done:
        if done:
            contact_sheets(gout, out / "preview", done)
        return
    # what did come out is kept, also from an export that failed halfway: --resume then only does the rest
    for c in done:
        move(gout / f"{c['name']}.mp4", out / f"{c['name']}.mp4")
    sync(gout, out, skip=("replay.zip", "log.json", "cameras.json"))
    job.videos = [c["name"] for c in done]
    # what the editor needs to find moments in the videos: the plan and the cameras as exported
    shutil.copy2(job.path, out / "plan.json")
    kept = [c for c in read_json(out / "cameras_used.json", []) if c["name"] not in names and (out / f"{c['name']}.mp4").exists()]
    write_json(out / "cameras_used.json", kept + done)    # the cameras left alone stay listed for the editor
    keep = {c["name"] for c in kept}
    write_json(out / "smooth.json", [r for r in read_json(out / "smooth.json", []) if Path(r["video"]).stem in keep])
    shutil.rmtree(out / "frames", ignore_errors=True)
    # the still frames and the smoothness check take longer than the export: they run while the game films the next plan
    if not args.no_check:
        job.smooth = "running"
        job.checks = [pool.submit(tool, "check_smooth.py", "--json", out / f"{n}.mp4", background=True) for n in job.videos]
    if not args.no_frames:
        pool.submit(tool, "frames.py", out, background=True)


def finish_checks(job):
    """Wait for a plan's smoothness checks (frozen frames, backward steps, camera lurches), print them and write out/<name>/smooth.json."""
    sys.path.insert(0, str(ROOT / "tools"))
    import check_smooth
    res, broken = [], ""
    for c in job.checks:
        sm = None
        try:
            sm = c.result()
            res += json.loads(sm.stdout)
        except Exception as e:
            broken = (sm.stderr.strip()[-300:] if sm else "") or str(e) or "no output"
    write_json(job.out / "smooth.json", read_json(job.out / "smooth.json", []) + res)
    for r in res:
        say(f"  {job.name}: smooth: " + check_smooth.line(r).replace(str(job.out) + os.sep, ""))
    if broken:
        say(f"  {job.name}: smooth: check failed to run: {broken}")
    bad = [Path(r["video"]).stem for r in res if r["verdict"] == "FAIL"]
    job.smooth = "FAIL: " + ", ".join(bad) if bad else "not checked" if broken else "ok"
    return bool(bad)


# ------------------------------------------------------------------ the whole run
def newer(files, than):
    return all(f.exists() and f.stat().st_mtime >= than for f in files)


def plan_work(jobs, args):
    """What each plan still needs: (plans to record, plans to export)."""
    to_record, to_export = [], []
    for j in jobs:
        recording, override = [j.out / "replay.zip", j.out / "log.json"], j.out / "cameras.json"
        asked = j.src.stat().st_mtime
        rec = not args.export and not (args.preview and newer(recording, 0))
        exp = not args.record
        if exp and j.only is not None and not j.only:
            rec = exp = False
            j.export = "not used"
        if args.resume and rec and newer(recording, asked):
            rec, j.record = False, "had it"
        if args.resume and exp and not rec:
            # a video older than its recording shows another take: every event in the new log is at another second
            asked = max([asked] + [Path(f).stat().st_mtime for f in [override, recording[0]] + (args.edit or []) if Path(f).exists()])
            cams = [c["name"] for c in (read_json(override, []) if override.exists() else j.d.get("cameras", []))
                    if j.only is None or c["name"] in j.only]
            todo = [n for n in cams if not newer([(j.out / "preview" if args.preview else j.out) / f"{n}.mp4"], asked)]
            if cams and not todo:
                exp, j.export, j.videos = False, "had it", [] if args.preview else cams
            elif len(todo) < len(cams) and not args.preview:
                j.only = set(todo)
        if rec:
            to_record.append(j)
        if exp:
            to_export.append(j)
    return to_record, to_export


def save_status(jobs, args, begun, over=False):
    """out/run_status.json: how far every plan of this run is. Written after each step, so it's there after a killed run too."""
    rows = [{"plan": j.name, "file": str(j.src), "record": j.record, "export": j.export, "videos": j.videos, "smooth": j.smooth,
             "problems": len(read_json(j.out / "log.json", {}).get("problems", [])), "seconds": round(j.seconds), "error": j.error} for j in jobs]
    f = args.out_root / "run_status.json"
    os.replace(write_json(f.with_suffix(".part"), {"started": begun, "updated": time.strftime("%Y-%m-%d %H:%M:%S"), "finished": over,
                                                   "ok": over and not any(j.error for j in jobs), "plans": rows}), f)
    return rows


def run(args):
    jobs = [load_plan(p) for p in args.plans]
    if len({j.name for j in jobs}) < len(jobs):
        raise SystemExit("two of these plans have the same name: one would overwrite the other's results")
    out_root = args.out_root = Path(args.out).resolve() if args.out else ROOT / "out"
    only = {n.strip() for n in (args.cameras or "").split(",") if n.strip()}
    needs = edit_needs(args.edit, out_root) if args.edit else None
    for j in jobs:
        j.out = out_root / j.name
        j.out.mkdir(parents=True, exist_ok=True)
        if needs is not None:
            j.only = {c for c in needs.get(j.name, {}) if not only or c in only}
        elif only:
            j.only = set(only)
    username, looks = build_looks([(j.path, j.name, j.d) for j in jobs])
    to_record, to_export = plan_work(jobs, args)
    was_running, begun = game_running(), time.strftime("%Y-%m-%d %H:%M:%S")
    if not was_running:
        forget(*[j.name for j in jobs])
    # everything is recorded first: that runs without shaders (lighter), and each switch costs a restart of the game
    shaders = {j.name: not args.preview and bool(j.d.get("export", {}).get("shaders")) for j in jobs}
    now = was_running and not to_record and bool(read_json(ENGINE / "game.json", {}).get("shaders"))
    to_export.sort(key=lambda j: shaders[j.name] != now)
    pool = concurrent.futures.ThreadPoolExecutor(3)
    why = "the run was stopped before this"

    def step(j, what, work, with_shaders):
        t0 = time.time()
        say(f"== {j.name} ({j.src.name}): {what}")
        try:
            work(lambda: start(args, quiet=True, username=username, looks=looks, shaders=with_shaders))
        except (ValueError, OSError) as e:      # this plan can't go on; the others can
            j.error = str(e)
            say(f"  {e}")
            if what == "recording":
                j.record = "FAILED"
            else:
                j.export = "FAILED"
        j.seconds += time.time() - t0
        save_status(jobs, args, begun)

    try:
        for j in to_record:
            step(j, "recording", lambda begin: record(j, args, begin), False)
        if needs is not None:      # everything is recorded now, so the edit's moments can be looked up in the logs
            needs = edit_needs(args.edit, out_root, quiet=True)
        for j in to_export:
            if j.record == "FAILED":
                continue
            j.windows = (needs or {}).get(j.name, {})
            step(j, "preview" if args.preview else "exporting", lambda begin: export(j, args, pool, begin), shaders[j.name])
            tell_events(j, read_json(j.out / "log.json", {}))
            if j.videos:
                say(f"  done: {j.out}  videos: {', '.join(f'{n}.mp4' for n in j.videos)}")
    except SystemExit as e:        # the game doesn't start (any more): the plans that are left get this as their error
        why = str(e)
        say(why)
    except KeyboardInterrupt:
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    finally:
        for j in to_record + to_export:
            if not j.error and (j.record == "-" and j in to_record or j.export == "-" and j in to_export):
                j.error = why
        # only a game of our own: without the lock, the one that is starting belongs to another scene.py
        if not was_running and not args.keep_open and lock_is_ours():
            stop(None)
        for j in to_record:
            if j.save and (SAVES / j.d["world"]).exists():
                drop_map(j)
        save_status(jobs, args, begun)
    waiting = [j for j in jobs if j.checks]
    if waiting:
        say("checking the videos for jumpy motion ...")
    if any([finish_checks(j) for j in waiting]):
        say("  smooth: FAIL above = jumpy or laggy motion a viewer will see. Fix it before editing "
            "(camera keys too far apart or uneven, a prop or entity jumping), then --export again.")
    pool.shutdown(wait=True)      # the still frames
    rows = save_status(jobs, args, begun, over=True)
    wide = max(len(r["plan"]) for r in rows + [{"plan": "plan"}])
    say(f"\n{'plan':{wide}}  record   export    videos  problems   time  smoothness, errors")
    for r in rows:
        say(f"{r['plan']:{wide}}  {r['record']:8} {r['export']:8} {len(r['videos']):>7} {r['problems']:>9} {r['seconds']:>5}s  "
            + (r["error"] or r["smooth"]).strip().splitlines()[0])
    failed = [r["plan"] for r in rows if r["error"]]
    if failed:
        say(f"FAILED: {', '.join(failed)}  (the same command with --resume does only what is missing)")
    return 1 if failed else 0


def main():
    sys.path.insert(0, str(ROOT / "tools"))
    import _pyenv
    _pyenv.reexec()   # run under the engine's own Python (pyenv/, numpy + Pillow) once setup has made it
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    su = sub.add_parser("setup")
    su.add_argument("--shaders", action="store_true", help="also download Iris, Sodium and a free shader pack")
    su.add_argument("--whisper", action="store_true", help="also download the speech-to-text model for word timings")
    sub.add_parser("doctor")
    s = sub.add_parser("start")
    s.add_argument("--wait-lock", type=int, default=0)
    sub.add_parser("stop")
    sub.add_parser("status")
    r = sub.add_parser("run")
    r.add_argument("plans", nargs="+")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--record", action="store_true")
    g.add_argument("--export", action="store_true")
    g.add_argument("--preview", action="store_true", help="quick framing check: no shaders, quarter size, 10 fps, out/<name>/preview/")
    r.add_argument("--retakes", type=int, default=3)
    r.add_argument("--keep-open", action="store_true")
    r.add_argument("--wait-lock", type=int, default=0)
    r.add_argument("--cameras", help="only these cameras (names, comma separated); the other videos stay")
    r.add_argument("--edit", action="append", help="only the cameras and moments this edit.json uses (can be given twice)")
    r.add_argument("--resume", action="store_true", help="skip videos (with --record: recordings) that are newer than their plan")
    r.add_argument("--no-check", action="store_true", help="skip the smoothness check")
    r.add_argument("--no-frames", action="store_true", help="skip the still frames")
    r.add_argument("--out", help="where results go (default: out/ in this project)")
    a = ap.parse_args()
    rc = {"setup": setup, "doctor": doctor, "start": start, "stop": stop, "status": status, "run": run}[a.cmd](a)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
