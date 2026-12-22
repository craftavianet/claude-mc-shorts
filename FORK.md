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
