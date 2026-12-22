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
      --retakes N       record again up to N times if the machine was too busy and the timing drifted (default 3)
      --keep-open       leave the game running afterwards (faster next time; stop it with `stop`)
      --wait-lock MIN   if another game holds the lock, wait up to MIN minutes instead of giving up
  python3 tools/scene.py status              is the game running, who holds the lock, what's in the inbox
  python3 tools/scene.py stop                close the game

How it works: the game runs the mod in watch-folder mode. This script copies each plan into
run/scene-engine/inbox/, waits for run/scene-engine/out/<name>/status.json to say "done" or "failed", checks the
timing, and copies the results to out/<name>/. The game is started with the project's own Gradle ("dev run"): it
downloads Minecraft by itself the first time (about 1 GB with the build tools) and needs no launcher.
Never runs two games at once: it holds a lock file while the game is open (run/.game-lock, or $GAME_LOCK).
On Windows, type `python` where this says `python3`.
"""
import argparse
import hashlib
import json
import ntpath
import os
import platform
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "run"
ENGINE = RUN / "scene-engine"
INBOX = ENGINE / "inbox"
GAME_OUT = ENGINE / "out"
GAME_LOG = ENGINE / "game.log"
JDK = ROOT / "jdk"
LOCK = Path(os.environ.get("GAME_LOCK") or RUN / ".game-lock")
FLASHBACK_TESTED = "0.43.6"          # the Flashback version this engine was tested with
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
    for line in (ROOT / "gradle.properties").read_text().splitlines():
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


def flashback_jar():
    jars = sorted((RUN / "mods").glob("Flashback-*.jar")) if (RUN / "mods").is_dir() else []
    return jars[-1] if jars else None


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
    if flashback_jar():
        say(f"flashback: OK ({flashback_jar().name})")
    else:
        mc = props()["minecraft_version"]
        q = f'game_versions=["{mc}"]&loaders=["fabric"]'.replace('"', "%22").replace("[", "%5B").replace("]", "%5D")
        versions = fetch_json(f"https://api.modrinth.com/v2/project/flashback/version?{q}")
        if not versions:
            raise SystemExit(f"flashback: Modrinth has no Flashback for Minecraft {mc} yet")
        v = next((v for v in versions if v["version_number"] == FLASHBACK_TESTED), versions[0])
        if v["version_number"] != FLASHBACK_TESTED:
            say(f"flashback: {FLASHBACK_TESTED} isn't available for {mc}; using {v['version_number']} (not tested with this engine)")
        f = next(x for x in v["files"] if x["primary"])
        say(f"flashback: downloading {f['filename']} ({f['size'] // 1_000_000} MB) from Modrinth ...")
        download(f["url"], RUN / "mods" / f["filename"], f["hashes"]["sha512"])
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
            f"enableShaders=true\nshaderPack={packs[-1].name}\ndisableUpdateMessage=true\n")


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
    line(fb is not None, f"Flashback in run/mods ({fb.name})" if fb else "Flashback in run/mods", f"{PYCMD} tools/scene.py setup")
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
        say(f"lock: held: {LOCK.read_text().strip()}")
    say("all required parts are in place" if bad == 0 else f"{bad} required part(s) missing")
    return 1 if bad else 0


# ------------------------------------------------------------------ looks: skins, people, custom textures
LOOKS = RUN / "resourcepacks" / "scene-engine-looks"
# The offline player's default skin is picked from its name; these names give a wide-arm and a slim-arm default
# (checked against Minecraft's DefaultPlayerSkin list), whose texture the pack then replaces with the user's skin.
USERNAMES = {"wide": ("Actor", "entity/player/wide/noor"), "slim": ("Actor4", "entity/player/slim/efe")}


def build_looks(plans):
    """Writes the looks resource pack from the plans' "looks" blocks. Returns (username, fingerprint)."""
    import hashlib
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
    h = hashlib.sha1()
    for dest in sorted(files):
        h.update(dest.encode()); h.update(files[dest].read_bytes())
    if LOOKS.exists():
        shutil.rmtree(LOOKS)
    (LOOKS).mkdir(parents=True)
    (LOOKS / "pack.mcmeta").write_text(json.dumps({"pack": {"description": "Scene Engine looks (made by scene.py)", "min_format": 84, "max_format": 999}}))
    for dest, f in files.items():
        (LOOKS / dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, LOOKS / dest)
    return USERNAMES[model][0], (h.hexdigest()[:12] if files else "")


