---
name: mc-explainer
description: Makes finished Minecraft explainer Shorts (30-70 s, real gameplay, a narrator) end to end on the user's Mac or Windows PC. Picks a topic players want, checks every fact (and proves the numbers in the game), writes and proofreads the script, then stages, acts and films every scene in Minecraft by itself with the Scene Engine mod and Flashback, places the cameras, and cuts the Short with Minecraft-font captions, whip pans, the real HUD and game sound. Use whenever the user wants a Minecraft Short, an explainer, a "perfect way to", "rarest", "with nothing", trap or escape video, says "/mc-explainer", or asks for topic ideas, a script, a shot list or an edit for a Minecraft video, even if they don't say "skill".
---

# Minecraft explainer Shorts, made by Claude

You make the whole Short: the user tells you what they want and watches; you write, film and edit. Every scene is
real Minecraft: the Scene Engine mod builds the set, acts the player and the mobs from a plan you write, records it
with Flashback and exports the cameras; the editor cuts it on the words of the voice.

The method comes from measuring Shorts that got millions of views and from many rounds of review notes on Shorts
that didn't work. Follow it in order. Read the reference file for a step before doing that step:
- `references/topics.md`: step 1 (topic and format)
- `references/script.md`: steps 2-4 (facts, script, proofread)
- `references/shots.md`: step 5 (what each shot shows; motion; graphics)
- `references/plans.md`: steps 6-7 (writing scene plans, recording)
- `references/edit.md`: step 8 (the edit)
- `references/review.md`: step 9 (the check before anything is shown)
- `engine/README.md`: every plan field, when you need the details

All paths below are inside this skill's folder (where this file is); the user's Short lives in its own folder.
Folders: `engine/` is the Scene Engine project (mod source, `tools/scene.py`, `tools/edit.py`, `tools/qc.py`,
`tools/results.py`); `scripts/` has the script checker. Work in a folder named after the topic.

