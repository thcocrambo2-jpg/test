"""Ember — ComfyUI + a React web app. Entry point: python app.py

Startup flow:
  1. Read configuration (settings.py), set up logging and make the
     output tree.
  2. Take a license seat, or stop; resolve which tabs the key grants
     (features.py) from the entitlements it returned; load the model and
     LoRA catalogue (catalog.py) — what each Krea tab offers — from the
     licence server. On a pod, start the pod check (podcheck.py): the
     internet probe here, host and GPU in the background until step 6.
  3. Clone ComfyUI if it is missing.
  4. Install Python requirements (ComfyUI's + this app's, one resolver pass).
  5. Download the Hugging Face and CivitAI models the enabled features
     need, including every model and LoRA in their catalogue lists — a
     feature that is off costs no disk and no download time.
  6. Start the ComfyUI server and wait until its API answers.
  7. Serve the React UI over uvicorn, open a Cloudflare tunnel for the
     public URL, and keep running until interrupted.

Modules that need third-party packages (huggingface_hub, fastapi,
uvicorn, websocket-client, ...) are imported only after step 3 has
installed them, so the app can bootstrap itself on a bare pod.
"""

import shutil
import sys
import threading

from ember.comfy import setup as bootstrap
from ember.licensing import catalog
from ember import features, podcheck
from ember.licensing import seat as licensing
from ember import logs, settings
from ember.logs import log
from ember.settings import (
    COMFY_DIR,
    DOWNLOAD_WORKERS,
    KREA_RESERVE_VRAM_GB,
    MODELS_DIR,
    TEMP_DIR,
    WAN_COMFY_LOG,
    WAN_COMFY_PORT,
    WAN_PARALLEL,
    WAN_RESERVE_VRAM_GB,
)
from ember.pipelines.krea2_v2.constants import V2_NODE_REPOS
from ember.pipelines.minimax.constants import (
    MINIMAX_COMFYUI_MIN,
    MINIMAX_NODE,
    MINIMAX_R2V_NODE,
)
from ember.pipelines.moss.constants import MOSS_COMFYUI_MIN, MOSS_MARKER_NODE
from ember.pipelines.qwen21.constants import (
    QWEN21_COMFYUI_MIN,
    QWEN21_ENCODE_NODE,
)
from ember.pipelines.qwen_edit.constants import (
    QWEN_EDIT_COMFYUI_MIN,
    QWEN_EDIT_ENCODE_NODE,
)
from ember.pipelines.wan.constants import WAN_RIFE_NODES
from ember.pipelines.zimage.constants import ZIMAGE_UPSCALE_NODES


def _run_downloads() -> None:
    from ember.weights import downloads

    with podcheck.rx_meter():
        downloads.download_everything()


class _Downloads(threading.Thread):
    """`_run_downloads` in the background, keeping what it raised for
    `main` to raise on the main thread once it joins."""

    def __init__(self) -> None:
        # A daemon, so a failed install that ends the app is not kept
        # alive by forty gigabytes still coming down.
        super().__init__(name="downloads", daemon=True)
        self.error: BaseException | None = None

    def run(self) -> None:
        try:
            _run_downloads()
        except BaseException as exc:             # noqa: BLE001
            self.error = exc


def _start_downloads() -> "_Downloads":
    # Imported here, on the main thread, before any pip pass runs: an import
    # that races a pip install of the same package can see half of it.
    from ember.weights import downloads  # noqa: F401
    thread = _Downloads()
    thread.start()
    return thread


