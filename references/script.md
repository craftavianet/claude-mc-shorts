# Steps 2-4: Facts, script, proofread

## Part 1: Facts
- Every number and every "this happens" claim gets a source: the Minecraft Wiki page (with the section), the game's
  code if the user can read it, or an **in-game test** (give the exact commands so the user can see it themselves).
- Note the **edition and version** each fact is true for. Java and Bedrock differ often (mob caps, damage, spawning).
  If a fact depends on difficulty (Easy/Normal/Hard) or local difficulty, say which one the script means.
- Web snippets and forum answers are leads, not sources. They're often from old versions.
- Do the maths yourself and show it (e.g. "a 1-in-20 chance, then another 1-in-20 = 1 in 400").
- Anything you couldn't confirm is marked **UNCONFIRMED** and stays out of the voice-over.

## Part 2: Writing the script

### The shape that the biggest Minecraft explainers use
- A **question hook**, then a ladder of **"But..." catches**, each one flipping what the viewer just thought.
- **Short, flat sentences.** Numbers people can picture. Lines that read like a stat sheet sound machine-written.
- Calibrate on real Shorts: transcribe 3-5 of the biggest Shorts in the user's niche and match their sentence length.
- **No side facts** (a second mechanic that isn't the point) and **no tours** of biomes or structures.
- Every time the script changes, show it again **as one plain block**, never "the 8-line version".

### The hook (sentence one)
- The voice starts on the very first frame. **No silent lead-in, no "Hey guys", no build-up.**
- Sentence one carries the shocking number or the curiosity gap. A hidden rule plus a small teaser beats a stat.
  Shape: "<everyday thing> secretly <surprising rule>... <teaser>." (Write your own; check the claim before using it.)
- Something visible happens within half a second (it's planned in step 5, but write a line that has an action in it).
- Measured on a real repost: the same Short with only its first 0.7 s re-cut (voice on frame 0, character big,
  event early) went from ~45% to ~80% of viewers staying. The first second decides the video.

### Pace and length
- **English: 3.8-4.0 words a second.** 50 s ≈ 200 words, 30 s ≈ 115 words. Slower reads as boring on Shorts.
- **Turkish: about 2.2 words a second** (longer words, same speed of speech): 20 s ≈ 45 words, 30 s ≈ 65. The word counts
  below are English; roughly halve them.
- A single fact needs 80-95 words (~25 s). A myth or a story needs 100-200. Past ~95 words, every sentence needs a
  new picture.
- One idea per sentence. Short sentences. A list of three can go fast (one shot per item).

### Voice
- **Confident claims only.** No "might", "maybe", "we don't know yet", "I think". If you aren't sure, cut the line.
- Every voiced claim is literally true. If the hook picture exaggerates (a whole army hit at once), the exaggeration
  lives in the picture only, and the description says it's a recreation.
- Second person ("you") pulls people in: "You wake up in a prison. All you have is a bucket."
- Write numbers the way the voice tool should say them: "Fortune Three", "two thousand and thirty-one" only if the tool
  mangles digits (test once). Roman numerals and units confuse most TTS voices.

### Endings
- End on an idea, not a fade: an ironic or funny twist that flips the whole video, or a joke line followed by a
  physical punchline (the last word lands as something flies into the lens).
- The last frame is the punchline. No outro, no "subscribe".

### Structures (pick the one that fits the format)
- Perfect way: hook → step 1 (mechanic) → step 2 → step 3 → result with the number → twist ending.
- Escalation ladder: hook → you do X → "but smarter players..." → you counter with a mechanic → repeat 4-5x →
  joke ending.
- **What the biggest ones share** (measured on 12 Shorts from one channel, 43K to 9.3M views):
  - The viewer is inside the problem ("you" is 4-8 % of the words), about something every player meets: falling,
    being trapped, being raided, PvP.
  - A "But…" or "So you…" turn every 4-6 s.
  - Real numbers, and an exact clever answer.
  - A puzzle the viewer can argue with gets comments. The 9.3M one has a death clock, four odd items and a fix
    measured in eighths of a block, and got 1,700 comments of people offering their own escape.
  - Trivia lists and stories the viewer only watches did 3-50x worse in the same set.
- **No pauses** longer than ~0.35 s between words, and the video ends within 0.5 s of the last word.
- With nothing: "You're stuck in <place>. All you have is <thing>." → problem → surprising mechanic → new problem →
  ... → a short payoff line that names the cost ("And you're out. It took three in-game weeks.").
- Rarest/most: hook with the final number → climb from common to rare → the twist that's rarer than anyone guessed.
- Myth bust: "You think X." → "Actually Y." → proof → the twist.

## Part 3: Proofread (after `scripts/check_script.py` passes)
`python3 scripts/check_script.py script.txt --lang tr` (the default) or `--lang en`. In Turkish it also prints every sentence
with a number or a word like "en", "hiç", "tek", "sadece": each needs its source in `2-facts.md`. It can't tell if it's true.
Check by hand:
1. **No two sentences in a row start with the same word**, and crutch words ("But", "So", "Now", "secretly",
   "actually") appear at most once or twice in the whole script.
2. **No word repeated inside one sentence** for no reason ("the chest holds... the chest opens").
3. **Every claim is true exactly as worded.** "Faster than anything" is false if a beacon beats it.
4. **Every instruction says how**: "4 blocks of iron in a T, pumpkin on top", not "build the golem".
5. **Read it aloud at speed.** Anything you trip on, the voice tool will too.
Report what you found and fixed in `4-proofread.md`.
