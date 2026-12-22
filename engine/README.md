# Scene Engine (v0.4)

**Licence:** free to use and change for your own videos; don't sell it, and don't republish it or a modified copy outside
GitHub. See `LICENSE`. © the Scene Engine authors.

A small Fabric mod that stages and records a Minecraft scene from a plan file. One plan in; out come one
Flashback replay, a tick-by-tick log (so cameras and cuts can be aimed later), and fixed-camera MP4s.

It is built so Claude can write the plan: everything is plain JSON, positions are relative to a stage origin,
and anything the mobs do on their own (a creeper starting to hiss) is logged and can trigger the player's next move.

**Experimental** below = in the code but not filmed in a test yet. Use it, but look at its frames before building a
Short on it, and prefer a tested way to show the same thing if there is one. Everything not marked was filmed and checked.

- Minecraft Java **26.3**, Fabric Loader 0.20.1+, Fabric API, Java 25
- [Flashback](https://modrinth.com/mod/flashback) does the recording. It is **not** bundled (its licence forbids
  redistribution): install it yourself. Without it the scene still runs and is logged, but nothing is recorded.

## Quick start (one command, macOS or Windows)

Everything goes through `tools/scene.py` (Python 3.9+, nothing else to install for it). On Windows type `python`
where this says `python3`.

```bash
python3 tools/scene.py setup                  # downloads a private Java 25 into jdk/ and Flashback into run/mods/
python3 tools/scene.py doctor                 # checks Java, Flashback, ffmpeg, disk space; says how to fix anything missing
python3 tools/scene.py run plans/clip02.json  # record + export cameras + frames -> out/clip02/
```

- `run PLAN.json ...` takes several plans. `--record` only records; `--export` only re-exports the cameras from
  `out/<name>/replay.zip` (put camera overrides in `out/<name>/cameras.json`); `--keep-open` leaves the game running
  for the next run; `--retakes N` (default 3); `--wait-lock MINUTES`.
- `start`, `stop` and `status` control the game directly.
- The game is this folder's own dev run (`./gradlew runClient`, `gradlew.bat` on Windows): it downloads Minecraft by itself the first time
  (about 1 GB with the build tools, a minute or two) and needs no launcher and no clicks. It is meant for people who
  own Minecraft Java Edition.
- The game runs in **watch-folder mode**: `scene.py` copies each plan into `run/scene-engine/inbox/`, waits for
  `run/scene-engine/out/<name>/status.json`, checks the timing, and copies the results to `out/<name>/`.
- It keeps the computer awake while the game is open, and never runs two games at once (a lock file, `run/.game-lock`, or
  `$GAME_LOCK`).
- On first launch the mod sets its own game settings: keeps running in the background, speakers muted (exports still
  carry game sound), first-launch screen skipped.
- While a scene records or exports, the game window ignores the keyboard and mouse, so clicking or typing in it by
  accident can't pause the world, turn the player or change a shot. The window title says so, and the pointer is never
  captured. The game works normally again when the run ends; `scene.py stop` still stops a run at any time.

Build the jar by itself with `./gradlew build` (-> `build/libs/`).

