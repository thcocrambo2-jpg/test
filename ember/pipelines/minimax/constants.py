"""MiniMax H3 — video with sound (image-to-video and text-to-video).

Facts about the model and the one graph both tabs build, and nothing read
from the environment (that is ember/settings.py).

A data module on purpose: nothing is imported, so the Docker bake stage
and weights/downloads.py can read it without a GPU or a licence.
"""

# ── The pipeline ──────────────────────────────────────────────────────────────
# MiniMax H3 is a packed audio+video DiT: one sampler pass produces the
# frames and the soundtrack together, so every clip comes back with audio,
# which Wan never did. Two tabs share one graph — the core
# MiniMaxH3ImageToVideo node takes an *optional* first frame, so text-to-
# video is the same workflow with LoadImage left out. Two feature keys
# ("minimax_i2v", "minimax_t2v"), one asset group ("minimax") between them.
# A third tab, reference to video ("minimax_r2v"), swaps that node for
# MiniMaxH3ReferenceToVideo on a ref2va checkpoint — see further down.
#
# Transcribed from the two Custom Prompt workflows in
# hearmeman/comfyui-minimax-template:v8 (kept under tmp/minimax-reference/,
# not shipped). Everything that graph does is core ComfyUI — the rgthree
# Power Lora Loader it carried was empty, its KJNodes preview override is
# cosmetic, and CreateVideo + SaveVideo already write Wan's MP4s — so no
# node pack is installed for this. What it does need is **ComfyUI v0.34.0
# or later**, where these nodes first ship: scripts/PINS.json moved from
# v0.29.0 to v0.34.0 for exactly this reason, bootstrap.repin_checkout moves
# an existing checkout there, and comfy.verify_core_node says so at startup
# when one still predates it.
#
# The quant is the template's default: the int8 "convrot" diffusion model
# and text encoder. It is the largest download in the app (~56 GB), and 27
# GB of that is the 32B Qwen3-VL text encoder. The fp8 and bf16 builds in
# the same repo are the same graph under another filename and are not
# offered — each would be another 21-66 GB on the volume.
MINIMAX_HF_REPO = "Comfy-Org/MiniMax-H3"
MINIMAX_UNET = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"        # ~21.0 GB
MINIMAX_TEXT_ENCODER = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"  # ~27.1 GB
MINIMAX_VIDEO_VAE = "minimax_h3_video_vae_fp16.safetensors"               # ~5.2 GB
MINIMAX_AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"               # ~0.6 GB
# The repo's layout is ComfyUI's, so these download straight into place.
# The built-in setup's files in that repo. The diffusion model among them is
# a catalogue model now (MINIMAX_BUILTIN_MODEL below, or the licence
# server's records), fetched by the "catalog" download group, so the
# "minimax" group fetches only what every H3 checkpoint shares.
MINIMAX_HF_FILES = [
    f"diffusion_models/{MINIMAX_UNET}",
    f"text_encoders/{MINIMAX_TEXT_ENCODER}",
    f"vae/{MINIMAX_VIDEO_VAE}",
    f"vae/{MINIMAX_AUDIO_VAE}",
]
# The 8-step turbo LoRA, always on — the template titles it "Always On,
# Don't Touch" and the sampler settings below are its recipe. It lives in
# lightx2v's repo rather than Comfy-Org's: the 768p 8-step build is only
# published there.
MINIMAX_TURBO_LORA_REPO = "lightx2v/Minimax-h3-Turbo"
MINIMAX_TURBO_LORA = "minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors"  # ~2.0 GB
MINIMAX_TURBO_LORA_STRENGTH = 0.8

