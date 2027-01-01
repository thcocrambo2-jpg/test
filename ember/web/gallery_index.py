"""An index of everything in OUTPUT_DIR, plus the thumbnails the grids show.

Two problems, one module.

**Listing.** The gallery used to answer "what has been generated?" with three
`rglob` sweeps of the whole output tree and a `stat()` per file, on every
refresh. Here the answer is cached per *directory*, keyed on that directory's
own mtime: POSIX requires a directory's mtime to change when an entry is
created, deleted or renamed in it, so a directory that has not been written to
since the last look can reuse its cached file list for the price of one
`stat()`. After a generation exactly one directory has changed, so a refresh
costs one `scandir` of that directory instead of a walk of everything.

**Thumbnails.** The grids used to be handed full-resolution PNGs — several MB
each, down a link to a browser that is usually nowhere near the pod. A 512px
WebP is 30-60 KB, so a page of ten goes from ~25 MB to well under one. Thumbs
are written once, just after a workflow finishes, on a background thread.

Videos get one too, from their opening frame, which costs a call out to
ffmpeg — the one thing here that is not Pillow. A pod without ffmpeg on PATH
is not an error: it falls through to the same no-thumbnail path as everything
else, and the browser paints the first frame itself.

There is deliberately **no backfill**: anything that already existed before
this module arrived never gets a thumbnail, and `thumb_for()` simply returns
the original for it. That keeps startup free and means a missing, failed or
still-encoding thumbnail all land in the same, already-working code path.

Imports nothing from the API layer — the index is testable headless, and
`ember.comfy.client` can call `note_new` without dragging the web app in
behind it.
"""

import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from PIL import Image

from ember import guest
from ember.generation import recipes
from ember.logs import log
from ember.settings import OUTPUT_DIR

# What counts as a generated output. Anything else in OUTPUT_DIR — notably
# the zip zip_outputs() writes there — is not indexed and so cannot end up
# in a gallery or, via list_media(), inside the next zip.
IMAGE_EXT = (".png",)
VIDEO_EXT = (".mp4", ".webm")
MEDIA_EXT = IMAGE_EXT + VIDEO_EXT

# Thumbnails live under OUTPUT_DIR so the same containment that serves
# generated files already covers them, and under a *dotted* name so the one
# rule that skips them from the index — "ignore entries starting with a
# dot" — also keeps them out of the zip.
THUMBS_DIR = OUTPUT_DIR / ".thumbs"
THUMB_LONG_EDGE = 512
THUMB_QUALITY = 80

# Long enough that a busy box still finishes, short enough that a file
# ffmpeg cannot make sense of does not hold a thumbnail worker forever.
# A frame grab off local disk is milliseconds; this is the pathological
# case, not the expected one.
_FFMPEG_TIMEOUT = 30

# A directory whose mtime is younger than this is re-read every time rather
# than cached. Some mounts still expose whole-second mtimes, and on those a
# file landing in the same tick as the scan that cached the directory would
# otherwise stay invisible indefinitely. Costs one extra scandir of whichever
# directory was just written to, and only until it settles.
_SETTLE_NS = 2_000_000_000

# How long a file whose completion nobody vouched for has to sit untouched
# before the index will show it.
#
# ComfyUI writes a video *in place*, under its final name, for the whole
# encode: SaveVideo hands av.open() the real path, so the .mp4 is in the
# output folder from its first byte and is not playable until the last —
# mp4 is written with `+faststart`, which reopens the finished file and
# rewrites it end to end to move the moov atom to the front. A clip listed
# and served in that window is a file whose bytes are about to change
# completely, and /media tells browsers to keep what they got for a day.
#
# So a file is shown when either:
#
#   * something wrote it and said so — note_new's paths, below, which is
#     every file this app generates and the reason the wait costs a
#     generated clip nothing; or
#   * nothing has touched it for this long. That is what covers the files
#     this process did not write: anything from a previous run, and
#     anything copied into the output folder by hand.
#
# Thirty seconds because it only ever delays a file nobody announced, and
# an encode that has stalled mid-write for half a minute is not something
# to guess about.
_WRITE_SETTLE = 30.0

# Relative keys note_new has vouched for, each with the time it did.
#
# Pruned to the settle window on every call, because an entry older than
# that has stopped meaning anything: the file's own mtime is by then at
# least that old too — it finished before it was announced — so the age
# test above lets it through on its own. That bounds this to the files
# finished in the last half minute rather than every file a long-lived pod
# has ever made.
_CONFIRMED: dict[str, float] = {}