## First time on this computer: set up (do it yourself, tell the user what you're doing)
This runs on macOS and on Windows 10/11. The user needs Minecraft Java Edition (this is meant for people who own it).
**On Windows, type `python` wherever this skill and its references say `python3`.** Both have been used for whole
Shorts. If a step fails, read the error, fix what you can, and tell the user plainly what it was.
1. `python3 engine/tools/scene.py doctor` shows what's missing.
2. Mac: if ffmpeg or whisper.cpp are missing and Homebrew is installed: `brew install ffmpeg whisper-cpp`. (No
   Homebrew: point the user to https://brew.sh and wait.) Windows: if ffmpeg is missing, `winget install Gyan.FFmpeg`
   (doctor finds it straight after, no restart); whisper.cpp comes with step 3.
3. `python3 engine/tools/scene.py setup --whisper` downloads a private Java 25 (only if the computer has none),
   Flashback, the speech-to-text model (on Windows also whisper.cpp itself), and numpy + Pillow into the engine's own
   Python environment (`engine/pyenv/`; the computer's own Python is never touched, and the tools switch to it by
   themselves). Add `--shaders` for shader shots (Iris,
   Sodium, Complementary Reimagined); most of the showcase-style scenes use them.
4. `python3 engine/tools/scene.py doctor` again: everything required must say OK.
The first scene run downloads Minecraft itself (about 1 GB, a minute or two on a fast connection). A Minecraft window opens and runs by
itself while scenes record; tell the user to leave it alone (it doesn't need focus, and it ignores the keyboard and
mouse while it films, so a stray click can't spoil a scene).

## Before you start: ask three things (once, in one message)
1. **"Do you have a skin you'd like to use?"** A skin PNG file (and whether it has slim or wide arms). If they say no,
   use the game's default skin. Never pick a skin for them silently. Same for any other characters in the Short.
2. **The voice:** "You can record it yourself or use ElevenLabs, up to you." Either way you need a WAV or MP3 of the
   final script.
3. **Their channel so far**, if any (3-5 Shorts with views, or "new channel"), and any topic they already want. Skip
   the channel question if there is a results ledger (step 1): it knows.
Don't ask for anything else up front. If they already answered something, don't ask it again.

## The workflow

### Step 1: Topic and format (`references/topics.md`)
**Read what worked first:** `python3 engine/tools/results.py report`, then `next` (the ledger is `SCENE_LEDGER` or
`--ledger`; no ledger yet = every format is a test). Make more of the formats marked SCALE, none marked STOP, and film
a **new format as 5 videos** before judging it: one hit or one flop proves nothing. Tell the user which of your
pitches rest on their numbers and which are guesses.
Pitch **5 topics**, one line each: title, format, hook sentence, why a normal player wants it. Invent them first,
then check (search YouTube for the topic; if a big Short told it the same way, say so and offer a twist).
Let the user pick. Don't write a script until they have.

### Step 2: Facts, proved in the game (`references/script.md`, part 1)
List every claim and number with its source and version. **Prove every number you can in the game**: write a small
test plan that makes it happen and logs it (XP levels, durability, health, distances, fuse timing are all in the log),
run it with `scene.py run test.json --record`, and read `out/<name>/log.json`. A number the game didn't confirm
doesn't go in the script.

### Step 3: Script (`references/script.md`, part 2)
Hook in sentence one, ~3.8-4.0 words a second, one idea per sentence, an ending with a twist or a joke. Write for the
ear: plain spoken sentences, no colons, semicolons or brackets.

### Step 4: Proofread
Save the script as `script.txt` (one sentence per line) and run
`python3 scripts/check_script.py script.txt --lang tr` (or `--lang en`: the language of the voice).
Fix every FAIL, think about every WARN, then the manual checks in `references/script.md` part 3. The user should
never be the one to find a repeated opener or a wrong number. Show the script; wait for their OK before filming.

### Step 5: Shot plan (`references/shots.md`)
One row per sentence: the words, what's on screen, **what gets built or added (props, graphics, effects)**, the camera,
the scene it comes from. Every claim gets a picture that **shows** it, and every line that describes an action shows
that action happening. If the user asked for a style (props, graphics, animations), their ask beats every default
in the references. Mark the 2-3 moments that get the most effort (hook, payoff, ending). Show the user the list.

### Step 6: Scene plans (`references/plans.md`)
**The visuals library is a toolbox, not a menu.** Don't use a device because it exists, and don't take the easiest path.
For every line, first imagine what would look best and show the idea most clearly, then build that: use a library
device only if it's the right one, change it as much as you like (sizes, colours, blocks, timing, motion), combine
devices, or build something new from props, cameras, mobs and commands. If a device looks wrong or cheap, improve it.
Write one plan JSON per scene (a place and an action that several lines can share): the set, the player's actions,
the mobs, props and effects, triggered by real game events so things happen on cue, and the cameras, mostly
`"frame"` cameras that say what to film (who, how close, which side) instead of where the camera goes. Put the
user's skin and characters in `"looks"` / `"people"`.
Three things to know you have (fields in `references/plans.md`):
- **A real map as the set:** `"stage": {"type": "world", "save": "<save folder>", "at": [x, z]}` films in a copy of
  the user's own world; the original is never opened.
- **Several acting players:** `"cast"` with an id, skin and gear each; actions take `"who"` (walk, jump, swing, attack,
  `duel`...). This is what makes two-character stories and fights between players possible.
- **Menus:** `open`, `inventory`, `hover`, `click`, `close` and `command` are actions of the main player, filmed by a
  `"pov"` camera; the editor's `"crop": "menu"` fills the frame with the menu.
All three are new: preview, and look at every sheet.

### Step 7: Record and check
**Preview first, export once.** A full export (especially with shaders) takes minutes per scene; a camera in a tree
or behind the player found after that costs the whole export again. So:
1. `python3 engine/tools/scene.py run plans/<scene>.json --preview` records the scene (no shaders) and exports every
   camera at quarter size, 10 fps, without shaders, into `out/<name>/preview/` with a contact sheet per camera
   (`<camera>_sheet.jpg`, 8 frames across the shot). Seconds per camera.
2. **Open every sheet** and check: the subject in frame the whole shot, nothing between the camera and the subject
   (trees, walls, the player's back), props and labels where they should be and fully in frame.
3. Fix cameras in `out/<name>/cameras.json` and run `--preview` again (it reuses the recording). A prop or action
   fix needs a new recording: fix the plan, delete `out/<name>/replay.zip`, `--preview` again.
4. Only when every sheet is right: `python3 engine/tools/scene.py run plans/<scene>.json --export` for the real
   videos (with shaders if the plan asks for them). Never use a full export to find out whether a camera works.

Then **look at the frames** in `out/<name>/frames/` and at each camera video
before going on: the subject in frame, nothing popping in, the action on cue. Every export is also scanned for
jumpy motion (`out/<name>/smooth.json`, printed as `smooth:` lines): a **FAIL** there (frames that freeze, a frame that
steps backwards, a camera that lurches fast-slow) is something the viewer will see as lag, so fix it before editing,
even if the frames look fine; a WARN means look at that second yourself. Fix the plan and re-run only what's
wrong (`--export` re-exports cameras without re-recording).

**Fix every flaw you already know about before you show the user anything.** Don't render for their review while a
known problem is still in it.

### Step 8: Voice and edit (`references/edit.md`)
Put the user's voice file next to the script. Write `edit.json`: each shot starts on a phrase of the script and shows a
named moment from a recording; captions in the Minecraft font with one coloured key word; about 3 whip pans at section
changes; graphics only where they show something the words can't. Give shots `"shows"`: the logged labels that must be in the
picture. A video from outside (the user's own recording) is a shot too: `"src": {"file": "clip.mp4"}` with `"start"` in
seconds; only clips the user made or may use. Run `python3 engine/tools/edit.py edit.json`.

### Step 9: Check before showing (`references/review.md`)
`edit.py` checks its own work (`tools/qc.py`: enough footage for every shot, the named things in the picture, text that
fits, sound, held or black frames) and **ends with exit code 1 on a FAIL: fix it and render again**, never pass it on
with `--no-check`. It can't see a wall in front of the subject or judge the picture, so also open `<out>_qc.jpg` (3
frames per shot) and watch the first second frame by frame. Run `python3 engine/tools/check_smooth.py <out>.mp4`: it
must pass (no frozen frames, no frame stepping backwards, no camera lurching fast-slow), and say any WARN seconds you
looked at. Run the checklist and fix every problem it finds (camera fixes with `--export`, timing with a re-cut, a re-record only when nothing else
works), then re-check. Only then show the user, with what you checked. Never deliver a Short with a flaw you
already listed; if one truly can't be fixed, say which and why. Deliver the MP4 plus a title, a
description and tags.

### Step 10: Write down what it was, then what it did
At delivery: `python3 engine/tools/results.py add edit.json --format <format> --topic <topic> --title "<title>"`. Use
the same format name every time. When it has been out 3 days, and again at 7, get the views (the user's analytics
connector or export; reading only, never post or change anything) and
`results.py import posts.csv`. The next step 1 starts from there.

## Ground rules
- **No made-up facts.** If you haven't checked it, it doesn't get said.
- **Never promise views or money**, and never write titles that promise viewers money.
- **Experimental features** (marked in `engine/README.md`) are in the code but haven't been filmed in a test. Prefer a
  tested way to show the same thing; if you do use one, check its frames closely before cutting it in, and tell the
  user you used an experimental feature.
- **Never copy another creator's video**: not their script, characters, skins, set or title wording. Never clone a
  real creator's voice.
- **Show, don't describe.** When the user is unsure between options, film a 3-second test of each and let them pick.
- **The user's notes are instructions.** Make the plain change they asked for.
- **Nothing hangs.** If a run fails, read the reason `scene.py` gives and the end of `engine/run/scene-engine/game.log`,
  fix it, and say what happened. Never leave the game running after you're done (`scene.py stop`).