# The sampler block, verbatim from the template: BasicScheduler "simple" at
# 8 steps, euler, no CFG — a BasicGuider, because like Flux the model is
# guidance-distilled and has no negative prompt. The template also carries
# an ExtendIntermediateSigmas node, but bypassed (mode 4): it was the recipe
# for the old 4-step v0.1 turbo LoRA, and the template switched it off in
# the same commit that moved to this 8-step v1.0 LoRA. So the sigmas go to
# the sampler as the scheduler makes them.
#
# These are the tabs' defaults and the built-in model's recipe. Another
# checkpoint's record may name its own (catalog.Model: sampler, scheduler,
# shift, turbo_strength), and picking it switches the controls to those —
# Eros Max's turbo-hybrid has turbo merged in, so its record turns the LoRA
# off. The shift is the H3 model's own (ComfyUI's supported_models: 12
# video, 3 audio); the graph only adds a MiniMaxH3SigmaShift node when the
# controls ask for something else, so the default graph is the template's.
MINIMAX_DEFAULTS = {"steps": 8, "sampler": "euler", "scheduler": "simple"}
# The whole Sampling group the tabs show, the three above plus the shift
# and the turbo LoRA's strength.
MINIMAX_SAMPLING_DEFAULTS = {**MINIMAX_DEFAULTS,
                             "shift_video": 12.0, "shift_audio": 3.0,
                             "turbo_strength": MINIMAX_TURBO_LORA_STRENGTH}
# Core ComfyUI schedulers only: beta57, which some H3 checkpoints suggest,
# is RES4LYF's, and that pack is not installed for these tabs.
MINIMAX_SCHEDULERS = ["simple", "beta", "normal", "sgm_uniform", "karras",
                      "exponential", "ddim_uniform", "linear_quadratic",
                      "kl_optimal"]

# The checkpoint both tabs ran before the model became a catalogue entry,
# as a catalogue record. Used whenever the licence server lists no model
# for a MiniMax feature — an older server, or a database not yet given
# one — so the tabs keep running exactly what they always did. The id is
# the one the database record uses, so a preset or recipe that names it
# means the same model either way. Another H3 checkpoint is a database
# record of this shape (ember/licensing/catalog.py), and appears in the
# tabs' Model dropdown on the next start.
MINIMAX_BUILTIN_MODEL = {
    "id": "minimax-h3-int8",
    "name": "MiniMax H3 int8 (template default)",
    "file": MINIMAX_UNET,
    "source": {"kind": "hf", "repo": MINIMAX_HF_REPO,
               "path": f"diffusion_models/{MINIMAX_UNET}"},
    "variant": "turbo",
    "steps": MINIMAX_DEFAULTS["steps"],
    "cfg": 1.0,
}

# ── Reference to video ────────────────────────────────────────────────────────
# The third tab, 🖼️ MiniMax R2V ("minimax_r2v"), builds the clip from up to
# nine reference pictures instead of a first frame: the core
# MiniMaxH3ReferenceToVideo node packs each one in as a reference block the
# model reads at every step and never denoises, and the prompt names them
# <Picture 1>, <Picture 2>... It needs a checkpoint trained on that, which
# fl2va (MINIMAX_UNET) is not — H3 ships the task as a second model, ref2va.
#
# The built-in one is Comfy-Org's ref2va int8, run the way the template's
# RefMod graph runs it: 20 steps, euler / simple, no turbo LoRA. The
# template's R2V graph adds lightx2v's ref2v turbo LoRA instead, but the
# tab is meant for catalogue checkpoints with turbo merged in — Eros Max's
# turbo-hybrid beta5 is ref2va underneath (its norms and adaLN tables are
# ref2va's, byte for byte) — so it offers no Turbo LoRA control, and the
# only turbo LoRA the app downloads (fl2v's) is never put on a ref2va model.
# Like MINIMAX_BUILTIN_MODEL, this record is only used when the licence
# server lists no model for the feature, and only then downloaded.
MINIMAX_R2V_UNET = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"   # ~21.0 GB
MINIMAX_R2V_BUILTIN_MODEL = {
    "id": "minimax-h3-ref2va-int8",
    "name": "MiniMax H3 ref2va int8 (template default)",
    "file": MINIMAX_R2V_UNET,
    "source": {"kind": "hf", "repo": MINIMAX_HF_REPO,
               "path": f"diffusion_models/{MINIMAX_R2V_UNET}"},
    "variant": "base",
    "steps": 20,
    "cfg": 1.0,
    "turbo_strength": 0,
}
# The node's limit: ref_images is an Autogrow of ref_image_0..ref_image_8.
# It also takes three videos and three audio clips. The tab offers one
# video, with its sound or without; standalone audio is not offered yet.
MINIMAX_R2V_MAX_REFERENCES = 9
# The fewest frames the node accepts from a reference video.
MINIMAX_R2V_MIN_VIDEO_FRAMES = 5
MINIMAX_R2V_NODE = "MiniMaxH3ReferenceToVideo"
# The node's ref_image_size. "match" scales each reference (down only) to
# the clip's pixel area, "max" to a 2048 short edge — the reference
# pipeline's own size and the template's choice, best for likeness, but the
# reference tokens ride through every step, so it is several times slower
# and much heavier with several pictures. The tab defaults to match.
MINIMAX_R2V_REF_SIZES = {
    "Match the clip (faster)": "match",
    "Full detail (2048 short edge, slower)": "max",
}
MINIMAX_R2V_DEFAULT_REF_SIZE = "Match the clip (faster)"
# The node never enlarges a reference and shrinks past this short edge
# itself, so anything bigger is cut down to it before the upload.
MINIMAX_R2V_REF_SHORT_EDGE = 2048