class _Dir:
    """One directory's cached contents, valid while its mtime is unchanged."""

    __slots__ = ("mtime_ns", "files", "subdirs")

    def __init__(self, mtime_ns, files, subdirs):
        self.mtime_ns = mtime_ns
        self.files = files          # [(path, mtime), ...] — media only
        self.subdirs = subdirs      # [path, ...]


# Guards _DIRS and _ORDER together. Routes are served from a thread pool,
# so concurrent readers are the normal case, not the edge case. The
# thumbnail workers never take it — encoding must not block a page load.
_LOCK = threading.RLock()
_DIRS: dict[str, _Dir] = {}
# every (media path, mtime), newest first
_ORDER: list[tuple[str, float]] | None = None


def _rescan() -> None:
    """Bring _DIRS and _ORDER up to date. Caller holds _LOCK."""
    global _ORDER
    dirty = _ORDER is None
    now_ns = time.time_ns()
    files: list[tuple[str, float]] = []
    seen: set[str] = set()
    stack = [str(OUTPUT_DIR)]
    while stack:
        path = stack.pop()
        try:
            st = os.stat(path)
        except OSError:              # vanished between listing and stat
            dirty |= _DIRS.pop(path, None) is not None
            continue
        seen.add(path)
        cached = _DIRS.get(path)
        if cached is not None and cached.mtime_ns == st.st_mtime_ns:
            files.extend(cached.files)
            stack.extend(cached.subdirs)
            continue
        dirty = True
        entries: list[tuple[str, float]] = []
        subdirs: list[str] = []
        try:
            with os.scandir(path) as it:
                for entry in it:
                    # The one rule that excludes .thumbs, and any other
                    # bookkeeping directory added later, for free.
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            subdirs.append(entry.path)
                        elif entry.name.lower().endswith(MEDIA_EXT):
                            # scandir already cached this stat — it is not
                            # the per-file syscall rglob+stat used to pay.
                            entries.append((entry.path, entry.stat().st_mtime))
                    except OSError:
                        continue
        except OSError:
            _DIRS.pop(path, None)
            continue
        files.extend(entries)
        stack.extend(subdirs)
        if now_ns - st.st_mtime_ns > _SETTLE_NS:
            _DIRS[path] = _Dir(st.st_mtime_ns, entries, subdirs)
        else:
            _DIRS.pop(path, None)    # too fresh to trust — look again next time
    for gone in set(_DIRS) - seen:
        del _DIRS[gone]
        dirty = True
    if dirty:
        _ORDER = sorted(files, key=lambda item: item[1], reverse=True)


def _rel_key(path: str) -> str:
    """`path` as _CONFIRMED spells it: relative to OUTPUT_DIR, forward slashes.

    The same key key_for() produces, by string surgery rather than by
    resolving: this is asked once per young file per listing, and the whole
    point of the directory cache is that a listing costs no per-file
    syscalls. Both spellings agree on everything under OUTPUT_DIR, which is
    the only place either is used — _rescan walks down from OUTPUT_DIR
    itself, so every path it holds is already inside it.
    """
    return os.path.relpath(path, OUTPUT_DIR).replace(os.sep, "/")


def _finished(path: str, mtime: float, now: float) -> bool:
    """Whether `path` is a file nothing is still writing. Caller holds _LOCK.

    The cheap half first: a file nothing has touched for _WRITE_SETTLE is
    its own proof, and on a folder of a thousand clips that is every one of
    them bar the few made in the last half minute.
    """
    if now - mtime > _WRITE_SETTLE:
        return True
    return _rel_key(path) in _CONFIRMED


def settled(path) -> bool:
    """Whether `path` has finished being written, as far as this can tell.

    The question /media has to ask before it promises a browser that the
    bytes it is about to send are worth keeping for a day. Takes its own
    stat, because its caller is holding a resolved path and not a listing.

    A file that is not there at all is not finished — the caller is about
    to 404 it anyway, and "cache this hard" is the wrong answer to give
    about a path with nothing behind it.
    """
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return False
    now = time.time()
    if now - mtime > _WRITE_SETTLE:
        return True
    key = key_for(path)
    if key is None:                  # outside the tree; nothing vouches for it
        return False
    with _LOCK:
        return key in _CONFIRMED