def use_looks_pack():
    """Turn the looks pack on in the game's options (before the game starts)."""
    opt = RUN / "options.txt"
    line = 'resourcePacks:["vanilla","file/scene-engine-looks"]'
    if opt.exists():
        lines = [l for l in opt.read_text().splitlines() if not l.startswith("resourcePacks:")]
        opt.write_text("\n".join(lines + [line]) + "\n")
    else:
        RUN.mkdir(parents=True, exist_ok=True)
        opt.write_text(line + "\n")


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
            pid = int(GAME_PID.read_text().split()[0])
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
    return LOCK.exists() and LOCK.read_text().startswith(f"scene-engine scene.py {ROOT} (pid {os.getpid()})")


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
            holder = LOCK.read_text().strip() if LOCK.exists() else "?"
            import re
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
        have = json.loads(state_file.read_text()) if state_file.exists() else {}
        if have == want:
            if not quiet:
                say("game: already running")
            return
        say("game: restarting (skins, textures or shaders changed)")
        stop(None)
    j = java_home()
    if not j or not flashback_jar():
        raise SystemExit(f"not set up yet: run `{PYCMD} tools/scene.py setup` first")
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
    state_file.write_text(json.dumps(want))
    GAME_PID.unlink(missing_ok=True)
    p = subprocess.Popen(gradle_cmd() + ["--console=plain", "runClient", f"-Pusername={username}"], cwd=ROOT, env=env, stdout=log,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **new_group())
    (ENGINE / "gradle.pid").write_text(str(p.pid))
    keep_awake(p.pid)   # the computer must not sleep while the game runs
    t0 = time.time()
    while True:
        time.sleep(2)
        text = GAME_LOG.read_text(errors="ignore")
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
            pid = int(gp.read_text())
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
    say(f"lock: {LOCK.read_text().strip()}" if LOCK.exists() else "lock: free")
    waiting = sorted(p.name for p in INBOX.glob("*.json")) if INBOX.is_dir() else []
    say(f"inbox: {', '.join(waiting) if waiting else 'empty'}")
    for st in sorted(GAME_OUT.glob("*/status.json")) if GAME_OUT.is_dir() else []:
        s = json.loads(st.read_text())
        say(f"  {s['plan']}: {s['state']}" + (f" ({s.get('error') or s.get('note')})" if s.get("error") or s.get("note") else ""))


# ------------------------------------------------------------------ running plans
def run_step(plan_file, name, step, limit_s):
    """Copy the plan into the inbox as <name>.<step>.json and wait for its status. Returns (ok, error)."""
    st = GAME_OUT / name / "status.json"
    st.unlink(missing_ok=True)
    dropped = INBOX / f"{name}.{step}.json"
    for old in (ENGINE / "failed" / dropped.name, ENGINE / "done" / dropped.name):
        old.unlink(missing_ok=True)
    shutil.copy(plan_file, dropped)
    last, last_change = None, time.time()
    while True:
        time.sleep(2)
        if not game_running():
            return False, "the game closed unexpectedly (see run/scene-engine/game.log)"
        if st.exists():
            try:
                s = json.loads(st.read_text())
            except json.JSONDecodeError:
                continue
            if s["state"] != last:
                last, last_change = s["state"], time.time()
                say(f"  {name}: {s['state']}")
            if s["state"] == "done":
                return True, None
            if s["state"] == "failed":
                return False, s.get("error", "failed")
        failed_copy = ENGINE / "failed" / dropped.name
        if failed_copy.exists() and not st.exists():   # the game rejected it before writing a status (e.g. a bad plan)
            return False, f"the game rejected the plan (see {GAME_LOG})"
        if last is None and not dropped.exists() and time.time() - last_change > 60:
            return False, "the plan left the inbox but no status appeared within a minute"
        if time.time() - last_change > limit_s:
            return False, f"stuck for {limit_s // 60} minutes at '{last or 'waiting in the inbox'}'"


def sync(src, dst, skip=()):
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.is_file() and f.name not in skip:
            shutil.copy2(f, dst / f.name)


def restart():
    say("  restarting the game ...")
    have = json.loads((ENGINE / "game.json").read_text()) if (ENGINE / "game.json").exists() else {}
    stop(None)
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
    dest = ENGINE / "expanded" / f"{path.stem}.preview.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(p, indent=1))
    return dest