def main() -> None:
    # 1 · Configuration. Nothing in ember/settings.py runs when it is
    # imported, so the logger, the output tree and the lines that say what
    # was read and where it lands are this function's first statements —
    # before anything else can log or write.
    logs.setup()
    # Both spellings of the fifteen customer variables work (settings.
    # _env), so a pod configured before the rename boots untouched. This is
    # the only place an operator learns there is anything to change, so it
    # names every legacy variable the run is reading through, once, and
    # says nothing when there is none.
    #
    # Here rather than in log_startup(): the scripts in scripts/ call that
    # too, and each of them sets its own base directory and catalogue file,
    # so there the line would report the script's own choices as if they
    # were the customer's.
    legacy = settings.legacy_names()
    if legacy:
        log.warning("Using legacy KREA2_* names: %s; rename them to EMBER_*",
                    ", ".join(legacy))
    settings.ensure_dirs()
    settings.log_startup()

    # 2 · License seat. First, before anything expensive: a customer who
    # cannot take a seat finds out in seconds rather than after ~90 GB of
    # downloads. licensing uses only the stdlib, so it runs fine here —
    # ahead of the pip install that the modules below wait for.
    licensing.acquire_or_exit()

    # Which tabs this customer gets comes from the license and nothing
    # else, so it cannot be known any earlier than this line. Everything
    # below asks features.enabled() at call time rather than holding a
    # constant from import, which is what lets an answer that only exists
    # now reach modules that were imported before it.
    features.resolve(licensing.entitlements(), licensing.feature_labels())
    log.info("Features — %s", features.summary())

    # The catalogue: which models and LoRAs each Krea tab offers. It is the
    # download list as much as the dropdown list, so it has to be known
    # before step 5 — and it is frozen from here on, so the files fetched,
    # the choices offered and the V2 slot count can never disagree. Like
    # licensing it is stdlib-only, so it runs ahead of the pip install. A
    # server that does not answer degrades to the last saved copy, then to
    # an empty catalogue that only the Krea tabs notice.
    catalog.load(licensing.instance_id())

    # Where weights will come from. Worth saying out loud: when the mirror
    # cannot be reached every download quietly falls through to upstream,
    # so the app keeps working and nothing looks wrong until the day an
    # upstream file has actually vanished.
    from ember.weights import mirror
    from ember.settings import HF_TOKEN
    log.info("Assets — %s", mirror.describe())
    if mirror.MIRROR_ENABLED and not mirror.MIRROR_PUBLIC and not HF_TOKEN:
        log.warning(
            "HF_TOKEN is not set and the mirror repos are private, so every "
            "download will fall back to its original upstream source — the "
            "un-mirrored behaviour. Set HF_TOKEN to a token with read "
            "access to %s.", mirror.MIRROR_USER,
        )

    # The pod check (podcheck.py): is this machine any good? The net probe
    # runs here, before the downloads it is meant to predict and with the
    # link to itself (≤ 8 s); host and GPU run in the background meanwhile
    # and are joined before ComfyUI takes the card. Each result is one
    # EMBER_PODCHECK log line, for the Runpod sniper. Off a pod it is off.
    check = podcheck.start()

    # 5 (early) · Model + LoRA downloads, alongside the installs below.
    #
    # Nothing in steps 3-4 is needed to fetch weights: they go straight
    # into MODELS_DIR (link_model_dirs only points ComfyUI's folders at
    # it), and requests / huggingface_hub / hf_xet are part of this app,
    # not of what pip installs. So the network spends the pip passes and
    # the node-pack clones pulling weights instead of idling, and the boot
    # costs the longer of the two rather than both. The net probe above
    # has already run, so it still measured a quiet link.
    #
    # EMBER_DOWNLOAD_WORKERS=1 keeps the old order: installs, then
    # downloads, one file at a time.
    downloads = _start_downloads() if DOWNLOAD_WORKERS > 1 else None

    # 3-4 · Clone ComfyUI (idempotent) and install all requirements.
    # PyTorch first, and before install_comfyui specifically: ComfyUI's own
    # requirements.txt lists `torch` unpinned, so on a machine without one
    # that pip pass would pull whatever PyPI defaults to — which on a
    # Blackwell card is a torch with no kernels for it. On a pod this is a
    # no-op; the base image already satisfies it.
    bootstrap.ensure_torch()
    bootstrap.install_comfyui()
    bootstrap.install_custom_nodes()
    bootstrap.install_v2_nodes()
    bootstrap.install_zimage_nodes()
    bootstrap.install_wan_nodes()
    # Last of the installs, so nothing after it can move torch under the
    # build it picked for that torch, and before ComfyUI starts, which reads
    # the verdict through comfy.start_comfyui -> bootstrap.attention_args.
    bootstrap.install_sageattention()
    bootstrap.link_model_dirs()
    log.info("Environment ready (Python %s)", sys.version.split()[0])

    # 5 · Model + LoRA downloads (idempotent — only fetches what is missing).
    if downloads is None:
        _run_downloads()
    else:
        log.info("Environment ready — waiting for the model downloads")
        downloads.join()
        if downloads.error is not None:
            raise downloads.error
    log.info(
        "Downloads complete — %.1f GB free on %s",
        shutil.disk_usage(TEMP_DIR).free / 1e9, TEMP_DIR,
    )
    podcheck.emit_download_summary()
    check.join(timeout=30)

    # 6 · GPU detection runs when comfy is imported; then start the server.
    # With EMBER_WAN_PARALLEL=1 a second ComfyUI instance serves video jobs
    # on its own port; each instance reserves VRAM for the other so they can
    # coexist on one GPU (defaults tuned for a 48 GB A40).
    from ember.comfy import server as comfy

    # A second instance is only worth its VRAM reservation when there is a
    # Video tab to serve — EMBER_WAN_PARALLEL on its own no longer buys one.
    wan_parallel = WAN_PARALLEL and features.enabled(features.Key.WAN_I2V)
    main_args = (
        ("--reserve-vram", str(KREA_RESERVE_VRAM_GB)) if wan_parallel else ()
    )
    comfy_process = comfy.start_comfyui(extra_args=main_args)
    comfy.wait_for_comfyui(comfy_process)
    if wan_parallel:
        wan_process = comfy.start_comfyui(
            port=WAN_COMFY_PORT, log_path=WAN_COMFY_LOG,
            extra_args=("--reserve-vram", str(WAN_RESERVE_VRAM_GB)),
        )
        comfy.wait_for_comfyui(wan_process, port=WAN_COMFY_PORT,
                               log_path=WAN_COMFY_LOG)

    # Custom nodes register at ComfyUI startup, and a failed import is only
    # reported in comfyui.log — surface it here instead of letting the first
    # generation fail with a bare "node not found".
    if (features.enabled(features.Key.KREA_V2_T2I)
            or features.enabled(features.Key.KREA_V2_EDIT)
            or features.enabled(features.Key.KREA_EDIT_V2)):
        # Two of the Krea 2 V2 packs' nodes have no core equivalent, so a
        # silent import failure would only show up as "node not found" on
        # the first generation. Both V2 edit tabs run the same sampler and
        # variance nodes, so any of the three is reason enough to check.
        for dirname, _repo, class_type in V2_NODE_REPOS:
            comfy.verify_custom_node(
                class_type, dirname, COMFY_DIR / "custom_nodes" / dirname,
            )
    if (features.enabled(features.Key.MINIMAX_I2V)
            or features.enabled(features.Key.MINIMAX_T2V)):
        # The MiniMax nodes are core ComfyUI rather than a pack, so the
        # failure to catch is a checkout older than the release that
        # carries them — which is what an existing volume has until
        # bootstrap.repin_checkout has moved it to the pin.
        comfy.verify_core_node(MINIMAX_NODE, MINIMAX_COMFYUI_MIN)
    if features.enabled(features.Key.MINIMAX_R2V):
        # The reference node shipped with the other MiniMax ones.
        comfy.verify_core_node(MINIMAX_R2V_NODE, MINIMAX_COMFYUI_MIN)
    if (features.enabled(features.Key.QWEN21_EDIT)
            or features.enabled(features.Key.QWEN21_T2I)):
        # Core ComfyUI too, and newer still: a checkout the repin could not
        # move is older than the release these nodes ship in. The text-to-
        # image graph does not use the node, but the model it loads arrived
        # in the same release, so the node stands for that too.
        comfy.verify_core_node(QWEN21_ENCODE_NODE, QWEN21_COMFYUI_MIN)
    if features.enabled(features.Key.QWEN_EDIT_2511):
        # Core as well. The encoder is older than the pin floor; it is
        # checked for the same reason, and the release named is the one
        # whose reference method the 2511 graph needs.
        comfy.verify_core_node(QWEN_EDIT_ENCODE_NODE, QWEN_EDIT_COMFYUI_MIN)
    if features.enabled(features.Key.MOSS_T2I):
        # Core ComfyUI, newest of all: the model, its CLIPLoader type and
        # this node all arrived in the release named, so a checkout the
        # repin could not move has no MOSS at all.
        comfy.verify_core_node(MOSS_MARKER_NODE, MOSS_COMFYUI_MIN)
    if (features.enabled(features.Key.KREA_EDIT)
            or features.enabled(features.Key.KREA_V2_EDIT)
            or features.enabled(features.Key.KREA_EDIT_V2)):
        # Krea2Edit is cloned rather than vendored, so it fails the same
        # way and deserves the same check. One class proves the pack
        # loaded; the other lives in the same module.
        loaded = comfy.verify_custom_node(
            "Krea2EditModelPatch", "comfyui-krea2edit",
            COMFY_DIR / "custom_nodes" / "comfyui-krea2edit",
        )
        # Edit V2's placement dropdown is an input 2.0.0 added. On an older
        # checkout ComfyUI drops it without a word and every person stays
        # pinned to the photo's layout, so say so here instead.
        if (loaded and features.enabled(features.Key.KREA_EDIT_V2)
                and not comfy.node_has_input("Krea2EditModelPatch",
                                             "ref_position")):
            log.error("comfyui-krea2edit at %s predates 2.0.0 — the Edit V2 "
                      "tab's placement setting will be ignored until it is "
                      "moved to the revision scripts/PINS.json records.",
                      COMFY_DIR / "custom_nodes" / "comfyui-krea2edit")
    if features.enabled(features.Key.ZIMAGE_T2I):
        # Only the Upscale tick needs this pack, so a failed import costs
        # that tick alone — the tab says so itself when it is used, and
        # this is where the reason is logged.
        dirname, _repo, class_type = ZIMAGE_UPSCALE_NODES
        comfy.verify_custom_node(
            class_type, dirname, COMFY_DIR / "custom_nodes" / dirname,
        )
    if features.enabled(features.Key.WAN_I2V):
        # Smooth motion's pack, the same posture: a failed import costs
        # that tick alone, and the Video tab says so when it skips it.
        dirname, _repo, class_type = WAN_RIFE_NODES
        comfy.verify_custom_node(
            class_type, dirname, COMFY_DIR / "custom_nodes" / dirname,
        )

    # 7 · The web app: uvicorn, the React bundle, and the tunnel that gives
    # it a public URL.
    #
    # Where this import sits does not gate anything. The React client is
    # one bundle for every licence and learns what it may show from
    # /api/v1/session, over the wire, so import order cannot hide a tab.
    #
    # The gate is `ember.web.routes.tabs._mount_tabs()`, which hangs a
    # `require_feature(key)` dependency on every per-tab route, and
    # `scripts/check_routes.py`, which fails the build if any of them
    # would answer a licence that grants nothing. See
    # docs/architecture/licensing-and-features.md, "The licence gate on
    # the API".
    from ember.web import serve

    # Counted from the catalogue rather than the loras/ folder: a file the
    # catalogue does not list is never offered, so the folder would count
    # things no tab can use. Each file once, however many tabs list it.
    lora_files = {
        lora.file
        for key in features.enabled_needing("catalog")
        for lora in catalog.feature_loras(key)
    }
    log.info(
        "Workflow builder ready — %d of %d catalogue LoRA file(s) on disk",
        sum((MODELS_DIR / "loras" / name).exists() for name in lora_files),
        len(lora_files),
    )
    if not settings.SKIP_LAUNCH:
        serve.serve()


if __name__ == "__main__":
    main()