def list_media() -> list[str]:
    """Every *finished* generated image and video under OUTPUT_DIR, newest first.

    The filter is applied here rather than in _rescan so that a file held
    back cannot be baked into a cached directory listing: _DIRS is keyed on
    a directory's mtime, and a clip excluded while it was being written
    would then stay excluded for as long as nothing else was written beside
    it — which for a hand-copied file is forever. Held back is a state a
    file grows out of, so the test belongs on the read path.
    """
    with _LOCK:
        _rescan()
        now = time.time()
        return [path for path, mtime in (_ORDER or ())
                if _finished(path, mtime, now)]


def list_images(limit: int | None = None) -> list[str]:
    """The newest generated stills, for the pick-a-previous-image galleries."""
    stills = [p for p in list_media() if p.lower().endswith(IMAGE_EXT)]
    return stills if limit is None else stills[:limit]


def list_videos() -> list[str]:
    """The generated clips, newest first, for the gallery's Videos filter."""
    return [p for p in list_media() if p.lower().endswith(VIDEO_EXT)]


def note_new(paths) -> None:
    """A workflow just wrote these files — index them and thumbnail them.

    Registered against client.on_output, so it runs for every finished
    prompt regardless of which tab asked for it.

    It is also the one thing that can say a generated file is *finished*.
    ComfyUI writes in place under the final name, so the index cannot tell
    a clip that is done from one that is three frames in by looking at it —
    see _WRITE_SETTLE. This is called once the prompt has finished writing,
    so what it names is complete, and saying so here is what keeps a clip
    off the settle wait its own encode would otherwise put it through.

    Dropping the containing directories rather than patching their cached
    entry lists is deliberate: the next listing re-reads exactly the
    directories that changed and nothing else, which is both the cheapest
    correct answer and immune to the whole-second mtime granularity
    _SETTLE_NS otherwise has to guess around.

    Returns immediately — the WebP encoding happens on _THUMB_POOL, so the
    caller's generator can keep streaming progress to the UI.
    """
    global _ORDER
    paths = [str(p) for p in paths]
    now = time.time()
    with _LOCK:
        # Vouched for before the cache is dropped, so the very next listing
        # — which is the one the browser makes the instant the run's
        # "finished" event lands — already shows them.
        for path in paths:
            key = key_for(path)
            if key is not None:
                _CONFIRMED[key] = now
        for stale in [k for k, when in _CONFIRMED.items()
                      if now - when > _WRITE_SETTLE]:
            del _CONFIRMED[stale]
        for directory in {os.path.dirname(p) for p in paths}:
            _DIRS.pop(directory, None)
        _ORDER = None
    for path in paths:
        _submit_thumb(path)


def key_for(path) -> str | None:
    """`path` as the store's key: relative to OUTPUT_DIR, forward slashes.

    The same spelling `recipes._key` uses, deliberately — a generated file
    has exactly one name across the index, its recipe and the API, and
    that name is a *relative* one. None for anything outside the tree.

    This is the only form of a path that is allowed to cross the wire.
    An absolute path names the pod's filesystem, and there is no version
    of a browser knowing `/workspace/krea2/output/...` that is useful
    enough to be worth handing out.
    """
    try:
        return Path(path).resolve().relative_to(
            Path(OUTPUT_DIR).resolve()).as_posix()
    except (ValueError, OSError):
        return None


def safe_path(path) -> Path:
    """A caller-supplied path, resolved and proven to be a generated output.

    Two rules, and they are the same two the index uses to decide what it
    lists in the first place: the path must resolve to somewhere *inside*
    OUTPUT_DIR, and it must end in a media extension. Accepts either an
    absolute path or one relative to OUTPUT_DIR, so a wire `path_id` and
    an internal path go through the same check.

    **Raises** ValueError or OSError. Every caller here handles that, and
    the raising is the point — this is the one containment check in the
    app, and a version that returned None would be one `if` away from
    letting a forged path through.

    Extracted from delete() because two more callers arrived that need
    exactly this and nothing else: the API serves generated files at
    /media and /thumbs, and both have to be contained to OUTPUT_DIR.
    Three call sites and one implementation, rather than three
    implementations and a hope.
    """
    target = Path(path)
    if not target.is_absolute():
        target = Path(OUTPUT_DIR) / target
    target = target.resolve()
    target.relative_to(Path(OUTPUT_DIR).resolve())      # raises if outside
    if guest.active() and not recipes.is_guest(target):
        # Not theirs, or nobody knows whose: the same answer as a file
        # that is not there.
        raise ValueError("not a guest's file")
    if not target.name.lower().endswith(MEDIA_EXT):
        raise ValueError("not a generated output")
    return target


