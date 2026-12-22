# Step 8: Voice and edit

## The voice
- The user records it, or makes it with ElevenLabs. Ask for the file (WAV or MP3) of the approved script.
- Voice on frame 0: trim any silence at the start of the file before editing.
- Word timings come from whisper.cpp automatically (`words.json`); the script fixes their spelling. If a phrase isn't
  found, open `words.json` and use the words as they were heard.

## edit.json
```json
{
  "voice": "voice.wav", "script": "script.txt", "words": "words.json", "out": "short.mp4",
  "scenes": "../engine/out",
  "shots": [
    {"at": 0, "src": "line01/hook", "start": 8, "shows": ["creeper#1"]},
    {"at": "the fuse starts", "src": "line02/pov", "start": "creeper#1.swell_start-0.3", "band": "line02/pov"},
    {"at": "level ten", "src": "line03/orbit", "start": "xpLevel@big_orb-1.0", "whip": true}
  ],
  "captions": {"style": "minecraft", "keywords": {"creeper": "g", "boom": "r"}},
  "graphics": [{"kind": "text", "text": "3 BLOCKS", "color": "y", "at": "three blocks", "dur": 1.8}],
  "sounds": [{"at": "level ten", "sound": "levelup", "vol": 0.6}]
}
```
Run `python3 engine/tools/edit.py edit.json`. It checks the plan, renders, checks the result, and writes the Short,
`<out>_qc.jpg` (3 frames of every shot with its words and verdict) and `<out>_qc.json`.
All fields are explained at the top of `engine/tools/edit.py`.

- **`shows`** on a shot: the logged things that must be in the picture (`"zombie#1"`, `"zombie"` = any of them, a cast
  id, `"player"`). Give it for every shot that names something. Without it only mob names in the voice are looked for,
  and only warned about; `[]` silences that (the voice names something you don't show on purpose).
- **A clip from outside**: `"src": {"file": "clip.mp4"}` (beside edit.json) with `start` in seconds. Any size: it's
  scaled and cut to 9:16, so a wide clip keeps only its middle. Clips the user made or may use, nothing else.
- **Menus**: `"crop": "menu"` on a `pov` export fills the frame with the open menu.
- `"kind": "image"` puts a picture (a logo, an item) on screen; `"kind": "card"` puts up to 3 lines and an optional
  picture on a dark panel (an address, a result).

## Rules
- **Each shot starts on the phrase that names what it shows**, and shows it at that moment (`start` on the logged event,
  a few tenths of a second early so the action lands on the word). One shot per idea; cut every 1.5-2 s.
- The first shot: the subject big and moving, the voice from frame 0.
- `whip`: about 3 per Short, only where the place or section changes.
- `band`: the real HUD from a first-person export along the bottom, for anything about XP, durability, hearts or hotbar.
- Captions: 1-3 words at a time, the Minecraft font, one coloured key word per idea, in the same colour code as the
  graphics:

  | Code | Colour | Means |
  |---|---|---|
  | `r` | red | danger, failure |
  | `y` | yellow | items, numbers |
  | `a` | aqua | Nether, diamonds, mob names |
  | `g` | green | good |
  | `p` | purple | enchants, the End |

  They sit below the subject and above the HUD band.
- Graphics only where they show something the words can't (a big number popping as it happens, the death screen at a
  death). Never a label that repeats the words.
- Game sound stays under the voice (`game_audio_db`, default -14). Add the real sound for any key action the game
  audio doesn't carry clearly (`levelup`, `click`, `orb`, `hit`, `explode`, `pop`, `whoosh`, or any sound of the game by
  name: `"entity.ravager.roar"`). Few and quiet: nothing is added by itself. An unknown name stops with near matches.
- One short sound on each graphic pop (a key press, a stamp, a counter starting, an item landing), the same sound for
  the same kind of pop every time.
- Loudness ends at -14 LUFS automatically.

## Check before showing
`edit.py` ends with one PASS / WARN / FAIL line. A FAIL (missing footage, a thing in `shows` that isn't there, a frozen or
black picture, no sound) is exit code 1: fix it, don't pass it on. Most are found before rendering, with the fix in the
message ("extend the camera's "to" by 8 ticks"). Read every WARN and look at that shot. `--no-check` skips it all;
`python3 engine/tools/qc.py short.mp4` checks a finished video again.
It can't see: a wall or a tree in front of the subject, blocks and items (only logged entities), or a boring picture.

Look at the `_qc.jpg` sheet, then watch the first 2 seconds frame by frame and the whole thing once at full speed.
The checklist is in `references/review.md`.
