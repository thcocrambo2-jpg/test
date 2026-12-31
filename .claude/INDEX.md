# Index of saved styles and guides

When a style is named ("blue light", "our cinematic thing", "Nolan" and so on), look it up here first. Paths are from the repo root.

| Name the user uses | What it is | Where it is saved |
|---|---|---|
| **Prompt guide** | How to write a Radha R2V clip by hand. Hard rules: no generator, only the refs on screen, the checks before queueing | [.claude/PROMPT_WRITEUP.md](PROMPT_WRITEUP.md) |
| **Liked prompts** | Every R2V prompt the user said they liked, verbatim, with their comment | [.claude/LIKED_PROMPTS.md](LIKED_PROMPTS.md) |
| **Blue light / blue hour** | Cool blue dusk with a warm key on the face, low-key and shallow. Video | [.claude/styles/blue_hour.md](styles/blue_hour.md) |
| **Cinematic (v2)**, "our cinematic thing" | The default style for any "cinematic" image ask: Krea2 "cinematic v2" preset, Indian OTT drama frame, a new scenario each time | `aws_sniper/chat2prompt/base_prompt_cinematic-v2.md` (memory note `cinematic-v2-default`) |
| **Cinematic short** | A lighter image style. Use it only when the user names it | `aws_sniper/chat2prompt/base_prompt_cinematic-short.md` (memory note `cinematic-short-style`) |
| **Warm lamp** (night) | "a single warm lamp just out of frame, low and to one side, warm light raking across her skin with deep, soft shadows". The usual night look for intimate clips | PROMPT_WRITEUP.md, "Lighting lines that worked" and "More lessons" |
| **White light** | "soft, clean, neutral white light from one side … no yellow or orange tint" | PROMPT_WRITEUP.md, "More lessons" |
| **Grey fever afternoon** | "soft, grey afternoon daylight through drawn curtains" | PROMPT_WRITEUP.md, "More lessons" |
| **Nolan style** | Described, never named: a large-budget prestige film on 70mm, deep blacks, practical light, slow dolly and crane, pulsing orchestral score | PROMPT_WRITEUP.md, "More lessons" (examples Y29, Y37) |
| **Wild / hardcore solo** | Hard and fast, sudden spikes of moans, "intense and raw but real", no words when she's alone | PROMPT_WRITEUP.md, "More lessons"; liked example Y69 in LIKED_PROMPTS.md |
| **Filmy** ("filmy style", "same filmy stuff") | Indian OTT prestige drama: camera always floating, over-the-shoulder long takes, micro-expression beats, one exact light per story, hesitation beats | [.claude/styles/filmy.md](styles/filmy.md) |
| **Recreate a reference video** / "same camera, lighting, reactions as the ref" | Shot-by-shot copy of a downloaded video's structure: long handheld over-the-shoulder reaction takes, exact light, montage cuts | [.claude/styles/ref_video_recreation.md](styles/ref_video_recreation.md) |
| **Candid event** | Public event, long lens from across the room, a little handheld, she's unaware of the camera, no music, only the room | Examples: `tmp/story2/videos/Y96_event_candid.txt`, Y104 to Y107 |
| **Still-camera film frames** | Every shot locked off on a tripod, composed like a film frame, a mix of medium and close shots (not all close-ups) | Examples: `tmp/story2/videos/Y85_mall_quickie_still.txt`, Y86, Y87 |

## Characters and refs

- **Radha story characters and refs:** `tmp/story2/HANDOFF_RADHA.md`, `tmp/story2/STORY_CONTEXT.md`
- **Anjana and Meenakshi (and the shared Jiju refs):** `tmp/story2/NEW_CHARACTERS.md`
- **Body refs:** always use the woman's naked-body ref for her shape. When she is dressed, label it "used only as a reference for her shape and proportions… in the video she is fully dressed".
