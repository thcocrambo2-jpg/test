# Style: Recreating a reference video ("prestige handheld")

**Status:** liked by the user (2026-12-31) on Y165 and Y166, the Diwali party clips recreated from a downloaded reference video.

## How to do it

1. **Break the reference down properly.** Use the portable ffmpeg in the scratchpad (`pip install imageio-ffmpeg` in a venv). Detect the cuts with `select='gt(scene,0.08)',showinfo` and pull frames at 2 fps into a contact sheet. Note each shot's length, framing, angle, camera movement, the lighting and her reaction beats.
2. **Copy the structure, not just the story.** Long held takes stay long. A fast montage stays a montage of roughly one-second cuts. The user can have as many 5 s or 10 s clips as the story needs; split them where the reference actually cuts.
3. **The camera always moves:** "a constant, gentle handheld float, drifting and breathing slightly, with a slow arc around her and a slow push in toward her face, at her eye level, the lens slightly long". Never write "holds still".
4. **Angles:** over-the-shoulder, his shoulder a dark blurred shape filling the right edge, her face slightly left of centre, framed from the top of her head to her collarbones.
5. **Light:** describe the reference's exact light: the colour of the key, which side it comes from, the fill, the rim, the background bokeh, and the contrast.
6. **Reactions carry it.** Write the micro-beat sequence: where her eyes go, a swallow, a smile tugging at one corner and fading, brows lifting a fraction, the lips pressing together. Add: "Her reactions carry the scene: small, real micro-expressions in her eyes, brows and lips, never exaggerated, her eyes always their natural size."
7. **Change anything the rules forbid**, such as a relative as the partner, sindoor, or a real person's photo used as a ref.

Liked examples (the user said the expressions were "top notch"): `tmp/story2/videos/Y165_diwali_open_A2.txt`, `Y166_diwali_longtake_B2.txt` and `Y168_night_talk_A2.txt` (all in LIKED_PROMPTS.md). What they share: long over-the-shoulder takes of 5–10 s with the camera always floating, one exact light description, and her reaction written as a sequence of tiny beats (eyes moving between his, a dart to one side and back, brows lifting or drawing together a fraction, lips pressing together, a swallow, a smile that starts at one corner).

## Review loop (learned on Y167 → Y171/Y172)

- **How to review:** when the user asks for a review, find only that clip in the gallery with `GET /gallery?kind=video&q=<a unique phrase from its prompt>` and download it to `tmp/story2/review/`. Make a 4 fps contact sheet, judge it, then delete `review/`. Never delete anything on the pod.
- **Don't cram the montage.** Eight cuts in 10 s made her face change between shots and opened on a shot that wasn't in the prompt. Use at most three shots per 5 s clip and split the montage into several 5 s clips instead.
- **Fix the first frame:** "The very first frame is already this shot: …", and add "Her face is exactly the face in <Picture 1> in every shot, never changing."
- **Show her face at least once per clip,** and don't repeat the same back close-up.
- **Check copied wording.** "His dark hands" carried over from the Morocco prompt made an older Indian man's hands dark and young. Describe the partner's hands to match him: "older, wrinkled, wheat-brown, grey hair on the forearms".
