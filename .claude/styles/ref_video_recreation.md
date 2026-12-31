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

Liked examples: `tmp/story2/videos/Y165_diwali_open_A2.txt` and `Y166_diwali_longtake_B2.txt` (also in LIKED_PROMPTS.md).
