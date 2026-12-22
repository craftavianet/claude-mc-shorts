# What this fork changes

A fork of [tenaxtime/claude-mc-shorts](https://github.com/tenaxtime/claude-mc-shorts). The original [LICENSE](LICENSE) applies unchanged.

**Editor (`engine/tools/edit.py`)**
- 60 fps by default (`EDIT_FPS=30` for the old rate), NVENC when the PC has it, all overlays in one pass.
- Captions in any language the game's font has; `"lang"` in edit.json (default `tr`, set `"en"` for English) picks the capitals and the whisper model.
- `"music"`: looped, ducked under the voice, faded out. `"banner"`: one line on screen the whole time.
- Slow motion no longer repeats frames: missing ones are blended, with a note saying which fps to export.

**Runner (`engine/tools/scene.py`)**
- `--cameras a,b` exports only those cameras and keeps the other videos.
- `--preview` no longer trips over its own folder on Windows; Gradle starts when the current folder isn't on the search path.
- `SCENE_XMX` sets the game's memory (default 12G; use e.g. `6G` on a smaller PC).

**Engine and cameras**
- Exports are 60 fps unless the plan says otherwise.
- `use` works with buckets and other items the block itself doesn't take.
- Text props always face the camera; dropping props are no longer dark.
- `frame` cameras know the size of many more mobs, take a `"scale"` for enlarged ones, and pull back smoothly before sudden jumps.

## 0.5

**Engine**
- Engine 0.5.0: scenes can be filmed in a copy of a real map (`"stage": {"type": "world"}`). The engine only opens saves named `scene-...`, passes the backup and upgrade questions, and fails with a reason when a map can't be opened.
- Flashback 0.50.0: records what the player sees (`recordFirstPerson`) at 60 updates per second, so first-person exports can show open menus, the mouse, the hotbar and XP.
- New player actions `open`, `inventory`, `hover`, `click`, `close` and `command` for filming menus. The mouse glides to a slot before it clicks.
- log.json: entity `type`, `size` and `hp`, events `<label>.hurt` and `<label>.death`, and a `problems` list (failed commands, triggers that never fired, walks that never arrived, missed attacks).
- `!fight <A> <B>` makes two sides fight until one is gone; a Warden in such a plan no longer digs away (from the first tick on), and piglins and hoglins no longer turn into zombies.
- The engine's own clean-up commands no longer fill the game log with failures; a staging error ends the run instead of hanging.
- Fixed cameras honour their own `width` and `height`.
- Several acting players. A plan's `"cast"` puts more real players on stage, each with their own skin, gear, team and health; actions with `"who"` make them walk, sprint, look, jump, sneak, swing, attack and duel, using the game's own physics, hits and knockback.
- `duel` lets two players fight with circling, hops and real cooldowns. `winner`, `until`, `knockback` and `radius` control the outcome and keep the pair in the picture.
- Cast skins go by player name (`assets/sceneengine/cast.json` in the looks pack), so they also apply in the replay export. Members without a skin each get a different default one.
- Cast members are logged like entities, under their id (position, hp, `.hurt`, `.death`), and their ids work in triggers, frame cameras, `!` commands and a prop's `follow`.
- The main player's `look` and `attack` accept a cast id or a label like `zombie#2`, not only a type.
- `!pose` holds a pose on cast members too.
- Test plans: `cast_test`, `menu_test`, `fight_test`.

**Runner**
- `scene.py run` with several plans records them all first, then exports them all, so the game restarts for shaders once.
- The still frames and the smoothness check run in the background during the exports (`--no-check`, `--no-frames` to skip them); a table of all plans at the end, and `out/run_status.json`.
- An export that crashes or hangs is retried once, with only the missing cameras. `--resume` does only what is missing or outdated.
- `--edit edit.json` exports only the cameras and moments that edit uses.
- Exported videos are moved to `out/` instead of copied, which halves the disk space.
- `"stage": {"type": "world"}` films in a temporary copy of a real map; big maps are cut to the chunks around the scene.
- Flashback 0.50.0; `setup` replaces an older version and keeps the old jar in `run/mods-old`.
- Skins for cast members (`"cast"` with `"skin"` and `"slim"`).
- `frame` cameras use the real mob sizes from the log, take cast members as subjects, and have `"still": true` for fights and winner shots. A sign error in their distance was fixed.

**Editor and checks (`engine/tools/edit.py`, new `engine/tools/qc.py`)**
- One check before and after every render: enough footage for each shot, the named things in the picture, text that fits, picture and sound equally long, held or black frames, silence, loudness. A FAIL is exit code 1; `--no-check` skips it.
- `<out>_qc.jpg` (3 frames per shot with words and verdict) and `<out>_qc.json` replace `<out>_cuts.png`, which is now only written with `--no-check`. `qc.py video.mp4` checks finished videos.
- Shots can use a video from outside (`"src": {"file": "clip.mp4"}`), `"shows"` (what must be visible) and `"crop": "menu"`.
- New graphics `image` and `card`; text that is too wide is made smaller instead of being cut off.
- `"sounds"` take any game sound by name; an unknown name stops with near matches.
- `frames.py` respects a camera's own `"from"` and `"to"`.

**Script checker (`scripts/check_script.py`)**
- `--lang tr` (now the default) checks Turkish scripts: its own word lists, İ/I casing, 2.2 words/s, and a list of claims to source. Use `--lang en` for English; its checks are unchanged.

**Results**
- `engine/tools/results.py` (new): a ledger of finished Shorts and what they did. `add` from edit.json, `import` published numbers from CSV or JSON, `report` per format and topic against the channel's own median, `next` for a mix. New, never-shown and repeated posts are kept out of the scores; it refuses to write the ledger into the public repo.
- `SKILL.md`: step 1 reads the results report before pitching and films a new format as 5 videos first; new step 10 records each Short and its views; mentions the automatic check and its exit code, outside clips, filming in a copy of a real map, several acting players, menu actions and `check_script.py --lang`; the note that Windows had not been run is gone.
- `references/topics.md`: how to use the report (scale, test, stop) and a two-character story format (one tiny problem, one physical twist).

**Tried in the game (Windows, 0.5.2):** a story filmed on a copy of a 3.9 GB map with two crowned players, a chest and inventory clip, a cast duel, a Warden against two iron golems, 14 shader exports in one run. Not tried yet: a map from an older version, a replay recorded with Flashback 0.43, a crash in the middle of an export.
