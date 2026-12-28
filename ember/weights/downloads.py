"""Model + LoRA downloads.

Base models come from Hugging Face via huggingface_hub (which resumes
partial downloads automatically); LoRAs come from CivitAI with manual
resume (HTTP Range), retries and useful error messages. Everything is
idempotent — re-running only downloads what is missing.

Two kinds of weights, two sources of truth. The pipeline pieces every
build needs — VAEs, text encoders, the Identity Edit LoRA, the Wan and
MiniMax weights, Z-Image's encoder and upscale model, Qwen 2.1's encoder
and VAE, Anima's encoder, MOSS's encoder, VAE and 8-step LoRA — are named
in each pipeline's constants.py and fetched by their own groups. The
Krea, Z-Image, Qwen 2.1, Anima and MOSS models and the LoRAs a customer picks from are named by the
catalogue (ember.licensing.catalog, from the licence server) and fetched
by the "catalog" group, which asks nothing of the pipeline constants at
all.
"""

import shutil
import time
import urllib.request
from pathlib import Path

import requests
from huggingface_hub import hf_hub_download, snapshot_download

from ember.licensing import catalog
from ember import features, podcheck
from ember.weights import mirror, pool
from ember.logs import log
from ember.settings import CIVITAI_TOKEN, DOWNLOAD_WORKERS, HF_TOKEN, MODELS_DIR
from ember.pipelines.anima.constants import ANIMA_HF_FILES, ANIMA_HF_REPO
from ember.pipelines.krea2.constants import (
    ABLITERATED_ENCODER_FILE,
    ABLITERATED_ENCODER_REPO,
    EDIT_LORA_FILE,
    EDIT_LORA_REPO,
    HF_MODEL_FILES,
    HF_MODEL_REPO,
    TEXT_ENCODER_FILE,
)
from ember.pipelines.krea2_edit_v2.constants import (
    EDIT_V2_FILES,
    EDIT_V2_LORA_REPO,
)
from ember.pipelines.krea2_v2.constants import (
    V2_VAE_FILE,
    V2_VAE_HF_PATH,
    V2_VAE_HF_REPO,
)
from ember.pipelines.minimax.constants import (
    MINIMAX_HF_FILES,
    MINIMAX_HF_REPO,
    MINIMAX_TURBO_LORA,
    MINIMAX_TURBO_LORA_REPO,
)
from ember.pipelines.wan.constants import (
    WAN_HF_FILES,
    WAN_HF_REPO,
    WAN_LIGHTNING_HIGH,
    WAN_LIGHTNING_LOW,
    WAN_LIGHTNING_REPO,
    WAN_RIFE_FILE,
    WAN_RIFE_MODEL,
    WAN_RIFE_REPO,
)
from ember.pipelines.qwen21.constants import QWEN21_HF_FILES, QWEN21_HF_REPO
from ember.pipelines.moss.constants import (
    MOSS_DMD_LORA,
    MOSS_DMD_REPO,
    MOSS_DMD_REPO_FILE,
    MOSS_HF_FILES,
    MOSS_HF_REPO,
)
from ember.pipelines.qwen_edit.constants import (
    QWEN_EDIT_HF_FILES,
    QWEN_EDIT_HF_REPO,
    QWEN_EDIT_LIGHTNING_FILES,
    QWEN_EDIT_LIGHTNING_REPO,
)
from ember.pipelines.zimage.constants import (
    ZIMAGE_HF_FILES,
    ZIMAGE_HF_REPO,
    ZIMAGE_UPSCALE_HF_FILE,
    ZIMAGE_UPSCALE_REPO,
)

DOWNLOAD_CHUNK = 8 * 1024 * 1024


def _took(dest: Path, t0: float) -> str:
    """What a finished download cost, as the tail of its ✓ line:
    " — 23.81 GB in 158 s, 150.7 MB/s". Also counted for the pod check's
    download summary. Neither huggingface_hub nor hf_xet prints progress
    into a container's log (no terminal), so this is the only place a pod
    log shows how fast its models came in. The format is read by the
    Runpod sniper (runpod_sniper/health.py SUFFIX_RE): keep it."""
    try:
        size = dest.stat().st_size
    except OSError:
        return ""
    secs = max(time.time() - t0, 1e-3)
    podcheck.note_download(size, secs)
    shown = ("%.2f GB" % (size / 1e9) if size >= 1e9 else "%.1f MB" % (size / 1e6)
             if size >= 1e6 else "%.1f kB" % (size / 1e3))
    return " — %s in %s s, %.1f MB/s" % (shown, "%.1f" % secs if secs < 10 else "%.0f" % secs,
                                          size / 1e6 / secs)


def _with_retries(fn, desc: str, source: str = "hf"):
    """Call fn() with backoff retries, in one of `source`'s download slots.

    pool.retry: no retry for a failure that cannot change (a 404, no
    access), and a shared cooldown when the source says 429.
    """
    return pool.retry(fn, desc, source)