def delete(path) -> bool:
    """Delete one generated file and its thumbnail. Returns whether it went.

    Permanent — there is no trash to fish it back out of, which is what
    the caller's confirm step is for.

    Deliberately narrow about what it will touch — see safe_path, which is
    the whole of that narrowness. The caller resolves a gallery click
    against client-supplied data, so a stale or forged path must not be
    able to reach `.recipes.jsonl`, the zip, or anything outside the
    output tree at all.

    Never raises. A file that has already gone counts as success — the
    caller asked for it not to be there — and every other OSError comes
    back as False for the caller to report.
    """
    try:
        target = safe_path(path)
    except (ValueError, OSError) as exc:
        log.warning("Refusing to delete %s (%s)", path, exc)
        return False

    try:
        target.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Could not delete %s: %s", target, exc)
        return False
    try:
        thumb_path(target).unlink(missing_ok=True)
    except (ValueError, OSError) as exc:
        # Nothing lists .thumbs, so a leftover thumbnail is invisible
        # rather than wrong — not worth failing a delete that has already
        # happened and cannot be undone.
        log.warning("Could not delete the thumbnail for %s: %s", target, exc)

    # The whole cache rather than the one directory: _DIRS is keyed on the
    # paths os.scandir built walking down from OUTPUT_DIR, and `target` has
    # been through resolve(), so the two spellings are not guaranteed to
    # match. A delete is a rare, deliberate gesture — one extra walk of the
    # tree is the right price for not having to reason about that.
    invalidate()
    log.info("Gallery: deleted %s", target)
    return True


def invalidate() -> None:
    """Forget everything — the next listing walks the tree from scratch."""
    global _ORDER
    with _LOCK:
        _DIRS.clear()
        _ORDER = None


# ── Thumbnails ────────────────────────────────────────────────────────────────

def thumb_path(path) -> Path:
    """Where `path`'s thumbnail lives, whether or not it has been made yet.

    The original's full filename is kept and `.webp` *appended* rather than
    substituted, so `Krea2_1_.png` and `Krea2_1_.mp4` cannot collide on one
    thumbnail — and going either direction stays a pure string operation.
    The subfolder tree is mirrored, which keeps `wan/`'s videos out of a
    single flat directory of thousands of entries.

        output/Krea2_00042_.png  →  output/.thumbs/Krea2_00042_.png.webp
        output/wan/W_00003_.mp4  →  output/.thumbs/wan/W_00003_.mp4.webp
    """
    rel = Path(path).relative_to(OUTPUT_DIR)
    return THUMBS_DIR / rel.parent / (rel.name + ".webp")


def thumb_for(path) -> str:
    """`path`'s thumbnail if one exists, else `path` itself.

    The fallback is the whole no-backfill policy in one line: nothing is
    generated on the browse path, so a pre-existing image, a video, a
    thumbnail that failed to encode and one that is still encoding all
    render the same way — as the original.
    """
    path = str(path)
    try:
        thumb = thumb_path(path)
    except ValueError:              # not under OUTPUT_DIR
        return path
    return str(thumb) if thumb.exists() else path


def has_thumb(path) -> bool:
    """Whether `path` has a thumbnail encoded, as opposed to a fallback.

    The question `thumb_for` answers implicitly and the API has to answer
    out loud: a caller handed a thumbnail URL will fetch it, so offering
    one that resolves back to the original is offering to send the whole
    file twice.
    """
    try:
        return thumb_path(path).exists()
    except ValueError:              # not under OUTPUT_DIR
        return False


def thumbs_for(paths) -> list[str]:
    """thumb_for over a page of paths, order preserved."""
    return [thumb_for(p) for p in paths]


# Two workers: WebP encoding is CPU work on a box whose CPU is also busy
# feeding the GPU, and a generator produces an image every few seconds at
# best, so more would only compete with the thing being waited on.
_THUMB_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="thumb")


