# Step 7: Check before showing

Run this on the script + shot plan before showing the user, and on any finished cut they send (give timestamps).
Fix what fails first. Say what you checked.

## Topic
- [ ] A normal player wants this or argues about it (not just a clever fact).
- [ ] The answer can't be guessed from the title.
- [ ] Not a copy of an existing big Short's angle; if the topic was done, ours has a different twist.

## Script
- [ ] Sentence one has the number or the curiosity gap, with no build-up.
- [ ] The pace fits the planned length (English 3.8-4.0 words/s, Turkish ~2.2); `check_script.py --lang` passes with no FAIL.
- [ ] Every claim is sourced in `2-facts.md`, true as worded, for the stated edition/version (in Turkish the checker lists them).
- [ ] No hedging words; no repeated openers; crutch words at most twice.
- [ ] Ends on a twist or a joke + a physical punchline. No outro.

## Picture
- [ ] Frame 0: voice starts, the subject is big and unobstructed, something moves within 0.5 s.
- [ ] Every sentence's shot shows exactly what it says, at that moment.
- [ ] Every claim has a visualization that shows it (not a mob standing still).
- [ ] Every line's Build cell is filled and the thing is on screen. If the user asked for props/graphics, every line has one.
- [ ] Every line that describes an action shows that action happening, on its words.
- [ ] The user's own asks (style, props, length) are all met. Defaults never override what they asked for.
- [ ] Named actions are shown in full: cause and result, with sound.
- [ ] No action before its line, and each action lands on its word (not a beat late). No dead time at the start of any shot.
- [ ] Logic holds: no items from nowhere, no gaps in sealed spaces, no teleports, no clipping, no pop-ins.
- [ ] No graphic repeats the words; no generic non-game UI, crude wireframe boxes or game pauses.
- [ ] Graphics are the game's own interface or drawn in the Minecraft font, in the colour code (red bad, yellow
      items/numbers, aqua Nether/diamonds/mobs, green good, purple enchants/End); each lands on its word or up to
      0.25 s before it.
- [ ] Cuts every 1.5-2 s on idea changes; transitions under ~10 % of cuts (whips ~3 at most, white flash = time passes,
      zoom blur = into a detail); one camera per action (the same action never shown twice).
- [ ] The camera either moves (~0.45 s, even ease, mostly push in / pull back) or is locked still: no slow drift. The
      hook has the fastest move.
- [ ] Framing: the line's subject is ~30-40 % of the frame height, centred, the graphic above it, the caption below;
      60 %+ only about 1 shot in 5 (plus the hook). Counters tick on the physical event.
- [ ] The ending shows the character or the punchline, and the last frame IS the punchline.

## Finished cut only
- [ ] `python3 engine/tools/qc.py short.mp4` ends in PASS, or WARN with each warning looked at. Then open `short_qc.jpg`:
      it doesn't know about walls, blocks and items, or whether the picture is any good.
- [ ] Every camera's `smooth:` line from the run said OK or WARN (no FAIL), and each WARN second was watched frame by frame.
- [ ] `python3 engine/tools/check_smooth.py short.mp4` passes: no frozen frames, no frame stepping backwards, no camera
      lurching fast-slow. It prints the seconds; give them as timestamps if anything is flagged.
- [ ] Loudness about -14 LUFS; the last line as loud as the rest.
- [ ] No black flashes, stutters or frames lost at the end.
- [ ] Captions readable on a phone, never covering the key action.
- [ ] Title: short, the want plus the hook ("The perfect way to get netherite!"), no clickbait the video doesn't pay off.

## How to report
List the three worst problems first, each with the fix. Then the rest. Never say "looks great": the useful answer is
a list of what is still weak.