def from_mirror(dest: Path, relpath: str) -> bool:
    """Try YOUR Hugging Face mirror for `relpath`. True if dest now exists.

    Never raises. A mirror miss — deleted file, expired token, HF outage —
    must degrade to the upstream fallback rather than abort a download that
    upstream could still satisfy. That is the whole point of having two
    sources; a mirror that can take the app down with it is not redundancy.

    The mirror itself is not pinned to a revision: it is your repo, only
    ever appended to, and pinning it would mean re-pinning after every
    upload. Upstream *is* pinned, because that is the one you do not
    control.
    """
    loc = mirror.location(relpath)
    if not loc:
        return False
    repo, path_in_repo = loc
    t0 = time.time()
    try:
        got = _with_retries(
            lambda: hf_hub_download(
                repo_id=repo, filename=path_in_repo,
                local_dir=MODELS_DIR, token=mirror.token(),
            ),
            desc=f"{relpath} (mirror)",
        )
        src = Path(got)
        if src.resolve() != dest.resolve():
            # The mirror's path in its repo need not be where ComfyUI
            # looks, so the file is moved into place (same filesystem).
            dest.parent.mkdir(parents=True, exist_ok=True)
            src.replace(dest)
        log.info("✓ %s (mirror: %s)%s", relpath, repo, _took(dest, t0))
        return True
    except Exception as exc:
        log.warning("Mirror %s could not serve %s (%s) — falling back to "
                    "upstream.", repo, path_in_repo, exc)
        return False


def fetch_hf_file(relpath: str) -> None:
    """Download one Comfy-Org/Krea-2 file into MODELS_DIR, keeping its subfolder."""
    dest = MODELS_DIR / relpath
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", relpath)
            return
        if from_mirror(dest, relpath):
            return
        log.info("↓ %s ...", relpath)
        t0 = time.time()
        _with_retries(
            lambda: hf_hub_download(
                repo_id=HF_MODEL_REPO,
                filename=relpath,
                local_dir=MODELS_DIR,
                token=HF_TOKEN,
                revision=mirror.revision(HF_MODEL_REPO),
            ),
            desc=relpath,
        )
        log.info("✓ %s (from %s)%s", relpath, HF_MODEL_REPO, _took(dest, t0))


def fetch_hf_repo_file(repo: str, relpath: str) -> None:
    """Download one file from any HF model repo laid out the way ComfyUI is.

    fetch_hf_file is this with the repo fixed to Comfy-Org/Krea-2, and
    fetch_hf_file_to is for a repo whose layout is *not* ComfyUI's. The
    MiniMax repo keeps diffusion_models/, text_encoders/ and vae/ exactly
    where ComfyUI wants them, and Z-Image's upscale model sits in its
    repo's upscale_models/, so the file lands in place with no rename —
    mirror first, then upstream at the pinned revision, like the rest.
    """
    dest = MODELS_DIR / relpath
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", relpath)
            return
        if from_mirror(dest, relpath):
            return
        log.info("↓ %s (from %s) ...", relpath, repo)
        t0 = time.time()
        _with_retries(
            lambda: hf_hub_download(
                repo_id=repo,
                filename=relpath,
                local_dir=MODELS_DIR,
                token=HF_TOKEN,
                revision=mirror.revision(repo),
            ),
            desc=relpath,
        )
        log.info("✓ %s (from %s)%s", relpath, repo, _took(dest, t0))


def fetch_abliterated_encoder() -> None:
    """Download the abliterated Qwen3-VL shards and merge them into one file."""
    relpath = f"text_encoders/{ABLITERATED_ENCODER_FILE}"
    dest = MODELS_DIR / relpath
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", ABLITERATED_ENCODER_FILE)
            return
        # The mirror stores the *merged* file, so a hit here skips the shard
        # download and the merge below entirely — several minutes and a large
        # transient disk+RAM spike on every cold pod.
        if from_mirror(dest, relpath):
            return
        log.info("↓ %s (from %s) ...", ABLITERATED_ENCODER_FILE, ABLITERATED_ENCODER_REPO)
        t0 = time.time()
        snap = _with_retries(
            lambda: snapshot_download(
                repo_id=ABLITERATED_ENCODER_REPO, token=HF_TOKEN,
                ignore_patterns=["*.bin", "*.gguf", "*.json", "*.txt", "*.md",
                                 "tokenizer*", "special_tokens*", "vocab*",
                                 "merges*", "config*", "preprocessor*"],
            ),
            desc=ABLITERATED_ENCODER_FILE,
        )
        from safetensors.torch import load_file, save_file

        shards = sorted(Path(snap).glob("**/*.safetensors"))
        if not shards:
            raise FileNotFoundError(f"No safetensors shards found in {snap}")
        state_dict = {}
        for shard in shards:
            state_dict.update(load_file(str(shard)))
        dest.parent.mkdir(parents=True, exist_ok=True)
        save_file(state_dict, str(dest))
        log.info("Merged abliterated encoder → %s", dest)
        log.info("✓ %s (from %s)%s", relpath, ABLITERATED_ENCODER_REPO, _took(dest, t0))