def contact_sheets(gout, dest, d):
    """move the preview videos to out/<name>/preview/ and lay 8 evenly spaced frames of each side by side"""
    import re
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
    for c in d.get("cameras", []):
        src = gout / f"{c['name']}.mp4"
        if not src.exists():
            continue
        mp4 = dest / src.name
        os.replace(src, mp4)
        info = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(mp4)], capture_output=True, text=True).stderr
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


def run(args):
    plans = []
    for p in args.plans:
        path = Path(p).resolve()
        try:
            d = json.loads(path.read_text())
        except Exception as e:
            raise SystemExit(f"can't read plan {p}: {e}")
        if d.get("visuals") or any("move" in c for c in d.get("cameras", [])):   # ready-made visuals + camera moves (tools/visuals.py, tools/moves.py)
            sys.path.insert(0, str(ROOT / "tools"))
            import visuals
            d = visuals.expand(d)
            exp = ENGINE / "expanded"
            exp.mkdir(parents=True, exist_ok=True)
            # looks paths stay relative to the original plan's folder
            if d.get("looks"):
                lk = dict(d["looks"])
                for key in ("skin",):
                    if lk.get(key):
                        lk[key] = str((path.parent / lk[key]).resolve())
                if lk.get("people"):
                    lk["people"] = {k: str((path.parent / (v["skin"] if isinstance(v, dict) else v)).resolve()) for k, v in lk["people"].items()}
                if lk.get("textures"):
                    lk["textures"] = {k: str((path.parent / v).resolve()) for k, v in lk["textures"].items()}
                d["looks"] = lk
            path = exp / path.name
            path.write_text(json.dumps(d, indent=1))
        plans.append((path, d.get("name") or path.stem, d))
    out_root = Path(args.out).resolve() if args.out else ROOT / "out"
    started_here = not game_running()
    username, looks = build_looks(plans)
    start(args, quiet=True, username=username, looks=looks)
    failed = []
    try:
        for path, name, d in plans:
            say(f"== {name} ({path.name})")
            out, gout = out_root / name, GAME_OUT / name
            out.mkdir(parents=True, exist_ok=True)
            ticks = d.get("warmup", 60) + d.get("lead", 20) + d.get("length", 0) + d.get("tail", 20)
            slow = d.get("slow", [])   # "slow" windows take (20 / rate) times longer in real time
            for w in ([slow] if isinstance(slow, dict) else slow):
                ticks += int((w["to"] - w["from"]) * (20 / w.get("rate", 4) - 1))
            preview = getattr(args, "preview", False)
            if not args.export and not (preview and (out / "replay.zip").exists() and (out / "log.json").exists()):
                start(None, quiet=True, username=username, looks=looks, shaders=False)   # record without shaders (lighter)
                ok = False
                for take in range(1, args.retakes + 1):
                    ok, err = run_step(path, name, "record", 300 + ticks // 20 * 4)
                    if not ok:
                        say(f"  record failed: {err}")
                        if "stuck" in (err or "") or "closed" in (err or ""):
                            restart()
                            continue
                        break
                    t = subprocess.run([sys.executable, str(ROOT / "tools" / "check_timing.py"), str(gout / "log.json")],
                                       capture_output=True, text=True)
                    say("  " + t.stdout.strip())
                    if t.returncode == 0:
                        break
                    ok = False
                    if take < args.retakes:
                        say("  retake: the machine was too busy and the game ran unevenly")
                if not ok:
                    failed.append(name)
                    continue
                for f in ("replay.zip", "log.json"):
                    shutil.copy2(gout / f, out / f)
            if not args.record:
                if preview:
                    path = preview_plan(path, d)
                start(None, quiet=True, username=username, looks=looks, shaders=False if preview else bool(d.get("export", {}).get("shaders")))
                gout.mkdir(parents=True, exist_ok=True)
                for f in ("replay.zip", "log.json"):        # export only: bring the recording to the game side
                    if not (gout / f).exists() and (out / f).exists():
                        shutil.copy2(out / f, gout / f)
                override = out / "cameras.json"               # camera overrides go in out/<name>/cameras.json
                cams = json.loads(override.read_text()) if override.exists() else d.get("cameras", [])
                only = {n.strip() for n in (args.cameras or "").split(",") if n.strip()}
                base = override if override.exists() else None
                if only:                                     # --cameras a,b: export just these, keep the other videos
                    unknown = only - {c["name"] for c in cams}
                    if unknown:
                        say(f"  no camera called {', '.join(sorted(unknown))} (there are: {', '.join(c['name'] for c in cams)})")
                        failed.append(name)
                        continue
                    cams = [c for c in cams if c["name"] in only]
                    base = ENGINE / "expanded" / f"{name}.cameras.json"
                    base.parent.mkdir(parents=True, exist_ok=True)
                    base.write_text(json.dumps(cams, indent=1))
                if any("frame" in c for c in cams):           # "frame" cameras: worked out from where things really were
                    fc = subprocess.run([sys.executable, str(ROOT / "tools" / "frame_cameras.py"), str(path),
                                         str(gout / "log.json"), str(gout / "cameras.json")]
                                        + (["--base", str(base)] if base else []),
                                        capture_output=True, text=True)
                    say("  " + (fc.stdout.strip() or fc.stderr.strip()[-400:]))
                    if fc.returncode != 0:
                        failed.append(name)
                        continue
                elif base:
                    shutil.copy2(base, gout / "cameras.json")
                else:
                    (gout / "cameras.json").unlink(missing_ok=True)
                if preview and (gout / "cameras.json").exists():
                    (gout / "cameras.json").write_text(json.dumps([small(c) for c in json.loads((gout / "cameras.json").read_text())], indent=1))
                for c in cams if only else d.get("cameras", []):
                    for folder in ((gout,) if preview else (out, gout)):   # a preview never touches the real videos
                        (folder / f"{c['name']}.mp4").unlink(missing_ok=True)
                ok, err = run_step(path, name, "export", 600 + 180 * len(cams))
                if not ok:
                    say(f"  export failed: {err}")
                    if "stuck" in (err or "") or "closed" in (err or ""):
                        restart()
                    failed.append(name)
                    continue
                if preview:
                    contact_sheets(gout, out / "preview", d)
                    continue
                sync(gout, out, skip=("replay.zip", "log.json", "cameras.json"))
                # what the editor needs to find moments in the videos: the plan and the cameras as exported
                shutil.copy2(path, out / "plan.json")
                used = json.loads((gout / "cameras.json").read_text()) if (gout / "cameras.json").exists() else d.get("cameras", [])
                new_names = {c["name"] for c in used}
                keep = []
                if only and (out / "cameras_used.json").exists():    # the cameras left alone stay listed for the editor
                    keep = [c for c in json.loads((out / "cameras_used.json").read_text()) if c["name"] not in new_names]
                (out / "cameras_used.json").write_text(json.dumps(keep + used, indent=1))
                shutil.rmtree(out / "frames", ignore_errors=True)
                subprocess.run([sys.executable, str(ROOT / "tools" / "frames.py"), str(out)], capture_output=True)
                # every export gets the smoothness check (frozen frames, backward steps, camera lurches): out/<name>/smooth.json
                new = [str(out / f"{c['name']}.mp4") for c in used if (out / f"{c['name']}.mp4").exists()]
                if new:
                    sm = subprocess.run([sys.executable, str(ROOT / "tools" / "check_smooth.py"), "--json"] + new,
                                        capture_output=True, text=True)
                    try:
                        res = json.loads(sm.stdout)
                        old = []
                        if keep and (out / "smooth.json").exists():
                            old = [r for r in json.loads((out / "smooth.json").read_text()) if Path(r["video"]).stem not in new_names]
                        (out / "smooth.json").write_text(json.dumps(old + res, indent=1))
                        sys.path.insert(0, str(ROOT / "tools"))
                        import check_smooth
                        for r in res:
                            say("  smooth: " + check_smooth.line(r).replace(str(out) + os.sep, ""))
                        if any(r["verdict"] == "FAIL" for r in res):
                            say("  smooth: FAIL above = jumpy or laggy motion a viewer will see. Fix it before editing "
                                "(camera keys too far apart or uneven, a prop or entity jumping), then --export again.")
                    except Exception:
                        say("  smooth: check failed to run: " + (sm.stderr.strip()[-300:] or "no output"))
            log = json.loads((out / "log.json").read_text())
            for e in log.get("events", []):
                say(f"    t={e.get('t')} {e.get('name')}")
            vids = sorted(f.name for f in out.glob("*.mp4"))
            say(f"  done: {out}" + (f"  videos: {', '.join(vids)}" if vids else ""))
    finally:
        if started_here and not args.keep_open:
            stop(None)
    if failed:
        say(f"FAILED: {', '.join(failed)}")
        return 1
    return 0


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
    r.add_argument("--out", help="where results go (default: out/ in this project)")
    a = ap.parse_args()
    rc = {"setup": setup, "doctor": doctor, "start": start, "stop": stop, "status": status, "run": run}[a.cmd](a)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
