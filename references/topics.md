# Step 1: Topics and formats

## Start from the user's own results
`python3 engine/tools/results.py report` compares every published video with the median of **its own channel** in the same
weeks, per format and per topic; `next` turns that into a mix. Read both before pitching. If there is no ledger yet,
start one: `import` the channel's published posts (CSV or JSON, columns in the tool's help) with a `format` per row.
- **Views against the channel median decide**, not average watch time: a video far above the rest can have a low one.
- **SCALE** (5+ videos, median 2x the channel or more): make more of it, up to half of a batch, each with a new problem
  and a new twist. Look at its best three and say what they share.
- **test** (under 5 videos, or undecided): finish the five before saying anything. A new format is **filmed as 5 videos
  first**, and only one new format at a time, or you won't know what worked.
- **STOP** (10+ videos at or below the channel median): no more of these, however well one was made.
- Reposts and posts the network never showed (often 0-20 views) say nothing about the format; the report keeps them
  apart. Don't upload the same video twice.
- Networks differ: a format can carry one and do nothing on the other. Say which one a claim is about.
- Say the count with every number ("3 videos, 5x: promising, not proven"). A topic rule below that the user's own
  results contradict loses.

## The one rule that decides views: players have to WANT it
Measured across the biggest Minecraft explainer channels: the Shorts that do 2-5 million views are about **things
every player wants or argues about**: netherite, diamonds, emeralds, the End Portal, villager trades, Mending, XP,
the Warden, an unbeatable base, trapping a friend, escaping somewhere. The ones that stall at 100-200K are about
clever but niche mechanics (moon phases, an obscure potion, facts "hidden in the code").
**Production quality doesn't rescue a topic nobody wants.** The same creator's best-produced Short can be his
biggest miss because the topic was a real-world curiosity, not an in-game want.

So: **the topic is a want. The clever mechanic is the twist inside the video, never the topic.**

## Where good ideas come from
1. **Invent first, check second.** Start from the game's exceptions: rules with a surprising edge, numbers nobody
   would guess, two mechanics that interact in a way nobody expects. Write the idea down before you search anything.
   Once you've seen what's out there, the fresh angle is gone.
2. **The guess test.** For each idea ask: *could a normal player guess the answer?* If yes ("get an ender pearl",
   "use a totem"), drop it or find the twist past it. "Everyone knows that" kills a Short.
3. **Then check:** search YouTube Shorts for the topic. If a big Short already told it the same way, either find the
   part they got wrong or left out, or drop it. Being first on a new update's feature is worth a lot; cover new
   features within days of release.

## Formats that work (pick one per Short)
- **"The perfect way to <want>"**: a step-by-step where each step is a real mechanic, ending with the result.
  Title pattern: "How To <everyday goal> Perfectly...", "The perfect way to <goal>!"
- **Escalation ladder**: you do X → "but smarter players..." counter it → you fix it → "but pro players..." →
  fix again. 4-5 rounds, each fix a small cliffhanger. Great for traps, bases, PvP, escapes.
- **"Stuck in <place> with nothing"**: a puzzle story in the second person. Each step must unlock the next through a
  **surprising** mechanic, and the stakes grow. List the place's resources and the links between them first. **If
  there aren't about 5 links that each surprise, don't write it**: it collapses into the obvious answer or a grind
  (repeating one action a hundred times is not interesting).
- **Tier list / "how every player"**: noob → average → pro → genius, each doing the same goal differently.
  Works, but viewers tire of the title; vary it.
- **Rarest / hardest / most <x>**: a ranked climb to a number nobody would guess. Put the number in sentence one.
- **A mechanic told as a mob's secret life**: a real rule framed as a story about what a mob "thinks" or "wants".
  Story framing beats a plain tip by a wide margin.
- **Myth bust**: "You think X. It actually does Y." Needs a hard number and proof on screen.
- **Experiment**: "What happens if <extreme>?" with a measurable result.
- **Two-character story** (12-25 s): two friends, **one tiny problem, one physical twist**. No lesson, no advert, no
  narrator explaining. Line 1 is the problem, said by one of them in the first second ("Is there any food left?"); the
  other makes it worse or solves it the wrong way; the twist is something that **happens** in the picture (the bridge
  drops, the door won't close, the chicken gets the house), readable with the sound off, and it is the last frame. One
  place, two people who look clearly different, 3-5 short lines. `"cast"` makes it filmable (`references/plans.md`).
  It hasn't been made with this engine yet: film **one test** and check that the acting reads before planning five.

## Pitch format (what to show the user)
For each of 5 pitches, one block:
```
1. <Title>  [format]
   Hook: "<the first sentence, word for word>"
   Why players want it: <one line>
   The twist nobody guesses: <one line>
   Already done? <what you found, or "nothing on-topic found">
```
Put your recommendation first and say why. If two pitches in a row get rejected, stop and say the topic family may be
the problem, rather than spinning out more of the same.

## Comment bait (use carefully)
Leaving out one obvious counter ("you forgot the totem!") makes people comment, and comments push the Short. Only
leave out things that are really counters, never something that makes the video wrong.