def fetch_edit_lora() -> None:
    """Download the Krea 2 Identity Edit LoRA into the loras folder."""
    relpath = f"loras/{EDIT_LORA_FILE}"
    dest = MODELS_DIR / relpath
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", EDIT_LORA_FILE)
            return
        if from_mirror(dest, relpath):
            return
        log.info("↓ %s (from %s) ...", EDIT_LORA_FILE, EDIT_LORA_REPO)
        t0 = time.time()
        _with_retries(
            lambda: hf_hub_download(
                repo_id=EDIT_LORA_REPO,
                filename=EDIT_LORA_FILE,
                local_dir=MODELS_DIR / "loras",
                token=HF_TOKEN,
                revision=mirror.revision(EDIT_LORA_REPO),
            ),
            desc=EDIT_LORA_FILE,
        )
        log.info("✓ %s (from %s)%s", relpath, EDIT_LORA_REPO, _took(dest, t0))


def fetch_edit_lora_v2(filename: str) -> None:
    """Download one Identity / General Edit V2 LoRA into the loras folder.

    Upstream only, at the pinned revision, and never from the mirror: the
    V2 LoRAs are licensed for non-commercial use, and the mirror repos are
    public.
    """
    dest = MODELS_DIR / "loras" / filename
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", filename)
            return
        log.info("↓ %s (from %s) ...", filename, EDIT_V2_LORA_REPO)
        t0 = time.time()
        _with_retries(
            lambda: hf_hub_download(
                repo_id=EDIT_V2_LORA_REPO,
                filename=filename,
                local_dir=MODELS_DIR / "loras",
                token=HF_TOKEN,
                revision=mirror.revision(EDIT_V2_LORA_REPO),
            ),
            desc=filename,
        )
        log.info("✓ loras/%s (from %s)%s", filename, EDIT_V2_LORA_REPO, _took(dest, t0))