### Windows
Windows support is new. If something breaks, open an issue on GitHub
(https://github.com/tenaxtime/claude-mc-shorts/issues) and it gets fixed. What differs from the Mac:
- You install Python 3.9+ and ffmpeg yourself (`winget install Python.Python.3.13` and `winget install Gyan.FFmpeg`).
  The tools also look in WinGet's own folder, so ffmpeg is found without opening a new terminal.
- `setup` downloads the Windows Java 25 (a .zip into `jdk/`). On a Windows ARM PC it takes the x64 Java, which Windows 11
  runs emulated (there is no ARM build of Java 25 from Adoptium).
- `setup --whisper` also downloads whisper.cpp's Windows build into `whisper/` (there is no Homebrew).
- The game starts through `gradlew.bat`. The mod writes its process id to `run/scene-engine/game.pid`, and `scene.py`
  finds and stops the game by it (`taskkill`). A small helper keeps Windows from sleeping while the game runs.
- The tools run in Python's UTF-8 mode on Windows (they restart themselves in it), so plans and captions with accents or
  symbols read correctly.

### Watch-folder mode, for any Fabric instance (experimental outside this project's own game)
With no `-Dscene.plan` flag the mod watches **`<game dir>/scene-engine/inbox/`**. While the game sits on the title
screen it runs every plan file dropped there, one at a time: fresh world (`scene-<name>`, an old one of that name is
deleted first) → record → back to the title screen → move the replay to `out/<name>/replay.zip` → re-open it → export
every camera. The file name picks the step: `<x>.json` record + export, `<x>.record.json` record only,
`<x>.export.json` export only (needs `out/<name>/replay.zip` + `log.json`). A file named `QUIT` closes the game.
Outputs: `<game dir>/scene-engine/out/<name>/` with **`status.json`** (`"state"`: `recording`, `saving replay`,
`exporting`, then `done` or `failed` with an `"error"`). It never touches a world you're playing in.

### Launch-flag mode (older)
`-Dscene.plan=/path/to/plan.json` (`-Dscene.mode=record|export`, `-Dscene.out=<folder>`) runs that one plan and quits.
`scene.py` uses watch-folder mode instead.

## What a run does

1. The game starts, deletes the plan's old world (`run/saves/scene-<name>`), makes a fresh world: **superflat** by
   default (bedrock, 3 dirt, grass; plains; no structures; survival; cheats on; every natural mob spawn off), or
   **natural** terrain (`"stage": {"type": "natural"}`). On natural terrain the engine finds a flat, dry plains spot,
   raises a box round it (default x -14..14, z -24..14) to one flat grass level, and clears trees and plants in it.
   **The Nether and the End:** `"stage": {"type": "natural", "dimension": "nether"}` (or `"end"`) stages and films the
   scene there instead (see "Dimensions" below).
2. It stages the scene: noon, no day cycle, clear weather, difficulty normal, the player at their mark in their game
   mode with Resistance V + Saturation (unkillable, but still a real target), then the plan's `setup` commands.
   Then it freezes the world (`/tick freeze`: mobs hold their marks, players don't freeze) until t = 0, so nothing
   walks off during the warm-up. `"freeze": false` turns this off.
3. After `warmup` ticks it starts Flashback, waits `lead` ticks, unfreezes, gives the server one more second to
   settle (the first ticks after a start often lag and then catch up in a burst), then starts the scene clock at
   t = 0. Events and actions run on that clock. At t = `length` the scene ends; `tail` ticks later the recording stops
   and the game quits. The frame rate is capped at 30 while recording; the replay is unaffected, since Flashback
   records game ticks, not frames.
   **Timing guard:** after each recording, `tools/check_timing.py` compares the game clock with the recording clock.
   A busy machine makes the server lag, then catch up in a burst, which looks like slow or fast motion in the replay.
   If any half second drifted by more than 4 ticks, `scene.py` retakes the scene (up to 3 takes).
   If it drifts at the same moment on every take, that tick is too heavy: slow it with `"slow"` (see "Slowed ticks").
4. `out/<name>/` gets `replay.zip` and `log.json` (the game's own log is `run/scene-engine/game.log`); the export step adds `<camera>.mp4` per camera and
   `frames/*.png` (stills at every logged moment). Exports carry the game's sound (hiss, blasts, footsteps): the game
   volume is turned up and music off only while exporting.
   **Smoothness check:** every exported camera is then scanned by `tools/check_smooth.py` (printed as `smooth:` lines,
   saved as `out/<name>/smooth.json`). FAIL = something a viewer sees as lag: frames that freeze while things move,
   a frame that steps backwards and then carries on, or a camera that lurches fast-slow mid-move. WARN = one lurch,
   look at that second. Run it on any video too: `python3 tools/check_smooth.py video.mp4`.
   In the basalt deltas (ash falling everywhere, lava filling the frame) a slow camera can get a false "backward":
   look at that second before changing anything.
   A fixed camera on a build popping in (only blocks appearing in steps, nothing else moving) gets a false "frozen":
   the still frames between the steps count. Judge build lag with the timing check and a look instead.

## Plan schema

All positions are `[x, y, z]` **relative to the stage origin**: the centre of block (0, 0) on the flat world, with
y = 0 = standing on the grass (so `~ ~-1 ~` is the grass block under the origin). Times are **scene ticks**, 20 a
second, counted on the server from t = 0.

```json
{
  "name": "clip02",                 // output folder name; world is "scene-<name>" unless "world" is given
  "length": 110,                    // scene runs t = 0..length
  "lead": 20, "tail": 20,           // recorded ticks before t = 0 and after the end (defaults)
  "stage": {"type": "natural", "seed": "scene"},   // optional: real terrain ("at": [x, z] or [x, y, z], "level": [x1, z1, x2, z2], "dimension")
  "warmup": 60,                     // ticks in the world before recording, to let chunks render (default)
  "freeze": true,                   // mobs stand still from staging until t = 0 (default)
  "slow": [{"from": 18, "to": 58, "rate": 4}],   // optional: record these ticks slowed so heavy bursts don't lag (video stays normal speed)

  "player": {
    "pos": [0, 0, -8],              // where they stand at the start
    "face": [0, 0, 0],              // turn to face this point (or "yaw": 0..360, "pitch")
    "gamemode": "survival",         // default survival; adventure also works; creative/spectator make mobs ignore them
    "protect": true                 // Resistance V + Saturation (default true)
  },

  "setup": [                        // commands run once while staging, positioned at the origin, no leading slash
    "gamerule mob_griefing false",
    "setblock ~ ~-1 ~-3 lime_wool",
    "summon creeper ~ ~ ~ {PersistenceRequired:1b}"
  ],

  "events": [                       // timed commands, run on the server tick
    {"t": 40, "cmd": "summon lightning_bolt ~ ~ ~"},
    {"after": "creeper.swell_start", "delay": 5, "cmd": ["say one", "say two"], "id": "my_event"},
    {"t": 0, "every": 2, "until": 100, "cmd": "particle flame ~ ~1 ~"}
  ],

  "actions": [                      // what the player does
    {"t": 15, "do": "walk", "to": [0, 0, -2.3], "id": "approach"},
    {"after": "creeper.swell_start", "delay": 1, "do": "sprint", "to": [0, 0, -11]},
    {"after": "approach.arrived", "do": "look", "entity": "creeper"}
  ],

  "watch": ["creeper", "cat"],      // entity types logged every tick (creepers also log their fuse)

  "cameras": [                      // fixed cameras for the export step
    {"name": "side", "pos": [13, 1.4, -4], "look": [0, 0.9, -4], "fov": 60}
  ],
  "export": {"width": 1080, "height": 1920, "fps": 60}   // default: vertical Short
}
```
(The `//` comments are for this README only; real plan files are plain JSON.)

### Timing: `t` or `after`
Every event and action has either `"t": <tick>` or `"after": "<event name>"` plus optional `"delay"`. An `after`
item waits until that event first happens. Event names you can wait for:

| name | when |
|---|---|
| `start`, `end` | t = 0 and t = length |
| `<id>` | an event or action with that `"id"` ran (actions without an id use their kind, e.g. `walk`) |
| `<id>.arrived` | a `walk`/`sprint` reached its point |
| `<type>#<n>.appear` | the n-th watched entity of that type was first seen (e.g. `creeper#1.appear`) |
| `<type>#<n>.gone` | it exploded, died or despawned |
| `creeper#<n>.swell_start` / `.swell_stop` | its fuse started counting up / started counting back down |
| `creeper.swell_start` / `creeper.swell_stop` | the same, for whichever creeper did it first |

### Player actions
| `do` | arguments | notes |
|---|---|---|
| `walk` | `to`, `speed` (0..1, default 1), `within` (stop distance, default 0.25), `sprint`, `look` (`"path"` default, or `"keep"` to keep the current look target) | eases into the stop; jumps up 1-block steps; logs `<id>.arrived` |
| `sprint` | same as walk | sprints while more than 2 blocks out |
| `stop` | | stops walking |
| `look` | `at` (point) or `entity` (type, nearest; keeps tracking it) or `yaw`/`pitch`; `speed` (spring stiffness, default 8; 5 = slow, 14 = snappy) | stays until the next `look` or a `walk` with `look: "path"` |
| `jump` | | jumps at the next tick on the ground Buckets work too: aim them at the block with `at` |
| `sneak` | `on` (default true) | *(experimental: not filmed yet, check its frames)* |
| `attack` | `entity` (type, default creeper), `range` (default 4.5) | turns to the nearest one and hits it; logs `<id>.miss` if nothing is in range *(experimental: not filmed yet, check its frames)* |
| `use` | `at` (block, optional) | right-click with the held item, on that block's top face if `at` is given. Give items with setup commands (`item replace entity @p weapon.mainhand with flint_and_steel`) *(experimental: not filmed yet, check its frames)* |
| `gamemode` | `mode` | *(experimental: not filmed yet, check its frames)* |
| `swing` | | an arm swing only *(experimental: not filmed yet, check its frames)* |
| `slot` | `n` (0-8) | picks a hotbar slot, like pressing 1-9 *(experimental: not filmed yet, check its frames)* |

The player moves through the game's own movement code (an analog stick, not teleports), so they accelerate, turn
their body after their legs, collide, and step up blocks like a real player. The head follows a damped spring with a
little idle sway.

## The log (`out/<name>/log.json`)

```json
{
  "origin": [0.5, -60, 0.5], "lead": 20, "length": 110, "recorded": true,
  "player":   {"columns": ["t","rec","x","y","z","yaw","pitch","onGround"], "rows": [[0, 20, 0.5, -60, -7.5, 0, 0, 1], ...]},
  "entities": {"creeper#1": {"type": "minecraft:creeper", "columns": ["t","rec","x","y","z","dist","swell","swellDir"], "rows": [...]}},
  "events":   [{"t": 0, "rec": 20, "name": "start"}, {"t": 48, "rec": 68, "name": "creeper#1.swell_start", "dist": 2.98}, ...]
}
```
- `t` = scene tick (server). `rec` = the Flashback replay tick at that moment (client side). Server and client
  clocks drift a little (clip 02: 4 ticks over 74), so always use `rec` to place things in the replay, never `t + lead`.
  Measured on clip 02: what the log says happens at `rec` shows in the exported video about 2 ticks (0.1 s) later.
- Mobs check whether to light their fuse every other tick, so `swell_start` can come one tick after the player
  crossed 3 blocks (clip 02: 2.90 blocks at t=43, fuse lit at t=44 at 2.80).
- Positions in the log are **world** coordinates (origin + plan position), ready for camera tools.
- `dist` = distance from the entity to the player, measured the way the game does (feet to feet).
- `swell` = creeper fuse 0..1 (1 = boom); `swellDir` = +1 counting up, -1 counting down.

## Camera moves: drone-style shots by name

A camera can name a move instead of writing keys (`tools/moves.py` turns it into keys before the game sees the plan):

```json
{"name": "reveal", "move": "pull_up", "subject": [0, 1.2, 0], "from": 0, "to": 100, "heading": -25, "rise": 14}
```

| move | what it does |
|---|---|
| `pull_up` | starts low and close, rises straight up while tilting down: reveals where things are (`rise`, `dist`) |
| `over_reveal` | starts low behind something looking at its top, rises over it and tips down onto the subject (`dist`, `rise`) |
| `dronie` | starts on the subject's face and flies backwards and up, fast (`dist` `[a, b]`, `rise`) |
| `fly_through` | flies through a gap (`gap` `[x, y, z]`, required) toward the subject; the view widens at the gap (`before`, `after`) |
| `warp` | rushes in from far away, accelerating, the view stretching wide, then snaps back in front of the subject (`dist` `[a, b]`) |
| `orbit` | circles the subject (`turn` `[a, b]` headings, `dist`, `height`) |
| `spiral` | circles while climbing, a corkscrew (`turn`, `dist` `[a, b]`, `height` `[a, b]`) |
| `fly_by` | shoots past the subject close and fast, turning to keep it in view (`pass_dist`, `span`, `height`) |
| `top_down` | straight above, rising while the picture turns: the god's-eye view (`height` `[a, b]`, `spin`) |
| `dolly_zoom` | the vertigo shot: backs away while zooming in, the subject stays the same size (`dist` `[a, b]`, `fov` = start) |
| `swoop` | dives from high and far to eye level and levels out (`dist` `[a, b]`, `height` `[a, b]`) |
| `slide` | slides sideways past the subject (parallax) (`width`, `dist`, `height`, `track`) |
| `push_in` | moves straight in, slowing as it arrives (`dist` `[a, b]`) |

Shared: `subject` (the point filmed), `from`/`to` (ticks), `heading` (the side the camera works from: 0 = south of
the subject looking north, 90 = west, 180 = north, -90 = east), `fov`, `roll` `[a, b]` (tilt the picture: `[0, 360]` on a
`push_in` = a barrel roll) and `bank` (lean into turns like a real drone, e.g. 10). Any `keys` camera can also give a
`"roll"` per key. `plans/showcase/sc_moves.json` films every move on one set.

## Frame cameras: say what to film, not where the camera goes

Instead of `pos`/`look`/`keys`, a camera can have `"frame"`. Before the export, `tools/frame_cameras.py` (run by
`scene.py`) reads where the subjects really were in `log.json` and works out a smooth moving camera that keeps them all
in a 9:16 frame:

```json
{"name": "two_shot", "from": 0, "to": 80, "fov": 60,
 "frame": {"subjects": ["player", "creeper"], "size": "full", "angle": [30, 60], "height": 12}}
```

| field | meaning |
|---|---|
| `subjects` | `"player"`, a watched entity (`"creeper"` = the first one, or `"creeper#2"`; its type must be in `"watch"`), or a point `[x, y, z]` |
| `size` | `"wide"`, `"full"` (default), `"medium"` (waist up), `"close"` (head and shoulders); or `"margin": 1.3` |
| `angle` | degrees around the subjects, from the player's facing at the shot's start: 0 = in front (their face), 90 = their right, -90 = their left, 180 = behind. `[a, b]` = an orbit from a to b. `"around": "world"` measures from +x instead |
| `height` | camera elevation in degrees (default 10). `[a, b]` = a crane move |
| `smooth` | ticks of smoothing on the subjects' movement (default 6) |

- The real (unsmoothed) positions are kept in frame too, so a sudden knockback doesn't lose the subject.
- Two subjects far apart always come out small in a tall frame: give each its own shot instead.
- It doesn't check walls or trees between the camera and the subject. On a cluttered set, pick an angle with a clear view.
- Tested on `plans/frame_test.json`: six frame shots (wide, close, side, close on the mob, orbit, crane), all subjects
  in frame for every checked frame, including the explosion knockback.

## Cameras

The export step renders each plan camera as a **fixed** shot from replay tick `lead - 10` to 10 ticks after the last
logged tick. `pos` is where the camera's **eye** is (the engine allows for Flashback's camera sitting 1.62 below its
eye). `fov` is the vertical field of view in degrees (default 70). For a vertical Short, keep the subject above the
lower third or use `starter_edit.py --caption-y` to move the captions.

**Framing lessons from the creeper Short:**
- Never put the player between the camera and the subject.
- A camera outside the levelled box sees uneven ground.
- A tamed sitting cat faces its owner, so film its face from beside the player.
For moving cameras, `product/studio/minecraft-explainer/scripts/studio_cameras.py` writes keyframed scenes into
Flashback's editor file; that needs the replay to have been opened in Flashback once first (Flashback creates the
editor file when a replay closes), and is not wired into this engine yet.

## Limits in v0.1
- One filmed player (the recording player, the one a `pov` camera looks through). More players who act are the `cast`; `people` are dolls that stand and pose.
- Flat world only. Build a set with `setup` commands (`fill`, `setblock`, `place template`).
- Actions are timed or triggered by events; there is no "if/else" yet.
- Fixed export cameras only.

## Tested (2026-11-26, Minecraft 26.3, Flashback 0.43.6)
| plan | what the log shows | on screen |
|---|---|---|
| `clip02` | fuse lit at t=42 with the player 2.80 blocks away (3.02 two ticks earlier, no fuse); boom at t=72 | the creeper flashes white once the player is on the 3rd wool block |
| `clip05` | fuse lit at 2.90 blocks, turned back at 7.10 blocks (71 % full), back to 0 by t=60, no blast | white flash mid-sprint, normal again past the red 7th block |
| `clip09` | creeper walks in from 8.5 blocks, turns back at about 6.2 blocks from the sitting cat, runs, retries later | the creeper turns away from the cat |

Known rough edges: the side cameras in `clip05` and `clip09` are framed too tight (the player leaves the frame);
the cat in `clip09` is tamed with `data modify ... Owner set from entity @p UUID` so it can sit; each run takes about
1 min to record and 1 min to export.

## v0.3 additions (2026-11-27)
- **Moving cameras:** a camera with `"keys": [{"t", "pos", "look", "fov"}, …]` becomes a smooth Flashback camera
  track (eased between keys). Positions are the eye, like fixed cameras. `"from"`/`"to"` (scene ticks) export only
  that span.
- **First person with the real HUD:** `"pov": true`. The replay viewer spectates the recorded player, and the game's own
  HUD is drawn: hearts, XP bar + level, hotbar with durability bars. Recording turns on Flashback's "record hotbar".
  - Minecraft caps the HUD scale at width / 320, so for a big HUD export at `"width": 1620, "height": 2880,
    "guiScale": 5` and crop the bottom-centre 1080x1920 in the edit.
  - There's no first-person hand: Minecraft only draws the viewer's hand.
  - Change the XP once inside the recording (e.g. `xp set` at t=0) or Flashback may not record the bar.
- **Per-camera `"fps"`** (e.g. 60 for real half-speed slow motion in the edit).
- **`"export": {"timeOfDay": 1000}`:** draw the export at another time of day. Record at night (zombies don't burn),
  show it as morning.
- **Log columns** `xpLevel, xpTotal, xpProgress, slot, handDamage`: proof for anything about XP or durability.
- **Actions** `swing` (arm swing only) and `slot` (`"n": 0-8`, select a hotbar slot).
- **Player** auto-jumps 1-block steps; name tags are off in exports.

**Gotchas from test scenes:**
- One team for player + mobs makes the mobs treat the player as an ally (they won't come).
- Use two teams with `collisionRule never` to stop pushing.
- Advancements pay XP: grant them in setup.
- XP orbs only pull hard well inside 8 blocks.
- Zombie loot fills the hotbar: `kill @e[type=item]` every 2 ticks.

## v0.4 additions: props, scene specials, world rules, people, looks, shaders (2026-11-27)

### Props: things that appear, move and leave (`"props"`)
Drawn with item displays (Flashback doesn't render block displays), animated every tick with eased curves.
```json
"props": [
  {"id": "sword", "item": "diamond_sword", "at": [3, 0, 2], "size": 3, "glint": true, "idle": "bob",
   "in": {"t": 10, "anim": "pop"}, "out": {"after": "boom", "anim": "pop"}},
  {"id": "b1", "item": "netherite_block", "at": [-2, 0, 3], "in": {"t": 25, "anim": "drop"}, "becomes": "netherite_block",
   "sound": "block.netherite_block.place"},
  {"id": "crucible", "block": "lava_cauldron", "at": [0, 3, -1.5], "pivot": [0, 0, 0.5], "in": {"t": 0, "anim": "none"},
   "keys": [{"t": 10, "rot": [0, 0, 0]}, {"t": 28, "rot": [100, 0, 0]}]}
]
```
| field | meaning |
|---|---|
| `item` or `block` | an item id, or any block with its real 3D model and states (`"furnace[lit=true]"`, `"lava_cauldron"`) |
| `at` | the prop's bottom centre (stage coordinates); for text, the bottom of the line |
| `size`, `scale` | overall size, and per-axis stretch `[x, y, z]` (a thin stream: `[0.12, 1.6, 0.12]`) |
| `rot`, `yaw`, `pivot` | tilt `[pitch, yaw, roll]` in degrees, and the point it turns around (relative to the bottom centre; default the middle) |
| `offset` | shift from `at` |
| `keys` | `[{"t", "offset", "scale", "rot"}]`: eased moves, `t` = ticks after it appears |
| `in` | when (`t` / `after` + `delay`) and how: `pop` (overshoot), `drop` (falls, squash), `rise` (out of the ground; experimental), `grow` (upward from its bottom: a mould filling), `none` (there at once, full size); `ticks`, `height` |
| `idle` | `bob`, `spin` or `bob spin` |
| `out` | when and how it leaves: `pop`, `drop`, `none` |
| `becomes` | when it lands, the real block is placed there; with `"blend": "melt"` (default) the prop sinks into it instead of swapping in one frame |
| `glint`, `glow`, `bright`, `sound` | enchant shimmer, outline glow, full brightness (glowing things; a dropping prop is lit like open air by itself, `"bright": false` turns that off), a sound when it lands |
| `components` | extra item components, as in a `/give` command: `{"minecraft:profile": {"texture": "sceneengine:entity/die"}}` on a `player_head` gives the die |
| `rich`, `background` | for text: a full text component (e.g. several coloured lines, `["", {"text": "Title", "color": "aqua"}, {"text": "\nline", "color": "gray"}]`) and a background colour `"#F0100010"` (ARGB): an item tooltip |
Each prop logs `<id>.in`, `<id>.landed`, `<id>.out`, `<id>.gone`, so other events and cameras can follow it.

### Scene specials (event commands starting with `!`)
`!crack x y z stage` · `!walkmob <target> x z [speed]` · `!face <target> x z` · `!pose <target> POSE` · `!charge <target>` ·
`!aim <target>` / `!unaim` · `!path <target> ticks x y z ...` / `!loop` · `!hp n` · `!warn n` · `!shriek x y z` ·
`!sleep x y z` (night only: Minecraft wakes players in daytime) · `!timelapse from to ticks` · `!ring x y z r ticks [r g b]` ·
`!ghost zombie|cow|bat x y z yaw ticks` · `!bump item x y z`. Experimental (not filmed yet): `!charge`, `!unaim`, `!warn`, `!shriek`. A `<target>` is an entity type, a logged label
(`creeper#1`) or `tag:<name>`. Full list with details: the comment at the top of `Specials.java`.
Player actions add `mine` (`"at"`: breaks the block the real way, cracks and all; logs `<id>.mined`) and `dig` (`"n"` blocks straight down) *(experimental: not filmed yet, check its frames)*.
The log's player rows now also carry `health` and `sleeping`.

### World rules (`"rules"`)
`{"freezeFluids": true}` water/lava stay put, don't mix, lava lights nothing, sand doesn't fall ·
`{"deadPlayerStays": true}` the death poof plays but the area keeps recording · `{"orbsMerge": false}` ·
`{"fallingSync": N}` · `{"waterSpecks": false}` (these two experimental). All off by default.

### People and looks
```json
"looks": {"skin": "skins/me.png", "model": "wide",
          "people": {"bob": "skins/bob.png"},
          "textures": {"block/stone": "art/my_stone.png"}},
"people": [{"id": "bob", "at": [1.5, 0, 1.5], "yaw": 200, "model": "slim"}]
```
- `skin`: the player's skin (a normal 64x64 Minecraft skin PNG); `model` `wide` or `slim` arms.
- `people`: extra characters (mannequins) with their own skins; move them with `!walkmob tag:bob ...`, `!path`, `!face`.
- `textures`: replace any game texture with your own picture (custom blocks, custom items).
- `scene.py` builds these into a resource pack (`run/resourcepacks/scene-engine-looks`) and restarts the game when they change.

### Dimensions: the Nether and the End (`"stage": {"dimension": ...}`)
```json
"stage": {"type": "natural", "seed": "tenax", "dimension": "nether", "at": [-15, 66, -27]}
```
- `"dimension"`: `"overworld"` (default), `"nether"` or `"end"`. The player is moved there while staging, before the
  recording starts, so the whole replay is in that dimension. Setup commands, events, specials, props, watched mobs and
  cameras all work there as in the overworld (positions stay relative to the stage origin).
- `"at"` with three numbers `[x, y, z]`: the player stands on the first floor found going down from y (two blocks of
  air over a solid, non-lava block). The Nether has a bedrock roof, so give a y under it; without one the engine
  searches down from y 120. `[x, z]` alone also works in the End (the highest block).
- No grass platform is laid outside the overworld surface: the set is the real terrain, so pick the spot and the camera
  angles with care (basalt pillars block views; frame cameras don't check walls).
- Find a biome first with the game's own `/locate biome minecraft:basalt_deltas` in a world with the same seed. The
  scene world is made without structures, so fortresses and bastions aren't there.
- The End: the ender dragon is alive, as in any End world (it shows in the log if `ender_dragon` is watched). If a scene
  shouldn't have it, stage far from the main island. The End's own sky flashes show up in the footage.
- Tested 11-28 (Minecraft 26.3): `plans/nether_test.json` (basalt deltas: a ghast that fires for real, a magma cube,
  fixed, frame and orbit cameras, with and without shaders: all smooth) and `plans/end_test.json` (an enderman, a walk,
  two cameras: smooth). Overworld plans re-run afterwards gave the same events on the same ticks.

### Slowed ticks: heavy bursts without lag (`"slow"`)
```json
"slow": [{"from": 18, "to": 58, "rate": 4}]
```
- When one tick does a lot (a fill of thousands of blocks, a whole build popping in, dozens of mobs at once), the game
  can't send it all to the recording before the next tick, so two or three ticks' changes land on the same frame and
  the build jumps instead of rising. A `"slow"` window runs those scene ticks at `rate` game ticks per real second
  while recording (1 to 20, default 4): each tick has 5x the time, and every tick's change lands on its own frame.
- **The video plays at normal speed.** Flashback records one replay tick per game tick and plays them back at 20 a
  second, whatever speed the game ran at, so nothing in the plan or the cameras changes: times stay in scene ticks.
  The log marks each switch as a `rate` event.
- Mobs, the player and props all keep their normal speed in the video too (they run on ticks). Switching speed is
  seamless: the engine moves the server's next tick to the new speed, so no empty ticks are recorded at a switch.
- It costs real time only: a 40-tick window at rate 4 records in 10 s instead of 2. The time limits in `scene.py`
  and `run_scene.sh` add it automatically.
- Use it when `check_timing` drifts at the same moment on every retake, or a build or pop-in looks jumpy.
- Tested 11-28: `plans/slow_test.json` (a 36-layer tower, up to 5,329 blocks a tick, the player walking through both
  switches). Without the window the tower clumped (two layers every 6 frames); with it every layer landed on its own
  tick, the export ran at normal speed, and the cameras on moving things were smooth (`evidence/slow-11-28/`).

### Shaders (optional)
`python3 tools/scene.py setup --shaders` downloads Iris, the Sodium version that Iris needs, and Complementary
Reimagined from Modrinth (never shipped). A plan with `"export": {"shaders": true}` is recorded without shaders (lighter)
and exported with them; `scene.py` swaps them in and out.

### Never hangs
`scene.py` stops waiting the moment the game rejects a plan, shows a startup error (incompatible mods, crash), or stops
making progress, closes the game, and releases the lock. A lock left by a killed `scene.py` is cleared automatically.

## Visuals: ready-made devices (`"visuals"` in a plan)

A plan can list ready-made visualisations; `scene.py` expands each into props, setup commands and events
(`tools/visuals.py`, where every field is documented). Each needs a `"type"` and an `"id"`; times are scene ticks.

| type | what it shows |
|---|---|
| `area` | A square outline on the ground drawing itself (a chunk, a spawn area), with its size and numbered spots. |
| `balance` | A balance scale. A real pillar; the beam, rods and pans are props that move together; items drop onto the pans |
| `bars` | A 3D bar chart: bars grow out of the ground one by one, each label pops on top. |
| `bossbar` | The game's boss bar (shows in first-person exports with the HUD). *(experimental: not filmed yet, check its frames)* |
| `burst` | Items bursting out of a point and scattering on the ground (loot, a chest exploding). |
| `ceiling` | A limit made physical: icons ripple out from a point until they form a flat ceiling. |
| `countdown` | 3, 2, 1 (and a last word) popping big in the world, one per second. |
| `counter` | A floating number that changes on the given ticks, with a little bump each time. steps: [[t, text], ...]. |
| `crane` | A block lowered from the sky on a chain, then let go (or set down). |
| `dial` | A speedometer-style dial: the needle swings from 0 to the value and settles with a wobble. *(experimental: not filmed yet, check its frames)* |
| `dice` | A real die (white, black pips) that pops out, tumbles toward the camera with two bounces and lands with `top` (1-6) facing up. `mark`: `check`/`cross` pops a green tick or red cross over it; `result` pops above. `block` swaps in a plain block. |
| `dice_row` | Rolls landing one by one in a row, each ticked or crossed, with a counter above that climbs with every tick: `rolls`: `[{"top": 5, "ok": true}, ...]`, `every`, `gap`, `toward`. |
| `dice_pile` | Hundreds of dice raining onto a heap that grows, each tumbling as it falls: `n`, `radius`, `size`, `height`, `ticks`. |
| `head_swap` | The character's head flicks through mob heads, slowing like a slot machine, and lands on `final` with a ding and a puff (`target`: `player` or a person id; `heads`, `n`, `every`). Pair it with a camera pushing in. |
| `number_trail` | A chain of digits (`text`, e.g. `"1000000"`) shooting up into the sky along a curl, one after another: odds too big to say. `height`, `radius`, `turns`, `per_tick`; `visuals.trail_point()` gives its path so a camera can chase the tip. |
| `tooltip` | An item's hover tooltip in the air, like the game's: `title`, `lines` (`[["Unbreaking III", "gray"]]`), `durability` `[now, max]` with a bar that can drain (`drain`: `{"t", "to", "ticks"}`). `size` 0.2 (default) = about 2.6 blocks wide, filling a vertical frame from ~4 blocks away. |
| `block_grid` | A big square of different blocks popping in from the middle out and turning slowly as one piece ("over 900 possible blocks"): `side`, `gap`, `spin`, `blocks`. |
| `dims_box` | A glowing wireframe box with its sizes ("5 WIDE", "4 TALL"), drawn edge by edge. |
| `floor_grid` | A crafting grid painted on the floor; items pop into its cells one by one. |
| `gauge` | A glass tube that fills to a percentage, with the number on top. |
| `glow` | Outline an entity through walls (the game's own glowing effect): shows a hitbox, a hidden mob, the target. *(experimental: not filmed yet, check its frames)* |
| `grid` | Many copies popping in row by row ("x200"): scale shown by repetition. |
| `heatmap` | Paints the floor by distance from a point, ring by ring (light levels, spread, range): real blocks. |
| `hourglass` | An hourglass: the top empties while the bottom fills (time passing). |
| `inventory_floor` | The inventory as a giant floor to stand in: 3 rows + the hotbar, slots numbered if asked. |
| `loot_wall` | A wall of coloured blocks split by percentage (85% fish / 10% junk / 5% treasure), built row by row, labelled. |
| `marker` | A bouncing "you are here" arrow over a spot. |
| `measure` | A measuring tape that draws itself from one point to another, with its length ("8 blocks"). |
| `mystery` | A glowing "?" block alone in the dark: the thing the video will reveal. |
| `path` | A route drawn on the ground segment by segment (the way to walk, a tunnel line), with an optional step count. |
| `pour` | A lava cauldron tips over and a stream of lava fills a glass mould, its glow lighting the room up as it fills. `becomes`: the block it turns into at the end (default `lava`; `false` keeps the stand-in, the smoothest under shaders, where real lava glows differently). |
| `price_tag` | A hanging tag with a number, swinging gently on a chain. |
| `pyramid` | A pyramid (or any stepped stack) building itself layer by layer, blocks popping in a few ticks apart. |
| `rain` | Blocks raining from the sky onto a spot and piling up (each lands on the pile in its column, then is a real block). |
| `ring` | A ring of mobs facing the middle (a percentage as a crowd); pair with `sweep` to take them out in turn. |
| `ripple_rings` | Rings spreading out from a point, wave after wave (a sound, a vibration, a range). |
| `ruler` | A vertical scale with ticks and numbers beside a shaft or a cliff (Y levels, heights). *(experimental: not filmed yet, check its frames)* |
| `showcase` | A museum display: red carpet, a glass case on a gold stand, the item spinning inside, sparkles. |
| `sphere` | A sphere outline of particles growing to a radius (explosion power, a mob's range, a spawn sphere). *(experimental: not filmed yet, check its frames)* |
| `staircase` | Columns of rising height built block by block: a curve you watch climb (doubling costs). |
| `stat` | Numbers floating over an entity and riding with it ("15 m/s", "Y {y}" = its live height). |
| `sweep` | A sequenced wave round a ring of mobs (from a "ring" visual): each flashes red in turn (and dies, if "kill"). |
| `tally` | Tally marks popping in, in fives (the fifth across). |
| `timer` | Seconds counting up (or down) in the air: "35.4 s". Optionally follows an entity. |
| `tower` | Blocks drop one by one into a stack while a number counts up on top (`counter.offset` puts it beside). |
| `verdict` | A yes/no label over something: "WATER ✔" in green or "LAVA ✘" in red. |
| `versus` | Two sides on a split floor with their names and a big VS between them. |
| `void_stage` | A black room around a spot with one soft light: a stage for hero props (a reveal, a price, a single block). |
| `wheel` | A probability wheel on the ground: coloured slices by percentage; a pointer spins, slows and stops on the result (`pointer`: any item drawn pointing to its top-right corner; `pointer_size`, `result_at`). |
| `xray` | An x-ray cutaway: the ground in a box disappears layer by layer from the top, leaving the ores floating. |

### Block props that move like real things (`tools/kit.py`, added 11-30)
Made after a study of @enclippych's handmade props. Every field is documented at the top of `tools/kit.py`
(`wave`: in its function).

| type | what it shows |
|---|---|
| `rig` | A real build that comes apart: a vanilla structure (`"structure": "village/plains/houses/plains_small_house_1"`, read from the game jar), a block list or fills is built as real blocks; at `t` every block becomes a prop (the real blocks go 2 ticks later, no empty frame) and named parts `tip`, `turn`, `move`, `wobble`, `fold` (a frame racking like a parallelogram, the roof riding level) or `scatter` (each block flies off, spins, lands, can pop away). `settle` puts real blocks back. Beds, chests and signs have no prop model: they vanish at the takeover (it says so). Big rigs add a short `slow` window for the takeover tick. |
| `score_bar` | A column of real-looking blocks whose height IS the number (fractions too), the number riding on top. `cut`: a flat red-and-white saw crosses it, the bottom turns into another block from the cut down (`redstone_block`), the top is knocked off, leans, drops and crumbles. |
| `block_clock` | A clock built from blocks (gold rim, pale face, dark marks, red and black hands) that assembles from the middle out; `spin` turns the hands. |
| `slot_board` | A board of slots flipping from one colour to another in batches, with "n / total" over it (a mob cap filling). |
| `pole` | A red-and-white surveyor's pole building itself up, with an optional label on top. |
| `wave` | A tsunami: a stepped wall of see-through water (the mod's `sceneengine:wave` model) rolls in, rises, curls its lip forward and crashes flat with white spray, `debris` blocks tumbling on the crest. Reads best from the front; from the side the layers can look like stacked slabs. |

Test sets: `plans/kit/make.py` writes `kit_rig.json` (house tips into the ground, house splits, log frame folds, wall
bursts), `kit_props.json` (score bar + cut, clock, slot board, pole, a soil chunk lifting out and going back) and
`kit_wave.json` (the wave).

## v0.5 additions: real maps, a cast, menus, checks (2026-12-22)

The engine needs Flashback 0.50.0; `scene.py setup` replaces an older one and keeps the old jar in `run/mods-old`. Replays recorded with 0.43 should still export, but their `pov` cameras have no menus and an empty hotbar.

### Runs with several plans
```
python3 tools/scene.py run a.json b.json --resume        # only what is missing or older than its plan
python3 tools/scene.py run a.json --export --cameras hook,wide
python3 tools/scene.py run a.json --export --edit ../short/edit.json   # only the cameras and moments that edit uses
```

- **Several plans in one command:** all of them are recorded first (without shaders), then all are exported, so the game restarts for shaders once and not per plan.
- **Checks run in the background:** the still frames and the smoothness check run while the game films the next plan. Their results come at the end, with a table of every plan. `--no-check` and `--no-frames` leave them out.
- **`out/run_status.json`** holds the state of every plan and is written after each step.
- **A crash or hang during an export** restarts the game once and exports only the cameras that are still missing. If that fails too, the finished videos are kept, the plan is marked `FAILED` and the next one goes on.
- **Videos are moved** from `run/scene-engine/out/<name>/` to `out/<name>/`. The replay and the log stay in both places.
- **`problems`** from `log.json` are printed right after recording.

### Filming in a copy of a real map
`"stage": {"type": "world", "save": "../maps/castle", "at": [120, 64, -340]}` films in a copy of a real map.

| field | meaning |
|---|---|
| `save` | the save folder (with `level.dat`), absolute or relative to the plan; it is only read, never opened or changed |
| `at` | required: `[x, z]`, or `[x, y, z]` to stand on the first floor below y |
| `dimension` | `overworld` (default), `nether` or `end` |
| `keepEntities` | `true` (default) keeps the map's own mobs, item frames and armour stands |
| `regions` | a number of chunks, `true` (16) or `false`: copy only the chunks within that distance of `at`. Without it, saves over 300 MB are cut to 16 chunks and smaller ones are copied whole |

Every take gets a fresh copy in `run/saves/scene-world-<plan name>`, deleted after the recording. Both save layouts work (`region/` and `dimensions/minecraft/overworld/region/`).

- Nothing is flattened or cleared. The map's mobs, paintings and item frames stay; `"keepEntities": false` removes them.
- Natural spawns are switched off, time and weather are set as on every stage, and the player starts with an empty inventory.
- A map from an older version is upgraded in the copy, without asking.
- If the map can't be opened (data packs that don't load, a newer version), the run fails and says why.
- `"world"`, the save the engine works in, must start with `scene-` and hold only letters, digits, `_` and `-`. Any other name is refused, so the engine can never touch a save you keep.

### Cast: more players

```jsonc
"cast": [
  {"id": "red", "name": "Red", "skin": "red.png", "slim": false, "team": "red",
   "pos": [-7, 0, 0], "face": [0, 0, 0],          // or "yaw": 90
   "gear": {"mainhand": "iron_sword", "chest": {"id": "leather_chestplate", "color": "#ED192A"}},
   "health": 20, "nametag": false},
  {"id": "blue", "name": "Blue", "team": "blue", "pos": [7, 0, 0], "yaw": 90, "gear": {"mainhand": "stone_sword"}}
],
"actions": [
  {"t": 5, "who": "red", "do": "walk", "to": [-2, 0, 0], "id": "red_in"},
  {"after": "red_in.arrived", "who": "red", "do": "duel", "with": "blue", "winner": "red", "until": 280, "id": "fight"}
]
```

Cast members are real players without a client: they walk, jump, fall, get hit and are recorded like anyone on a server. An action with `"who"` is theirs; without it (or with `"player"`) it is the main player's.

| action | what it does |
|---|---|
| `walk`, `sprint` | `"to"`, optional `"speed"`, `"within"`, `"look"`, as for the main player. Steps up one block; a higher wall stops them |
| `stop` | stops walking and leaves a duel |
| `look` | `"at": [x, y, z]`, `"entity"`: a cast id, `"player"`, a label like `"zombie#1"` or a type; or `"yaw"` / `"pitch"` |
| `jump`, `sneak` (`"on": false` ends it), `swing` | |
| `attack` | `"target"`: a cast id, a label, a type or `"player"`. A real hit at a hit's real reach (3 blocks, `"range"`); a miss is `<id>.miss` and a problem |
| `duel` | `"with"`: the opponent. Both circle, hop and hit until one is dead or scene tick `"until"`. `"winner"` can't be killed. `"knockback"` (default 0.5, 1 = the game's own) and `"radius"` (default 3) keep them in the picture. Logs `<id>.end` with the winner |

- **Gear** goes by slot: `head`, `chest`, `legs`, `feet`, `mainhand`, `offhand`. Items can have components, as in `/give`: `"iron_sword[enchantments={sharpness:3}]"`.
- **How long a duel lasts** depends on weapons, armour and `"health"` (1 to 1024). Members don't heal between hits.
- **Skins** go by name, so names must differ (1 to 16 characters, not `Actor`). Without a skin each member gets a different one of the game's own; `"slim": true` picks thin arms.
- **Commands:** `@a` in a plan is the main player only, unless it has a position filter such as `distance=`. A member is `@e[tag=<id>]`.
- `!walkmob`, `!path`, `!face`, `!pose`, `!fight`, a prop's `"follow"`, frame cameras, and the main player's `look` and `attack` take a cast id too.
- **Log:** every member is in `entities` under its id, with `<id>.hurt` {amount, by} and `<id>.death` {by}. An action without an `"id"` is logged as `<who>.<do>`.
- A dead member drops its gear, disappears after a second and doesn't come back.

### Menus

For a `"pov": true` camera, which shows what the player sees, including open menus and the mouse. Needs Flashback 0.50 or newer.

| action | what it does |
|---|---|
| `{"do": "open", "at": [x, y, z]}` | turn to a block (chest, furnace, crafting table ...) and right-click it |
| `{"do": "inventory"}` | open the player's inventory (survival) |
| `{"do": "hover", "slot": n}` | glide the mouse to a slot; `"ticks"` sets how long it takes |
| `{"do": "click", "slot": n, "button": 0, "shift": false}` | click a slot (button 1 = right click, shift = quick move) |
| `{"do": "close"}` | close the menu |
| `{"do": "command", "cmd": "..."}` | run a command as the player, `~ ~ ~` being where they stand |

Menu actions run one after another: a click waits until the mouse has arrived. Slots are numbered as in the game: in a single chest 0-26 is the chest, 27-53 the inventory and 54-62 the hotbar; in the inventory screen 9-35 is the inventory and 36-44 the hotbar.

### Frame cameras, fights and the log
- Subjects can also be cast members, by id.
- Sizes come from the log (`type`, `size`); `"scale"` is only needed for recordings made before the log had them.
- `"still": true` gives one fixed position that keeps the subjects in frame over the whole `from`/`to` range, at least 6 blocks away and further for big mobs. Use it for fights and winner shots, where a following camera lurches.
- `!fight <A> <B>`: two sides fight until one is gone, then `fight.end` is logged with the winner. Works for mobs that wouldn't by themselves: a Warden doesn't dig away, piglins and hoglins don't turn into zombies. Wakes `NoAI` mobs.
- Every entry in `entities` has `type` ("zombie"), `size` ([width, height] in blocks) and an `hp` column (always the last one; look columns up by name).
- Events `<label>.hurt` {amount, by} and `<label>.death` {by} for every watched entity, and `player.hurt` / `player.death` for the filmed player. `zombie.hurt` and `zombie.death` work in `after` for the first zombie it happens to.
- `problems` lists what the plan asked for and didn't get: commands that failed, triggers that never fired, walks that never arrived, attacks that missed, menus that didn't open. An empty list is what you want.

### The edit and its check (`tools/edit.py`, `tools/qc.py`)
`python3 tools/edit.py edit.json` cuts the Short and checks it twice. All fields are explained at the top of `edit.py`.

**Before rendering** it stops (exit code 1, nothing rendered) if a shot, split or band has too little video, if a thing in a shot's `"shows"` isn't in the picture, or if a text sticks out of the frame. The message says what to change, e.g. `extend the camera's "to" by 8 ticks (to 108) and export it again, or start 0.34 s earlier`.

**After rendering** it measures the file: size, fps, picture and sound equally long, held or black pictures, silence inside the speech, loudness (-14 LUFS) and peak.

| Output | What it is |
|---|---|
| `<out>_qc.jpg` | 3 frames of every shot with its time, the words spoken and the verdict; flagged shots have a border |
| `<out>_qc.json` | the same as data |
| last line | `QC PASS`, `QC WARN` or `QC FAIL` (exit code 1) |

- `--no-check` skips it all and writes `<out>_cuts.png` (a frame at each cut) instead.
- `python3 tools/qc.py video.mp4 [edit.json]` checks a finished video again. Without an edit.json it checks the file only.
- `"shows": ["zombie#1", "player"]` on a shot: logged labels, a type (`"zombie"` = any of them) or a cast id. Without it, mob names in the voice are looked for and only warned about; `[]` turns that off.
- It works from the log, so it can't see walls in front of a subject, blocks, items or text props. Look at the sheet.

Other shot and graphic fields:
- `"src": {"file": "clip.mp4"}`: a video from outside, beside edit.json, `"start"` in seconds. Any size; it's cut to 9:16.
- `"crop": "menu"`: fills the frame with the open menu of a `pov` export.
- `{"kind": "image", "file": "logo.png"}` and `{"kind": "card", "lines": ["PLAY NOW", "play.example.net"], "image": "logo.png"}`.
- `"sounds"` take any sound of the game by name (`"entity.ravager.roar"`, `"mc:random/levelup"`) or a file. Music and records are refused.

### What worked: `tools/results.py`

Keeps a ledger of your finished Shorts and compares each one with your own channel, so the next topics come from your numbers.

```
python3 tools/results.py add ../my-short/edit.json --format mechanic --topic creeper --title "How far to run from a creeper"
python3 tools/results.py import posts.csv      # the numbers of published posts, at day 3 and again at day 7
python3 tools/results.py report --lang en      # per format and topic; --out report.md also writes it to a file
python3 tools/results.py next --count 10       # a mix for the next batch
```

The ledger is one JSON line per video, at `--ledger`, else the `SCENE_LEDGER` variable, else `./results/ledger.jsonl` of the folder you run it from. It holds your own numbers, so the tool refuses to write it into this repository unless git ignores that path.

`import` reads a CSV with a header line (comma or semicolon) or JSON (a list, or `{"rows": [...]}`), one row per published post:

| Column | |
|---|---|
| `network`, `channel`, `title`, `published`, `views` | needed; `published` is `2026-03-01` or `2026-03-01T17:00` |
| `url`, `id` | match a row to its video (else the title does) |
| `watch`, `skip`, `comments`, `likes`, `shares` | average seconds watched, % swiped away, counts |
| `format`, `topic`, `hook`, `length` | for videos that were never added with `add` |

A post is judged by its views divided by the median of what the same channel published on the same network within 14 days of it (`--window`). Average watch time is stored but never ranked. Counted apart and never scored: posts younger than 3 days, posts the network never showed (under 5% of the channel's better posts), reposts, and channels with under 8 other posts or a median under 100 views.

| Verdict | When |
|---|---|
| SCALE | 5 or more videos, median at least 2x the channel |
| STOP | 10 or more videos, median at or below the channel's (up to 1.1x) |
| keep | 10 or more videos, in between |
| test | everything else: film up to 5 before deciding |

`--network` and `--channel` (can be given several times) narrow `report` and `next`; `--lang tr` (default) or `en` sets the language of the output.

Test plans: `plans/cast_test.json`, `plans/menu_test.json`, `plans/fight_test.json`.
