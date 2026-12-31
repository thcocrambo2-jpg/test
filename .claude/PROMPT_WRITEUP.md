# How to write Radha clips (what works, 2026-12-30)

Paths in this file (`refs/…`, `videos/…`, `queue_vid.py`) are relative to `tmp/story2/`.

Saved styles (blue hour, cinematic, Nolan and the rest) are listed in [INDEX.md](INDEX.md).

## Hard rules (read first, every time)

1. **Never use `story_gen.py` or any other generator script** for a new clip, not even as a starting point. The user said "dont use generator. write like these". Write every prompt by hand, from scratch, in the style below.
2. **Copy the style of the prompts in [LIKED_PROMPTS.md](LIKED_PROMPTS.md).** Part 1 holds the four old prompts the user gave as the model. Part 2 holds every prompt the user later said they liked, with their comment. If clips start to drift, reread both files before writing the next one.
3. **Only the refs that the shot shows**, usually 3–5. Never all 9.
4. **No long rule blocks.** No hair-lock paragraph, no body-shape breakdown, no dialogue-rules paragraph. Describe the shot in plain words.
5. **Always include her naked front ref for body shape** (`radha_nude_front.png`, `anjana_nude_front.png`, `meenakshi_nude_front.png`) in every clip of a woman, even face-only close-ups and clothed clips. Label it "used only as a reference for her shape and proportions, never as a framing or a shot", and add "in the video she is fully dressed" when she is. The user asked for this on 2026-12-31.
6. **Random seed stays on** unless the user names a seed, or asks for "same seed", in that same request.
7. **Print the whole prompt and check it before queueing** (see "Before queueing" at the end).

These are the rules for writing a Radha R2V clip prompt. They were confirmed on 2026-12-30: after the switch from the `story_gen.py` generator to short hand-written prompts, the user said the new clips "look good".

## The lesson

The generator made worse clips for two reasons:

1. **It always used all 9 reference images.** That included her back and nipple pictures and his face and full body even when they weren't on screen.
2. **It added long rule blocks to every prompt:**
   - a full hair-lock paragraph and a body-shape breakdown
   - rules about redness, eye size and "never an exaggerated face"
   - a long paragraph of dialogue rules
   - the "every shot a close-up… even when two or three are in the frame" line

All of that extra text competes with the shot itself, and the model loses detail and expression.

The fix is to write each prompt by hand, keep it short, and use only the references that the shot shows.

## References: only what's on screen

| On screen | References |
|---|---|
| Her face | `refs/radha_face.png` |
| Her clothed figure, or hair matters | `refs/radha_full_pick.png` |
| Her naked front | `refs/radha_nude_front.png` |
| Her naked back, rear view | `refs/radha_nude_back.png` |
| Her breasts close | `refs/radha_nipple.png` |
| His face visible | `refs/vikram_face.png` |
| His body visible | `refs/vikram_nude.png` (naked) or `refs/vikram_full_pick.png` (clothed) |
| His penis | `refs/x_penis.png`, described as "of a modest, average size" |
| A specific room or outfit | its bg or flat-lay picture |

Typical clips need 3–5 references:
- Y10 handjob from above: 4 references.
- Y11 waking up and walking to the bathroom: 5 references.
- Y12 facial: 4 references.

Leave out his face whenever his face is off-frame.

## Prompt structure: short, in plain words

```
subject_definitions:
<Subject 1> is the younger woman whose face is in <Picture 1> and whose naked body is in <Picture 2>.
<Subject 2> is the man whose penis is in <Picture 3>.

summary:
[reference generation] The target video is a vertical 9:16 <single close shot / sequence of N shots> <when/where>: <one or two sentences of what happens>.

retention_analysis:
<Subject 1> (appears in [Shot 1]): fully_preserved - an adult woman of 24: face exactly as in <Picture 1>, features unchanged; long, straight black hair, open and untied, <how it falls in this scene>; nose stud and skin tone as in <Picture 1>; her own natural body exactly as in <Picture 2>; glass bangles and mehendi on her hands.
<Subject 2> (appears in [Shot 1]): fully_preserved - an adult man of 36: ...; his face is never in the frame.

detailed_description:
The target video is a live-action, cinematic, explicit vertical film in <N> shot(s), lit by <ONE lighting sentence>, muted warm colours, shallow depth of field and creamy bokeh, gentle film grain, true-to-life skin texture, realistic anatomy and motion, natural human behaviour. Expressions stay subtle and natural, never exaggerated. Nobody ever looks into the lens.
[Shot 1] 00:00–00:05. Vertical <framing and angle>: <the action as a sequence of small, concrete, natural beats>. The camera <holds still / moves slightly with his breathing>.

overall_soundscape:
<room sounds>, <action sounds>. (S1) says softly, <d>[Hindi] ...</d>

non_diegetic_music:
<one short line>.
```