def fetch_repackaged_file(repo: str, relpath: str) -> None:
    """Download one file from a Comfy-Org repackaged repo into MODELS_DIR.

    The Wan 2.2 repo keeps everything under split_files/,
    which local_dir downloads would mirror — so the file is moved up one
    level afterwards (a same-filesystem rename, no extra disk needed).
    """
    dest = MODELS_DIR / relpath
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", relpath)
            return
        if from_mirror(dest, relpath):
            return
        log.info("↓ %s (from %s) ...", relpath, repo)

        def _download():
            path = hf_hub_download(
                repo_id=repo,
                filename=f"split_files/{relpath}",
                local_dir=MODELS_DIR,
                token=HF_TOKEN,
                revision=mirror.revision(repo),
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            Path(path).rename(dest)

        t0 = time.time()
        _with_retries(_download, desc=relpath)
        log.info("✓ %s (from %s)%s", relpath, repo, _took(dest, t0))


def fetch_civitai_file(version_id: int, filename: str,
                       subdir: str = "loras") -> None:
    """Download a CivitAI model version with resume support and retries."""
    dest = MODELS_DIR / subdir / filename
    with pool.claim(dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            log.info("✓ %s (cached)", filename)
            return
        # CivitAI is the source most likely to have deleted the file by now,
        # so the mirror matters more here than anywhere else — and it needs no
        # CIVITAI_TOKEN.
        if from_mirror(dest, f"{subdir}/{filename}"):
            return

        def _download():
            part = dest.with_suffix(dest.suffix + ".part")
            resume_from = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={resume_from}-"} if resume_from else {}
            params = {"token": CIVITAI_TOKEN} if CIVITAI_TOKEN else {}
            with requests.get(
                f"https://civitai.com/api/download/models/{version_id}",
                params=params, headers=headers, stream=True,
                timeout=(15, 120), allow_redirects=True,
            ) as resp:
                if resp.status_code in (401, 403):
                    raise pool.Fatal(
                        f"CivitAI refused the download (HTTP {resp.status_code}). "
                        "Set the CIVITAI_TOKEN environment variable."
                    )
                if resp.status_code == 416:  # the .part file is already complete
                    part.rename(dest)
                    return
                resp.raise_for_status()
                if "text/html" in resp.headers.get("content-type", ""):
                    raise pool.Fatal(
                        "CivitAI returned a web page instead of a file — the "
                        "version id may be wrong, or the file requires login "
                        "(set CIVITAI_TOKEN)."
                    )
                resuming = resume_from > 0 and resp.status_code == 206
                with open(part, "ab" if resuming else "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=DOWNLOAD_CHUNK):
                        fh.write(chunk)
                expected = resp.headers.get("content-length")
                received = part.stat().st_size - (resume_from if resuming else 0)
                if expected and received != int(expected):
                    raise IOError(
                        f"Truncated download: got {received} of {expected} bytes"
                    )
            part.rename(dest)

        log.info("↓ %s (CivitAI version %d) ...", filename, version_id)
        t0 = time.time()
        _with_retries(_download, desc=filename, source="civitai")
        log.info("✓ %s/%s (CivitAI version %d)%s", subdir, filename, version_id, _took(dest, t0))


def fetch_hf_file_to(repo: str, relpath: str, dest: Path) -> None:
    """Download one file from a HF *model* repo to an exact local path.

    fetch_hf_file mirrors the repo's layout under MODELS_DIR, which only
    works when that layout already matches ComfyUI's. The V2 VAE lives at
    vae/wan/ upstream and has to land in vae/, so it is placed explicitly.
    """
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", dest.name)
            return
        if from_mirror(dest, dest.relative_to(MODELS_DIR).as_posix()):
            return
        log.info("↓ %s (from %s) ...", relpath, repo)

        def _download():
            path = hf_hub_download(repo_id=repo, filename=relpath,
                                   local_dir=MODELS_DIR, token=HF_TOKEN,
                                   revision=mirror.revision(repo))
            dest.parent.mkdir(parents=True, exist_ok=True)
            Path(path).rename(dest)

        t0 = time.time()
        _with_retries(_download, desc=relpath)
        log.info("✓ %s (from %s)%s", dest.relative_to(MODELS_DIR).as_posix(), repo,
                 _took(dest, t0))


def _from_record_mirror(dest: Path, record) -> bool:
    """Try the mirror a catalogue record names itself. True if dest now exists.

    The record's own `mirror` ({repo, path}) comes first because it is the
    one place a LoRA added in the DB can say where its copy lives: the
    bundled mirror_manifest.json is compiled into the binary, so it can only
    ever know about files that existed when this build was made.

    Same posture as from_mirror: never raises, not pinned (the mirror is
    ours and only appended to), and anonymous when the mirror is public —
    mirror.token() decides, so a stale HF_TOKEN cannot turn a public file
    into a 401. EMBER_NO_MIRROR turns this off along with the manifest.
    """
    if not record.mirror or not mirror.MIRROR_ENABLED:
        return False
    repo, path_in_repo = record.mirror["repo"], record.mirror["path"]
    t0 = time.time()
    try:
        got = _with_retries(
            lambda: hf_hub_download(
                repo_id=repo, filename=path_in_repo,
                local_dir=MODELS_DIR, token=mirror.token(),
            ),
            desc=f"{record.file} (mirror)",
        )
        src = Path(got)
        if src.resolve() != dest.resolve():
            # The mirror's layout is its own business — a path in the repo
            # that is not where ComfyUI looks lands under MODELS_DIR at that
            # path, and is moved into place (same filesystem, no copy).
            dest.parent.mkdir(parents=True, exist_ok=True)
            src.replace(dest)
        log.info("✓ %s (mirror: %s)%s", dest.relative_to(MODELS_DIR).as_posix(),
                 repo, _took(dest, t0))
        return True
    except Exception as exc:
        log.warning("Mirror %s could not serve %s (%s) — falling back.",
                    repo, path_in_repo, exc)
        return False


def fetch_private_file(url: str, dest: Path) -> None:
    """A private LoRA, through the signed link the catalogue carried.

    No mirror and no manifest: a private file is never copied anywhere
    public. Written to a .part file and moved into place, so an
    interrupted download is never mistaken for a cached one. The link is
    a credential for as long as it lasts, so it is never logged.
    """
    with pool.claim(dest):
        part = dest.with_name(dest.name + ".part")
        dest.parent.mkdir(parents=True, exist_ok=True)

        def get():
            with urllib.request.urlopen(url, timeout=120) as response, \
                    part.open("wb") as out:
                shutil.copyfileobj(response, out, 8 << 20)
            part.replace(dest)

        t0 = time.time()
        try:
            _with_retries(get, desc=f"{dest.name} (private)", source="r2")
        finally:
            part.unlink(missing_ok=True)
        log.info("✓ %s (private)%s", dest.relative_to(MODELS_DIR).as_posix(), _took(dest, t0))


def fetch_catalog_file(record, subdir: str) -> None:
    """Fetch one catalogue model or LoRA into MODELS_DIR/<subdir>/<file>.

    Tried in order, first hit wins:

      1. already on disk                  cached
      2. the record's own `mirror`        _from_record_mirror
      3. the bundled manifest's mirror    from_mirror, inside step 4's call
      4. the record's `source`            CivitAI, or HF at the pinned revision

    Step 3 is not called here because both upstream fetchers already try it
    first, keyed on the same relative path. Calling it here as well would
    make a failing manifest mirror run its whole retry cycle twice per file.

    Raises when every source failed; download_catalog decides what that
    costs, which is one dropdown choice rather than the setup.
    """
    relpath = f"{subdir}/{record.file}"
    dest = MODELS_DIR / relpath
    with pool.claim(dest):
        if dest.exists():
            log.info("✓ %s (cached)", relpath)
            return
        if _from_record_mirror(dest, record):
            return
        source = record.source
        if source["kind"] == "civitai":
            fetch_civitai_file(source["version"], record.file, subdir=subdir)
        elif source["kind"] == "r2":
            fetch_private_file(source["url"], dest)
        else:
            # Upstream's layout (e.g. vae/wan/ or a repo root) need not be
            # ComfyUI's, so the file is placed at dest explicitly.
            fetch_hf_file_to(source["repo"], source["path"], dest)


def _submit(desc: str, fetch, fail=None) -> None:
    """Queue one file's fetch on the download pool (pool.py).

    `fail(exc)` logs what a failure costs: one tab, one dropdown choice.
    Without it the failure is required, as it always was for the pieces
    every Krea tab needs, and download_everything raises it once the rest
    of the downloads have finished.
    """
    def run():
        try:
            fetch()
        except Exception as exc:
            if fail is None:
                raise
            fail(exc)

    pool.submit(desc, run, required=fail is None)


def download_catalog() -> None:
    """Fetch every model and LoRA the enabled catalogue features offer.

    What to fetch is the union of the catalogue lists of the features that
    need this group and are on — the four Krea tabs, Z-Image, both Qwen 2.1
    tabs, Anima, MOSS, the two MiniMax tabs and Wan. MiniMax and Wan fall back to
    their built-in models when the catalogue lists none (catalog.py), so
    their checkpoints come through here either way. A tab that is off
    contributes nothing, so a V2-only licence never downloads a model only
    Krea2 offers, and vice versa. A model's `parts` (Wan 14B's second
    expert) come with it.

    Each file once. The same LoRA sits in every tab's list and two model
    records may share one file (same weights, different steps/CFG), so the
    union is keyed on the destination path, not on the id — that is the
    thing that actually costs bandwidth and disk.

    Every item is independent: a missing file greys out one dropdown choice
    (the tab reports it as not downloaded) and the next run retries it.
    Models first, because a tab with no model cannot run at all and a tab
    with a missing LoRA only loses one row.
    """
    keys = features.enabled_needing("catalog")
    cat = catalog.get()
    # relpath -> (record, subdir, what to call it in a log line)
    wanted: dict[str, tuple] = {}
    for key in keys:
        for model in cat.feature_models(key):
            wanted.setdefault(f"diffusion_models/{model.file}",
                              (model, "diffusion_models", f"model {model.id}"))
            for role, part in model.parts:
                wanted.setdefault(f"diffusion_models/{part.file}",
                                  (part, "diffusion_models",
                                   f"model {model.id} ({role})"))
    for key in keys:
        for lora in cat.feature_loras(key):
            wanted.setdefault(f"loras/{lora.file}",
                              (lora, "loras", f"LoRA {lora.id}"))
    if not wanted:
        log.warning("The catalogue lists no models or LoRAs for %s — "
                    "nothing to download for those tabs.",
                    ", ".join(keys) or "(no enabled feature)")
        return
    log.info("Catalogue files for %s: %d", ", ".join(keys), len(wanted))
    for relpath, (record, subdir, what) in wanted.items():
        _submit(relpath,
                lambda record=record, subdir=subdir: fetch_catalog_file(record, subdir),
                lambda exc, what=what, relpath=relpath: log.error(
                    "Catalogue %s (%s) unavailable (%s) — that dropdown "
                    "choice will refuse to run until a later run fetches it.",
                    what, relpath, exc))


def download_v2_models() -> None:
    """Fetch the Wan 2.1 VAE the Krea 2 V2 pipeline decodes with (~0.25 GB).

    The V2 tabs' models and LoRAs are catalogue entries, fetched by the
    "catalog" group; this is the one V2-only pipeline file the catalogue
    does not describe. A failure disables only the V2 tabs, which name what
    they are waiting for, and the next run retries it.
    """
    _submit(V2_VAE_FILE,
            lambda: fetch_hf_file_to(V2_VAE_HF_REPO, V2_VAE_HF_PATH,
                                     MODELS_DIR / "vae" / V2_VAE_FILE),
            lambda exc: log.error(
                "Krea 2 V2 VAE %s unavailable (%s) — the V2 tab will refuse "
                "to run until a later run fetches it.", V2_VAE_FILE, exc))


def download_text_encoder() -> None:
    """Fetch the Qwen3-VL text encoder every Krea 2 pipeline shares.

    The abliterated build is preferred and the stock one is the fallback,
    so a failure here costs prompt latitude rather than a working tab.
    """
    def fetch():
        try:
            fetch_abliterated_encoder()
        except Exception as exc:
            log.error(
                "Abliterated encoder unavailable (%s) — "
                "falling back to the standard encoder.", exc,
            )
            fetch_hf_file(f"text_encoders/{TEXT_ENCODER_FILE}")

    _submit("text encoder", fetch)


def download_krea2_models() -> None:
    """Fetch the Qwen image VAE the Krea2 and Krea2 Edit tabs decode with
    (~0.25 GB).

    Shared by both tabs — whichever of them is on pulls this group in, and
    it is fetched once however many of them are. Their models and LoRAs
    are catalogue entries, fetched by the "catalog" group; this is only the
    pipeline file the catalogue does not describe.
    """
    for relpath in HF_MODEL_FILES:
        _submit(relpath, lambda relpath=relpath: fetch_hf_file(relpath))


def download_edit_lora() -> None:
    """Fetch the Krea 2 Identity Edit LoRA (~1.9 GB) for the Edit tab."""
    # The Edit tab warns when this file is missing; everything else works.
    _submit(EDIT_LORA_FILE, fetch_edit_lora,
            lambda exc: log.error(
                "Identity Edit LoRA unavailable (%s) — the Edit tab will stay "
                "disabled until it downloads on a later run.", exc))


def download_edit_lora_v2() -> None:
    """Fetch the Identity and General Edit V2 LoRAs (~1.8 GB each).

    Each file is tried on its own: the Edit V2 tab only refuses the choice
    whose file is missing, and the next run retries it.
    """
    for filename in EDIT_V2_FILES:
        _submit(filename,
                lambda filename=filename: fetch_edit_lora_v2(filename),
                lambda exc, filename=filename: log.error(
                    "Edit V2 LoRA %s unavailable (%s) — the Edit V2 tab will "
                    "refuse the choice that needs it until a later run "
                    "fetches it.", filename, exc))


def _shared(relpaths) -> list:
    """A pipeline's file list without its diffusion models.

    The Wan and MiniMax checkpoints are catalogue models, fetched by the
    "catalog" group whichever ones the licence server lists; what their own
    groups still fetch is the encoder, VAEs and LoRAs every checkpoint
    shares.
    """
    return [relpath for relpath in relpaths
            if not relpath.startswith("diffusion_models/")]


def download_wan_models() -> None:
    """Fetch what every Wan 2.2 checkpoint shares (~9 GB).

    The text encoder and both VAEs from Comfy-Org's repack, the turbo
    LoRAs from lightx2v's repo, whose root they sit at, and the RIFE
    checkpoint Smooth motion uses (~21 MB) from a community copy, into the
    folder the frame interpolation pack's ckpts/ is linked to. The
    checkpoints themselves (~39 GB for the built-in two) are catalogue
    models, fetched by the "catalog" group.
    """
    for relpath in _shared(WAN_HF_FILES):
        # A missing Wan file only degrades the Video tab; the Krea tabs
        # must never be affected by it.
        _submit(relpath,
                lambda relpath=relpath: fetch_repackaged_file(WAN_HF_REPO, relpath),
                lambda exc, relpath=relpath: log.error(
                    "Wan 2.2 file %s unavailable (%s) — the Video tab will "
                    "refuse to run until a later run fetches it.", relpath, exc))
    for lora in (WAN_LIGHTNING_HIGH, WAN_LIGHTNING_LOW):
        _submit(lora,
                lambda lora=lora: fetch_hf_file_to(WAN_LIGHTNING_REPO, lora,
                                                   MODELS_DIR / "loras" / lora),
                lambda exc, lora=lora: log.error(
                    "Wan 2.2 turbo LoRA %s unavailable (%s) — Turbo mode will "
                    "refuse to run until a later run fetches it.", lora, exc))
    _submit(WAN_RIFE_MODEL,
            lambda: fetch_hf_file_to(WAN_RIFE_REPO, WAN_RIFE_MODEL,
                                     MODELS_DIR / WAN_RIFE_FILE),
            lambda exc: log.error(
                "RIFE checkpoint %s unavailable (%s) — Smooth motion will be "
                "skipped until a later run fetches it.", WAN_RIFE_MODEL, exc))


def download_minimax_models() -> None:
    """Fetch what every MiniMax H3 checkpoint shares (~35 GB) — both
    MiniMax tabs share them. The checkpoint itself (~21 GB for the built-in
    one) is a catalogue model, fetched by the "catalog" group.

    Every item is independent, the same posture as the Wan downloader: a
    missing file degrades only the two MiniMax tabs, which name what they
    are waiting for, and the next run retries it. The four Comfy-Org files
    download straight into place; the turbo LoRA sits at the root of
    lightx2v's repo and has to be placed under loras/ by hand.
    """
    for relpath in _shared(MINIMAX_HF_FILES):
        _submit(relpath,
                lambda relpath=relpath: fetch_hf_repo_file(MINIMAX_HF_REPO, relpath),
                lambda exc, relpath=relpath: log.error(
                    "MiniMax H3 file %s unavailable (%s) — the MiniMax tabs "
                    "will refuse to run until a later run fetches it.",
                    relpath, exc))
    _submit(MINIMAX_TURBO_LORA,
            lambda: fetch_hf_file_to(MINIMAX_TURBO_LORA_REPO, MINIMAX_TURBO_LORA,
                                     MODELS_DIR / "loras" / MINIMAX_TURBO_LORA),
            lambda exc: log.error(
                "MiniMax H3 turbo LoRA %s unavailable (%s) — the MiniMax tabs "
                "will refuse to run until a later run fetches it.",
                MINIMAX_TURBO_LORA, exc))


def download_zimage_models() -> None:
    """Fetch Z-Image Turbo's text encoder, VAE and upscale model (~8.4 GB).

    The diffusion model is a catalogue record, fetched by the "catalog"
    group; these are the pipeline files the catalogue does not describe.
    Every item is independent, the same posture as the Wan and MiniMax
    downloaders: a missing file costs only the Z-Image tab, which names
    what it is waiting for, and the next run retries it. The two Comfy-Org
    files sit under split_files/ upstream, like Wan's; the upscale model is
    fetched whether or not the Upscale tick is ever used, at 67 MB.
    """
    for relpath in ZIMAGE_HF_FILES:
        _submit(relpath,
                lambda relpath=relpath: fetch_repackaged_file(ZIMAGE_HF_REPO, relpath),
                lambda exc, relpath=relpath: log.error(
                    "Ember Lite file %s unavailable (%s) — the Ember Lite tab "
                    "will refuse to run until a later run fetches it.",
                    relpath, exc))
    _submit(ZIMAGE_UPSCALE_HF_FILE,
            lambda: fetch_hf_repo_file(ZIMAGE_UPSCALE_REPO, ZIMAGE_UPSCALE_HF_FILE),
            lambda exc: log.error(
                "Ember Lite upscale model %s unavailable (%s) — Upscale 1.5x "
                "will refuse to run until a later run fetches it.",
                ZIMAGE_UPSCALE_HF_FILE, exc))


def download_qwen21_models() -> None:
    """Fetch Qwen Image 2.1's text encoder and VAE (~10.0 GB).

    The diffusion model is a catalogue record, fetched by the "catalog"
    group; these are the pipeline files the catalogue does not describe.
    The repo keeps them in ComfyUI's own folders, so each lands in place.
    Every item is independent, the same posture as the Z-Image
    downloader: a missing file costs only the Qwen 2.1 tab, which names
    what it is waiting for, and the next run retries it.
    """
    for relpath in QWEN21_HF_FILES:
        _submit(relpath,
                lambda relpath=relpath: fetch_hf_repo_file(QWEN21_HF_REPO, relpath),
                lambda exc, relpath=relpath: log.error(
                    "Qwen 2.1 file %s unavailable (%s) — the Qwen 2.1 Reference "
                    "tab will refuse to run until a later run fetches it.",
                    relpath, exc))


def download_qwen_edit_models() -> None:
    """Fetch Qwen-Image-Edit-2511's text encoder and Lightning LoRAs (~11 GB).

    The diffusion model is a catalogue record, fetched by the "catalog"
    group, and the VAE is the Krea tabs' Qwen image VAE — the same file —
    fetched by the "krea2" group the feature also names. The encoder sits
    under split_files/ upstream, like Z-Image's; the two Lightning LoRAs
    sit at the root of lightx2v's repo and are placed in loras/, like the
    MiniMax turbo LoRA. Every item is independent: a missing encoder costs
    the tab, a missing LoRA only its Speed choice, and the next run
    retries it.
    """
    for relpath in QWEN_EDIT_HF_FILES:
        _submit(relpath,
                lambda relpath=relpath: fetch_repackaged_file(QWEN_EDIT_HF_REPO, relpath),
                lambda exc, relpath=relpath: log.error(
                    "Qwen Edit 2511 file %s unavailable (%s) — the Qwen Edit "
                    "2511 tab will refuse to run until a later run fetches it.",
                    relpath, exc))
    for filename in QWEN_EDIT_LIGHTNING_FILES:
        _submit(filename,
                lambda filename=filename: fetch_hf_file_to(
                    QWEN_EDIT_LIGHTNING_REPO, filename, MODELS_DIR / "loras" / filename),
                lambda exc, filename=filename: log.error(
                    "Qwen Edit 2511 Lightning LoRA %s unavailable (%s) — that "
                    "Speed choice will refuse to run until a later run fetches "
                    "it.", filename, exc))


def download_anima_models() -> None:
    """Fetch Anima's text encoder (~1.2 GB).

    The diffusion model is a catalogue record, fetched by the "catalog"
    group, and the VAE is the Krea tabs' Qwen image VAE, fetched by the
    "krea2" group the feature also names. The repo keeps the encoder under
    split_files/, so it is fetched like Wan's and Z-Image's. A missing
    file costs only the Anima tab, which names what it is waiting for, and
    the next run retries it.
    """
    for relpath in ANIMA_HF_FILES:
        _submit(relpath,
                lambda relpath=relpath: fetch_repackaged_file(ANIMA_HF_REPO, relpath),
                lambda exc, relpath=relpath: log.error(
                    "Anima file %s unavailable (%s) — the Anima tab will refuse "
                    "to run until a later run fetches it.", relpath, exc))


def download_moss_models() -> None:
    """Fetch MOSS-Image's text encoder, VAE and 8-step LoRA (~11 GB).

    The diffusion model is a catalogue record, fetched by the "catalog"
    group. Comfy-Org's repack keeps the encoder and VAE at the repo root
    under ComfyUI's own folder names, so each lands at the same relative
    path. The DMD LoRA is lodestones' lora.safetensors, renamed on the way
    into loras/. Every item is independent: a missing encoder or VAE costs
    the tab, a missing LoRA only Fast, and the next run retries it.
    """
    for relpath in MOSS_HF_FILES:
        _submit(relpath,
                lambda relpath=relpath: fetch_hf_file_to(MOSS_HF_REPO, relpath,
                                                         MODELS_DIR / relpath),
                lambda exc, relpath=relpath: log.error(
                    "MOSS file %s unavailable (%s) — the MOSS tab will refuse "
                    "to run until a later run fetches it.", relpath, exc))
    _submit(MOSS_DMD_LORA,
            lambda: fetch_hf_file_to(MOSS_DMD_REPO, MOSS_DMD_REPO_FILE,
                                     MODELS_DIR / "loras" / MOSS_DMD_LORA),
            lambda exc: log.error(
                "MOSS 8-step LoRA unavailable (%s) — Fast will refuse to run "
                "until a later run fetches it.", exc))


# Asset group → the function that queues its files. Iteration order is the
# order the pool starts them in, so the cheap shared pieces begin before the
# tens of gigabytes.
ASSET_GROUPS = {
    "text_encoder": download_text_encoder,
    "krea2": download_krea2_models,
    "edit_lora": download_edit_lora,
    "edit_lora_v2": download_edit_lora_v2,
    "v2": download_v2_models,
    "catalog": download_catalog,
    "zimage": download_zimage_models,
    "qwen21": download_qwen21_models,
    "qwen_edit": download_qwen_edit_models,
    "anima": download_anima_models,
    "moss": download_moss_models,
    "wan": download_wan_models,
    "minimax": download_minimax_models,
}

# Groups that can pull a file from CivitAI, which is the only source here
# that usually needs a token. Only the catalogue does now — whether it
# actually will depends on the records, but a warning that is sometimes
# unnecessary beats a silent run of refused downloads.
CIVITAI_GROUPS = {"catalog"}


def download_everything() -> None:
    """Fetch exactly what the enabled features need, and nothing else.

    Driven by features.assets() rather than a fixed sequence: a feature
    that is off never reaches its downloader, which is where the flags
    actually save money — Wan is ~49 GB.
    """
    groups = features.assets()
    if not groups:
        log.info("No feature needs any model files — skipping downloads")
        return

    # A group named in features.py with no downloader here would otherwise
    # fetch nothing at all and only surface as an empty model dropdown much
    # later, so say it plainly at the point the two lists disagree.
    unknown = groups - set(ASSET_GROUPS)
    if unknown:
        log.error(
            "No downloader for asset group(s): %s — the features needing "
            "them will have no models. features.py and downloads.py "
            "disagree; this is a bug, not a configuration problem.",
            ", ".join(sorted(unknown)),
        )

    log.info("Downloading asset groups: %s", ", ".join(sorted(groups)))
    if CIVITAI_GROUPS & groups and not CIVITAI_TOKEN:
        log.warning(
            "CivitAI LoRAs are configured but no CIVITAI_TOKEN environment "
            "variable is set — trying anonymously (many downloads will be "
            "refused)."
        )
    if pool.parallel():
        log.info("Downloading up to %d files at once (EMBER_DOWNLOAD_WORKERS)",
                 DOWNLOAD_WORKERS)
    t0 = time.time()
    for name, queue in ASSET_GROUPS.items():
        if name in groups:
            queue()
    # Every queued file, then the first failure that was not allowed to be
    # one — after the rest have finished, so one missing VAE does not
    # abandon forty gigabytes half-way.
    pool.wait()
    log.info("Model downloads took %.0f s", time.time() - t0)