# Geometry. 24 fps, and the frame count has to sit on the model's "17k + 5"
# grid: 124 frames is 5 s and the node's default, 362 is 15 s and the top
# of the trained range. Sides are multiples of 32.
MINIMAX_FPS = 24
MINIMAX_FRAME_STEP = 17
MINIMAX_FRAME_OFFSET = 5
MINIMAX_MIN_SECONDS = 5.0
MINIMAX_MAX_SECONDS = 15.0
MINIMAX_DEFAULT_SECONDS = 5.0
MINIMAX_CANVAS_MULTIPLE = 32
MINIMAX_MIN_SIDE = 256
MINIMAX_MAX_SIDE = 1536
# Three canvas rules, chosen per job with the Resolution radio — see
# the minimax pipeline's resolve_size. "Standard" is the template's
# ResolutionSelector at 0.7 MP, and the default. "Native" is the model's
# own canvas, which the node file calls adapt_canvas: a 768 short edge with
# the area capped at 768 × 1344 — 40-50% more pixels, slower, and what the
# 768p turbo LoRA was trained against. Both take the source (or chosen)
# aspect, but round and clamp each side on its own, which bends it
# slightly (a panorama badly), and the node stretches the picture to
# match. "Match image" is opt-in and image-only: the upload's own size in
# 32s that keep its shape, scaled down only past native's area cap, with
# the upload centre-cropped to that shape so nothing is stretched. The
# text tab has no picture, so it offers the first two only.
MINIMAX_STANDARD_MEGAPIXELS = 0.7
MINIMAX_NATIVE_SHORT_EDGE = 768
MINIMAX_NATIVE_MAX_PIXELS = 768 * 1344
MINIMAX_MATCH_IMAGE = "Match image (its own size, capped near 1 MP)"
MINIMAX_RESOLUTIONS = {
    "Standard (0.7 MP — the template default)": "standard",
    "Native 768p (short edge 768, slower)": "native",
    MINIMAX_MATCH_IMAGE: "source",
}
MINIMAX_T2V_RESOLUTIONS = [label for label, rule in MINIMAX_RESOLUTIONS.items()
                           if rule != "source"]
MINIMAX_DEFAULT_RESOLUTION = "Standard (0.7 MP — the template default)"
# The text-to-video tab has no picture to take an aspect from, so it
# offers ResolutionSelector's own list, labels verbatim. The template
# shipped with 9:16 selected.
MINIMAX_ASPECT_RATIOS = {
    "1:1 (Square)": (1, 1),
    "2:3 (Portrait Photo)": (2, 3),
    "3:2 (Photo)": (3, 2),
    "3:4 (Portrait Standard)": (3, 4),
    "4:3 (Standard)": (4, 3),
    "9:16 (Portrait Widescreen)": (9, 16),
    "16:9 (Widescreen)": (16, 9),
    "21:9 (Ultrawide)": (21, 9),
}
MINIMAX_DEFAULT_ASPECT = "9:16 (Portrait Widescreen)"
# The core node both tabs are built on, and the ComfyUI release it arrived
# in. app.py asks the running server for it whenever either tab is granted.
MINIMAX_NODE = "MiniMaxH3ImageToVideo"
MINIMAX_COMFYUI_MIN = "v0.34.0"