Remove "explicit" for clothed clips.

## Lighting lines that worked

- **Night, warm:** "lit by a single warm lamp just out of frame, warm amber light with soft, deep shadows".
- **Morning:** "lit by soft morning daylight through sheer curtains, diffused, warm light with gentle shadows".
- **Backlight:** the lamp off-frame on the far side, opposite the camera, so a warm rim outlines her hair, face and shoulders.
- **Insta bright:** bright, soft, even light from the front from an unseen source, with the background slightly darker.

## Writing the action

- **Small beats in order:** write a few small, concrete beats one after another. One example: her eyes lift to his face for a moment and drop again, a slow breath through parted lips, a small private smile, she pushes her hair back with her wrist and keeps going.
- **Everyday mannerisms:** rubbing an eye with the back of her hand, a slow yawn, staring at nothing for a moment, scratching the back of her head, a soft laugh through her nose, wiping the corner of her mouth with one finger.
- **Real reactions:** a slight flinch, then a real, happy smile. Never write big emotions.
- **Name the framing exactly:**
  - "close shot from above, slightly angled to one side"
  - "close shot from the side at her eye level, framed on her face and bare chest"
  - "medium shot from behind, at standing eye height"
  - When his face must stay out, write "framed from his chest down".
- **Keep positions fixed:** if nobody should move between shots, say so. For example: "she never turns; only the camera moves."
- **Keep the beats few:** 2–4 beats in 5 seconds and 4–6 in 10. Too many and the clip looks rushed and fake.

## Still apply

- **Banned words:** glow, shimmer, golden, gold, sharp, crisp, vivid, bounce, reluctant, resigned, blush, flush, pout, bite/biting/bitten. Check before queueing:
  ```
  grep -iE "glow|shimmer|golden|gold|sharp|crisp|vivid|bounce|reluctant|resigned|blush|flush|pout|bit(e|ing|ten)" videos/<name>.txt
  ```
- **Dialogue:** Hindi only. Words go only in the soundscape `<d>` lines. Everywhere else, **including the summary**, write only "says something", "whispers something" or "asks something", plus how it's said (low, firm, urgent, half laughing). Never write what is said or what it's about. So not "tells him her sister must never find out", not "asks where she disappeared to", not "explains it would take ten minutes", not "mutters a sorry". (The user caught this in summaries on 2026-12-31.) Each line is spoken once. No line starts with a standalone word.
- **Lens:** nobody looks into the lens, except in POV, selfie or reel shots. For those, say so explicitly.
- **Banned refs:** never use the all-fours refs.
- **Story rule:** Radha doesn't get married in this story.

## Files and queueing

Write two files, then queue. This adds the clip to the top of the queue; add `END=1` to put it at the end:

```
tmp/story2/videos/<name>.txt
tmp/story2/videos/<name>.refs.json   e.g. ["refs/radha_face.png","refs/radha_nude_front.png","refs/x_penis.png"]

cd tmp/story2
ASPECT="9:16 (Portrait Widescreen)" PRESET="cinematic v2 - landscape lq" STEPS=preset SECS=5 python3 queue_vid.py <name>
```

- For hq, use `PRESET="cinematic v2 - landscape hq"`.
- For 3:4, use `ASPECT="3:4 (Portrait Standard)"`, and write "3:4 portrait" in the prompt.

## Examples to copy

These clips came out well:
- `videos/Y10_hj_top_clean.txt`: one close shot from above, 4 references.
- `videos/Y11_wake_naked.txt`: three shots (sleep, sitting up half-asleep, a rear-view walk), 10 seconds, 5 references.
- `videos/Y12_facial.txt`: one close side shot of her face and chest, 4 references.