def _encode_thumb(img, dst: Path) -> None:
    """Write one already-open picture out as `dst`. Raises on failure.

    The single place that decides what a thumbnail looks like, so a still
    and a frame grabbed out of a clip come out of the same encoder at the
    same size and the same quality, and a grid of both is one texture.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    # Written aside and renamed into place: thumb_for() checks exists() on
    # every render and would otherwise happily serve a half-written file.
    # os.replace is atomic within a filesystem.
    tmp = dst.with_name(dst.name + f".{os.getpid()}.part")
    try:
        # WebP does support alpha; flattening is a choice. ComfyUI writes
        # RGB, and a stray RGBA image would render as a hole against the
        # gallery's dark tile — drop the convert to keep transparency.
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.thumbnail((THUMB_LONG_EDGE, THUMB_LONG_EDGE), Image.LANCZOS)
        img.save(tmp, "WEBP", quality=THUMB_QUALITY, method=4)
        os.replace(tmp, dst)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_thumb(src: str) -> None:
    """Encode one still's thumbnail. Never raises — see _submit_thumb."""
    dst = thumb_path(src)
    if dst.exists():
        return
    with Image.open(src) as img:
        _encode_thumb(img, dst)


_FFMPEG: str | None = None
# Said once, not once per clip. A box without ffmpeg still generates video
# perfectly well — only the tile falls back — so this is a note about a
# missing nicety, and repeating it for every file would bury the log.
_FFMPEG_WARNED = False


def ffmpeg() -> str | None:
    """The ffmpeg binary, or None if there is not one on PATH.

    Looked up on use and only a *hit* is remembered, so a pod that grows
    an ffmpeg after this module was imported starts thumbnailing video
    without a restart. The miss costs one PATH scan per generated clip,
    which is nothing next to having generated the clip.
    """
    global _FFMPEG
    if _FFMPEG is None:
        _FFMPEG = shutil.which("ffmpeg")
    return _FFMPEG


def _first_frame(src: str) -> bytes:
    """The opening frame of a video, as PNG bytes. Raises if it cannot.

    Frame zero rather than a seek into the clip. The usual advice is to
    grab a second or two in, on the grounds that video often opens on
    black — but these clips do not: image-to-video starts on the picture
    that was handed to it, which is the most recognisable frame there is,
    and a seek past the end of a short one grabs nothing at all.

    Scaled by ffmpeg rather than by Pillow, so what crosses the pipe is a
    512px PNG and not a full-resolution one. `decrease` fits the frame
    inside the box and keeps its shape; `_encode_thumb` then leaves it
    alone, since `Image.thumbnail` only ever shrinks.
    """
    exe = ffmpeg()
    if exe is None:
        raise RuntimeError("no ffmpeg on PATH")
    fit = "scale=w=%d:h=%d:force_original_aspect_ratio=decrease" % (
        THUMB_LONG_EDGE, THUMB_LONG_EDGE)
    result = subprocess.run(
        [exe, "-v", "error", "-nostdin", "-ss", "0", "-i", src,
         "-frames:v", "1", "-an", "-vf", fit,
         "-f", "image2pipe", "-vcodec", "png", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=_FFMPEG_TIMEOUT,
    )
    if result.returncode != 0 or not result.stdout:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(detail or "ffmpeg produced no frame")
    return result.stdout


def _write_video_thumb(src: str) -> None:
    """Encode one clip's thumbnail from its opening frame."""
    dst = thumb_path(src)
    if dst.exists():
        return
    with Image.open(BytesIO(_first_frame(src))) as img:
        _encode_thumb(img, dst)


def _submit_thumb(src: str) -> None:
    """Queue a thumbnail for `src`, if it is something we can open."""
    global _FFMPEG_WARNED
    lowered = src.lower()
    if lowered.endswith(IMAGE_EXT):
        write = _write_thumb
    elif lowered.endswith(VIDEO_EXT):
        if ffmpeg() is None:
            if not _FFMPEG_WARNED:
                _FFMPEG_WARNED = True
                log.info("No ffmpeg on PATH — video tiles will show the "
                         "browser's own first frame instead of a thumbnail.")
            return
        write = _write_video_thumb
    else:
        return

    def task():
        try:
            write(src)
        except Exception as exc:
            # A thumbnail is a nicety. Failing to write one must never look
            # like a failed generation — the tile falls back, as it always
            # has, to something the browser can render itself.
            log.warning("Could not thumbnail %s: %s", src, exc)

    try:
        _THUMB_POOL.submit(task)
    except RuntimeError:            # pool shut down during interpreter exit
        pass
