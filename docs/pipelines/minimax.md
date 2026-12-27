# Video with sound (MiniMax H3)

Three tabs on one model family. **🎥 MiniMax I2V** animates an uploaded
image, **🎞️ MiniMax T2V** builds the clip from the prompt alone, and
**🖼️ MiniMax R2V** builds it from up to nine reference pictures — see
[Reference to video](#reference-to-video). All three come back **with a
soundtrack**. For someone using the tabs, and for someone changing the
graph.

MiniMax H3 is a packed audio+video DiT: one sampler pass produces the
frames and the audio together. That is the difference from Wan, and it is
why the prompt on these tabs describes what things *sound* like as well
as how they move.

Feature keys `minimax_i2v`, `minimax_t2v` and `minimax_r2v`. Built by
[`ember/pipelines/minimax/workflow.py`](../../ember/pipelines/minimax/workflow.py),
with the model facts in
[`ember/pipelines/minimax/constants.py`](../../ember/pipelines/minimax/constants.py).

## One builder, two tabs

The core `MiniMaxH3ImageToVideo` node takes an **optional** first frame.
That is the whole reason one builder serves both tabs: text-to-video is
the same graph with `LoadImage` left out. The two field lists are the
same list with `image` swapped for `aspect`.

## The download

Both features share one asset group, so granting both downloads the
weights once — and it is the largest download in the app:

| File | Size |
| --- | --- |
| `minimax_h3_fl2va_pruned_int8_convrot.safetensors` — the diffusion model, int8 | ~21 GB |
| `qwen3vl_32b_minimax_h3_int8_convrot.safetensors` — the 32B Qwen3-VL text encoder, int8 | ~27 GB |
| video VAE (fp16) and audio VAE (fp32) | ~5.8 GB |
| `minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors` — the turbo LoRA | ~2 GB |
| **total** | **~56 GB** |

## The graph

Transcribed from the two "Custom Prompt" workflows in
`hearmeman/comfyui-minimax-template:v8`, the way the V2 graph was. Every
node used is core ComfyUI — `UNETLoader`, `CLIPLoader(type="minimax")`,
`VAELoader` ×2 (video and audio), `LoraLoaderModelOnly`,
`MiniMaxH3ImageToVideo`, `BasicGuider`, `RandomNoise`, `KSamplerSelect`,
`BasicScheduler`, `SamplerCustomAdvanced`, `VAEDecode`, `VAEDecodeAudio`,
`CreateVideo` and `SaveVideo` — so **no node pack is installed** for this
feature.

Three of the template's nodes were left out on purpose:

- **KJNodes' `ModelPreviewOverrideKJ`** — a latent-preview override,
  purely cosmetic.
- **`VHS_VideoCombine`** — `CreateVideo` takes an `audio` input, and it
  plus `SaveVideo` is what the Wan tab already writes MP4s with.
- **`ExtendIntermediateSigmas`** — the template bypasses it (`mode: 4`).
  It belonged to the old 4-step turbo LoRA and was switched off when the
  template moved to the 8-step one used here; running it would add two
  sampler steps the LoRA was not tuned for.

There is **no negative prompt and no CFG**: like Flux, the model is
guidance-distilled and runs through a `BasicGuider`. The 8-step turbo
LoRA is on at 0.8 — the template titles it "Always On, Don't Touch" — and
the sampler block is that LoRA's recipe: `BasicScheduler` `simple`,
euler, no guidance.

Those are the defaults, and the built-in model's recipe. A checkpoint's
record can name its own (see [Model recipes](#model-recipes)): Eros Max's
turbo-hybrid has turbo merged in, so it runs the turbo LoRA at **0**,
which leaves the node out. The flow shift is the H3 model's own, **12
video / 3 audio** (ComfyUI's `supported_models`); a `MiniMaxH3SigmaShift`
node goes in after the LoRAs only when the controls ask for another, so a
graph at the defaults is the template's, node for node.

## The LoRA stack

The template puts a character LoRA in rgthree's Power Lora Loader. Here
that became a chain of core `LoraLoaderModelOnly` nodes — the same
translation the V2 tab makes of it, which is why the pack is not
installed. The chain sits exactly where the template has the loader:
**between the diffusion model and the turbo LoRA**, so the turbo LoRA,
when it is on, is last — followed only by the shift node, when there is
one.

The template also routes CLIP through its loader, but a character LoRA
carries no text-encoder weights, so a model-only chain is the same graph.

On screen the stack is **eight blank rows**, like 🎨 Krea2's — not one
row per LoRA the way the V2 tabs do it. Each row's dropdown offers the
LoRAs the catalogue lists for that tab's feature. The rows are built
off; the tabs' `Default` preset, applied on load, is what switches the
usual ones on. Slots left at `None` drop out of the chain.

The **Model** dropdown offers the H3 checkpoints the catalogue lists for
the tab's feature. Until the licence server lists any, it offers the
built-in one (`minimax-h3-int8`, the template's int8 build), so a
database without MiniMax models still runs exactly what the tabs always
did — see [catalogue.md](catalogue.md#tabs-with-built-in-models). Every H3
checkpoint shares the text encoder and the two VAEs; the diffusion model
changes, and so may its recipe.

## Model recipes

A MiniMax model record may name four optional fields, and picking the
model sets the tab's Sampling controls to them:

| Field | Control | When the record leaves it out |
|---|---|---|
| `sampler` | Sampler | euler |
| `scheduler` | Scheduler | simple |
| `shift` `{video, audio}` | Shift (video), Shift (audio) | 12 / 3, the model's own |
| `turbo_strength` | Turbo LoRA | 0.8 |

`steps` is the record's as before. The `/catalog` rows always carry all
six values, the defaults filled in, because the browser leaves a control
alone for a key a row does not send — and switching from a turbo-merged
checkpoint back to one that names nothing must turn the turbo LoRA back
on. The line under the Model dropdown says the recipe.

| Model | Recipe |
|---|---|
| `minimax-h3-int8` (built-in) | 8 steps, euler / simple, turbo LoRA 0.8 |
| `eros-max-beta5` | 6 steps, lcm / simple, turbo LoRA 0 (merged in) |

`eros-max-beta5` is TenStrip's `10Eros_Max_h3_TURBO-hybrid_beta5_int8`,
downloaded from Hugging Face (`TenStrip/10Eros-Max`, the repo root). Its
author's other recipes need `beta57`, a RES4LYF scheduler that is not
installed, so the Scheduler control offers core ComfyUI's only.

The shipped LoRA records name a Hugging Face `mirror` alongside their
CivitAI `source`, so the mirror is tried first at the pinned revision and
CivitAI is the fallback at the same revision. Most CivitAI downloads need
`CIVITAI_TOKEN`.

## Presets

Both tabs share **one preset list**, filed on the licence server under
`minimax_i2v` (`presets.TAB_MINIMAX`). The two tabs run one model over one
LoRA list, so a stack that works on one works on the other — the way
✨ Krea2 Edit reads 🎨 Krea2's presets. Unlike the Edit tabs, both are
generation tabs, so both read the list *and* can save to it (admin only).

A preset carries the model, steps, resolution, duration, sampler,
scheduler, both shifts, the turbo LoRA's strength, seed, batch count and
the LoRA stack. Presets saved before the tabs had a Model dropdown carry
no `model`, and leave the dropdown where it is.

A preset, recipe or settings token that names a model but not one of the
Sampling controls takes that model's value for it
(`TabSchema.model_follows`), rather than keeping whatever the tab held.
So a preset saved on the built-in model before the Turbo LoRA control
existed still runs that model with turbo on, even when it is loaded over
Eros Max. One that names no model leaves the Sampling controls alone too. One saved
from 🎞️ MiniMax T2V also carries its aspect ratio, which 🎥 MiniMax I2V
skips (the image sets its shape). Its Match image resolution is likewise
left alone on T2V, which does not offer it.

The `Default` preset switches on `hmnsfw-aio-v2-5`, `vgna`, `hmbrst`,
`hmpenis-v2-0` and `humanmotion-v1-0` at 0.5. See
[presets](../features/presets.md).

## What the tabs expose

Steps (default 8), Duration 5–15 s, Sampler, Scheduler, Shift (video),
Shift (audio), Turbo LoRA, Batch count, and a Resolution radio. Steps
and the Sampling controls start on the default model's recipe and follow
the Model dropdown.

- ***Standard*** (the default) is the template's 0.7 MP
  `ResolutionSelector`.
- ***Native 768p*** is the model's own canvas: a 768 short edge capped at
  768×1344 — what the node file calls `adapt_canvas`.

I2V takes the aspect from the uploaded image; T2V offers
`ResolutionSelector`'s eight aspect ratios. Standard and Native round and
clamp each side to a multiple of 32 on its own, so the canvas is usually
1–2% off the picture's shape (a panorama far more), and the node
stretches the picture to fit.

I2V also offers an opt-in third rule, ***Match image***: the upload's own
size in 32s, chosen to keep its shape, scaled down only when it is bigger
than 768×1344's area — never up, and the rounding can land a few percent
over, about 1.1 MP at most. The upload is centre-cropped to that exact
shape first, typically by under 1%, so nothing is stretched. 1080×1920
renders at 768×1376, and 720×1280 at 736×1312.

Duration snaps to the model's **17k+5** frame grid at 24 fps: 5 s is 124
frames and 15 s is 362, which is the trained range.

Clips are saved as MP4 under `output/minimax/` and appear in the Gallery
like Wan's.

## Reference to video

🖼️ MiniMax R2V (`minimax_r2v`, on no plan yet) takes **1 to 9 reference
pictures** and a prompt that names them `<Picture 1>`, `<Picture 2>`… in
the order the form numbers them, and makes a new shot: the person from
one picture, wearing the outfit from another, in the place from a third.
No picture is a frame of the clip — that is the difference from I2V, where
the upload *is* frame 0. The camera, pose and composition come from the
prompt; what each picture contributes comes from the prompt too, so say
what to keep from each.

**The graph** is I2V's with `MiniMaxH3ReferenceToVideo` in place of
`MiniMaxH3ImageToVideo`: one `LoadImage` per picture, wired to the node's
`ref_images.ref_image_0` … `ref_image_8` (an Autogrow input; those are its
API names), and the audio VAE wired to the node as well. The node encodes
each picture at its own aspect and packs it in as a reference block the
model reads at every step and never denoises. Everything after it — the
guider, sampler, decode, `CreateVideo` — is the same graph. The node is
core ComfyUI and shipped with the others in v0.34.0.

**The checkpoint has to be a ref2va one.** H3 ships reference-to-video as
a second model (`ref2va`) beside the image one (`fl2va`); fl2va would run
the graph but was not trained on references. The tab offers the
catalogue's `minimax_r2v` models, which in the database is
**`eros-max-beta5`** — the same file the I2V tab offers, so it costs no
download. TenStrip's "TURBO-hybrid" beta5 is ref2va underneath: compared
on Hugging Face, its norm weights are byte-identical to Comfy-Org's
ref2va int8 and its adaLN tables sit next to ref2va's, while the large
attention and MLP matrices are a blend of the two plus the merged NSFW
and turbo deltas. The seed also lists
the standard `minimax-h3-ref2va-int8` second (20 steps, no turbo), so a pod with
the tab downloads its ~21 GB too. With the database listing nothing, the tab falls back to
the built-in `minimax-h3-ref2va-int8` (Comfy-Org's ref2va int8, ~21 GB,
20 steps, euler / simple, no turbo LoRA — the template's RefMod recipe).

**No Turbo LoRA control.** The only turbo LoRA the app downloads is
lightx2v's fl2v one; the template's R2V graph uses a separate ref2v build
instead. Eros Max has turbo merged in, so the tab leaves the LoRA out
altogether. A graph never has a `turbo` node here.

**Reference size** is the node's `ref_image_size`. *Match the clip* (the
default, the node's own) scales each picture down to the clip's pixel
area; *Full detail* uses a 2048 short edge, which the template picks and
which holds a face better, but every reference token rides through every
sampling step, so it is several times slower and heavier with several
pictures. Pictures are turned upright, put on white where transparent,
and cut to a 2048 short edge before upload — never enlarged, never
cropped.

The clip's shape is the **Aspect ratio**'s, at Standard or Native, as on
T2V. Duration, steps, sampler, scheduler and both shifts are the other
tabs' controls, and follow the Model dropdown the same way. The LoRA stack
is eight blank rows over `minimax_r2v`'s list, which is I2V's.

**Presets** are a list of its own, `minimax_r2v` — not the shared MiniMax
one, since the checkpoints and controls differ. A preset carries the
model, steps, aspect, Reference size, resolution, duration, sampler,
scheduler, both shifts, seed, batch count and the LoRA stack, and never
the pictures.

**No Auto prompt.** Its system prompt writes the I2V/T2V shape, not one
that says what to keep from each `<Picture n>`. The template's R2V
workflow writes that shape with an LLM in its Reference Pack node:
`subject_definitions`, a summary, `retention_analysis` per subject, then
the shots and sound.

**Reference video.** One optional video beside the pictures, `<Video 1>` in
the prompt: say what to take from it, such as the walk or the camera move. At
least one picture is still needed. With **Use the video's sound** on (it starts
off), its sound goes in too, as `<Audio 1>`; a video with no sound says so in
the status line and runs without.

[`ember/generation/ref_video.py`](../../ember/generation/ref_video.py)
converts it on the worker before the upload to ComfyUI, with `ffmpeg`: 24 fps,
which the node assumes; picture and sound cut to the clip's length, since the
node trims only the picture; and scaled down, never up, to the clip's pixel
area, because Reference size does not reach videos and every reference frame
rides through every step. The graph gains `LoadVideo` and `GetVideoComponents`
on `ref_videos.ref_video_0` and `ref_video_audios.ref_video_audio_0`. With no
video it gains nothing and is the graph it always was.

Uploads stop at 64 MB, and MP4, MOV, WebM, MKV and AVI are read. The video is
never kept: no preset, recipe or settings token carries it. Without `ffmpeg`
and `ffprobe` on `PATH`, only a run with a video is refused.

Not yet offered: the node's second and third videos, a video with no picture,
and standalone reference audio (three). Not yet checked: a
GPU render. Both picture-only golden graphs pass the pinned ComfyUI's prompt validator
with zero-byte weights.

## Auto prompt

Both tabs carry an **Auto prompt** panel above the Prompt group: tick it,
type a short idea, press **Write prompt**, and an LLM on OpenRouter writes
the full prompt into the Prompt box — numbered shots with timestamps,
camera and lens, expressions, the soundscape and the music. It only
writes; the clip is still made by the tab's own button, after the prompt
has been read and edited. Tick **Generate when ready** and the prompt is
queued the moment it arrives instead.

**Copy LLM prompt** puts the exact text Write prompt would send — the
system prompt, then the size block and the idea — on the clipboard
without calling anything, for somebody who would rather ask their own
chat LLM and paste the answer back. On I2V they attach the start image
themselves; the text cannot carry it.

It is the template's "Auto Prompt" workflows, taken out of ComfyUI. The
template runs an OpenRouter node in a subgraph ahead of the text encoder;
here the app makes the same call itself, in
[`ember/pipelines/minimax/autoprompt.py`](../../ember/pipelines/minimax/autoprompt.py),
so the graph is still the "Custom Prompt" one and nothing about a render
changes. The request is the node's: its system prompt word for word,
`Duration / Width / Height` then the idea, the start image on I2V,
temperature 1, 4096 tokens. Width and height are the canvas the clip will
really render at, from the same `resolve_size`/`aspect_size` the handler
calls.

Two models, chosen per tab:

| Model | | |
| --- | --- | --- |
| Qwen 3.8 27B (`qwen/qwen3.8-27b:free`) | **free**, the default | Shared by every free user on OpenRouter, so it refuses as busy (HTTP 429) for a while before it answers. |
| Gemini 3 Flash (`google/gemini-3-flash-preview`) | paid, about $0.002 a prompt | The template's model. Answers in seconds. |

Both need an OpenRouter key; a free model just does not charge it. The
key box arrives filled in with `OPENROUTER_API_KEY` when the pod has it
set (see [configuration](../configuration.md)), and a pasted key wins
over it for as long as the page is open. Nothing is kept in the browser.

**Why it is a background task.** In testing, every free call was refused
two to eight times, a minute apart, before one got through, and the call
itself then took 40 seconds to 5 minutes. A request held open that long
does not survive a Cloudflare tunnel, so `POST
/api/v1/tabs/<tab>/autoprompt` answers at once with a task id, a thread
does the calling and retrying — up to 10 calls, 60 s apart, 360 s each —
and the page polls `GET …/autoprompt/<id>` once a second. The panel shows
the countdown to the next try. The polling lives in a store outside the
panel (`webui/src/store/autoprompt.ts`), so looking at another tab while
it waits loses nothing: the prompt still lands in the right tab, and
Generate when ready still queues it.

The routes are mounted from `routes/tabs.py`'s per-tab loop, behind the
same gate as the tab's others, so a licence without the tab gets a 403.

## The ComfyUI version it needs

The MiniMax nodes ship in ComfyUI **v0.34.0**, so the ComfyUI pin in
`scripts/PINS.json` has to be that release or a later one. It is at
v0.46.2 (`10cdd126`); the pin itself is described in
[the mirror and the pins](../releasing/mirror-and-pins.md#the-comfyui-pin).
Two things follow:

- `ember.comfy.setup.install_comfyui()` moves an *existing* checkout to
  the pin when its HEAD differs (`repin_checkout`), so a pod volume or a
  Windows install that already holds ComfyUI picks the new revision up on
  its next start instead of keeping an old one for ever. It fetches
  exactly the pinned commit and never fails startup: if the fetch cannot
  happen the app runs on what it has, and
  `ember.comfy.server.verify_core_node` logs which tab that costs.
  `MINIMAX_COMFYUI_MIN` is the version it reports against.
- Both MiniMax golden workflows pass the pinned ComfyUI's prompt
  validator. What has not been checked is a MiniMax GPU render: no
  machine here holds these models.

## Why they never ride the parallel instance

Both tabs run on the **main** ComfyUI instance whatever
`EMBER_WAN_PARALLEL` says. The int8 model plus the 32B text encoder is
about 48 GB of weights, which does not fit beside a second instance
holding VRAM back for Wan on a 48 GB card.

The template runs ComfyUI with `--disable-dynamic-vram`. This app does
not change its ComfyUI arguments for one tab, so if a MiniMax render
fails to allocate on a card that runs the template fine, that flag is the
first thing to try.

## Related

- [catalogue.md](catalogue.md) — the model and LoRA records, and the
  built-in model.
- [wan.md](wan.md) — the other video pipeline.