The older prompts the user liked follow the same style: the bed coffee, Didi leaving, the bathroom-door kick and the babydoll morning.

## Close-up-only clips (learned on Y33 → Y35)

- **Full-body references pull a wide shot.** If a clip must start on a close-up, drop the full-body pictures (`radha_full_pick`, `radha_nude_front`). Use only the face picture, plus `radha_nipple` when her breasts are shown. Describe the hair in words.
- **Say it outright:** "The very first frame is already a tight close-up of … filling the frame; there is no establishing shot, no wide shot and no full-body shot anywhere, and nothing below her chest is ever seen." Start every shot line with "Tight vertical close-up".
- **Keep her head still:** in kisses, write "she leans slightly into him, her head level and still" and "Her head stays steady throughout, never tipping back". Don't write "her head tips back" anywhere in the clip.

## More lessons (Y36 → Y64)

- **Naked-body ref with close-ups:** to give her body shape without pulling a wide shot, label it: "whose body shape is in <Picture 2>, used only as a reference for her shape and proportions, never as a framing or a shot".
- **POV clips:** pass only the penis ref for him (`refs/x_penis.png`), not his body. In POV a look at the lens is allowed; say so explicitly.
- **Eyes too large:** write "her eyes always their natural size". Never use the word "widen".
- **Nervous eyes:** "she doesn't look into his eyes; her eyes dart nervously to the side and down". This works better than any named emotion.
- **Fast sex positions:** don't use a straight front or back view. Use "high three-quarter view from above", "top-down" or "low three-quarter view", and change the angle between cuts.
- **Hair during cowgirl:** she rakes her fingers up through her hair and scratches at her scalp, then lets it fall. She does not hold it up.
- **Unwilling or dutiful acts:** show it with small things: she touches him with only two fingers (red nails), a flat expression, a short sigh, then she keeps trying.
- **Gagging:** "a natural gag, no smile, she keeps going, her eyes lift to his face (not the lens)".
- **Ramp / audience shots:** the camera sits off to one side of the ramp, not centred. She looks straight ahead, never at the camera. For telephoto, write "long telephoto lens from the audience, compressed background, only her gestures readable" and add a follow-spot.
- **Lighting lines that also worked:**
  - **White:** "soft, clean, neutral white light from one side, from a source out of frame, no yellow or orange tint".
  - **Fever afternoon:** "soft, grey afternoon daylight through drawn curtains".
  - **Opposite-side warm:** "a single warm lamp just out of frame, low and to one side, warm light raking across her skin with deep, soft shadows". To have her turn into the light, put the lamp on the camera's side.
- **"Like a Nolan film":** describe it, never name him: "shot like a large-budget prestige film on 70mm: deep blacks, practical light only, slow dolly and crane moves, a pulsing orchestral score".

## Props and objects (learned on Y65–Y68)

- Give the object its own line in subject_definitions ("The dark brown, realistic silicone dildo with a suction-cup base is exactly the one in <Picture 3>.") and its own retention line listing the shots it appears in.
- Solo clips that the user liked: 3 refs (face, nude front or nude back as shape only, the object), three shots: a close angled body shot, then a tight close shot of the action, then a tight face close-up with her head steady. Liked: Y65, Y67, Y68 (see LIKED_PROMPTS.md). Y66 (riding it upright) was not picked.

- **Wild / hardcore solo (Y69, liked):** "wild and determined… pumps it hard and fast… sudden, loud spikes of moans". Swap the "subtle, never exaggerated" line for "Her expressions are intense and raw but real, never cartoonish". Use a pulsing bass beat for the music.
- **Dialogue must make sense.** When she is alone, she doesn't talk: write "No words at all: only wordless moans, gasps and panting." Only give her lines when someone is there to hear them (a partner, a call). The user said that talking to herself "doesn't make sense".

## Before queueing

1. Print the whole file and check that all six sections are there: subject_definitions, summary, retention_analysis, detailed_description, overall_soundscape, non_diegetic_music.
2. Check that the shot times add up to the clip length (5 s or 10 s).
3. Run the banned-word grep.
4. When editing a prompt with Python, slice shots on `t.index('\n[Shot 1] 00:00')`, never on `'[Shot 1]'`. That text also appears in retention_analysis, and slicing on it broke Y15b and Y20, which lost their middle sections.
