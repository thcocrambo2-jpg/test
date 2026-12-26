"""Stitch: join Gallery videos, in a chosen order, into one new video.

Hard cuts only, at most MAX_CLIPS clips, one stitch at a time. It runs
ffmpeg on the CPU in a thread of its own, so the GPU, ComfyUI and the
generation queue never see it and renders carry on while it works.

Two ways to join
----------------
**Copy.** When every clip has the same streams (codec, size, frame rate,
pixel format, and the same audio or none), ffmpeg's concat demuxer joins
them without re-encoding: seconds, and no loss. Clips from one model at
one setting are the usual case, and they match.

**Encode.** Anything else — MiniMax beside Wan, two sizes, sound on some
and not others — is re-encoded. Every clip is fitted inside the first
clip's frame (letterboxed, not stretched) at its frame rate, and a clip
with no sound gets silence for its length when any of the others has
some. A copy that ffmpeg refuses falls back to this too.

The result
----------
Written as OUTPUT_DIR/stitched/stitch_<when>.mp4. While it is being
written it has a dotted `.part` name, which the gallery index never lists
(see gallery_index), and it is renamed into place only when finished. It
is then handed to gallery_index.note_new, which lists and thumbnails it
like anything ComfyUI made.

No prompt or other tags are written (`-map_metadata -1`), in step with
ComfyUI's `--disable-metadata` (ember/comfy/server.py).
"""

import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from ember.logs import log
from ember.settings import OUTPUT_DIR
from ember.web import gallery_index

MAX_CLIPS = 30
MIN_CLIPS = 2
FOLDER = "stitched"

# CPU threads for an encode. Renders also use the CPU (decoding, saving,
# ComfyUI itself), so a stitch takes a share and not the machine.
ENCODE_THREADS = 2

_PROBE_TIMEOUT = 30

_LOCK = threading.Lock()
# The current or last stitch. Only one runs at a time.
_job: dict | None = None
_proc: subprocess.Popen | None = None


class StitchError(ValueError):
    """A request that cannot be stitched; its message is for the user."""


def _tool(name: str) -> str | None:
    return shutil.which(name)


# ── looking at the clips ──────────────────────────────────────────────

def probe(path: Path) -> dict:
    """What the copy decision and the encode need to know about a clip."""
    exe = _tool("ffprobe")
    if exe is None:
        raise RuntimeError("ffprobe is not installed")
    result = subprocess.run(
        [exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_PROBE_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip()
                           or "ffprobe could not read %s" % path.name)
    data = json.loads(result.stdout or b"{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise RuntimeError("%s has no video stream" % path.name)
    try:
        duration = float((data.get("format") or {}).get("duration")
                         or video.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": video.get("r_frame_rate") or "24/1",
        "video": (video.get("codec_name"), video.get("width"), video.get("height"),
                  video.get("r_frame_rate"), video.get("pix_fmt"), video.get("profile")),
        "audio": None if audio is None else (
            audio.get("codec_name"), audio.get("sample_rate"), audio.get("channels")),
        "duration": duration,
    }


def can_copy(infos: list[dict], paths: list[Path]) -> bool:
    """Whether the concat demuxer can join these without re-encoding."""
    first = infos[0]
    return (all(p.suffix.lower() == ".mp4" for p in paths)
            and all(i["video"] == first["video"] and i["audio"] == first["audio"]
                    for i in infos))


# ── the ffmpeg commands ───────────────────────────────────────────────

def _even(n: int) -> int:
    return max(2, n - n % 2)


def copy_command(list_file: Path, out: Path) -> list[str]:
    return [_tool("ffmpeg") or "ffmpeg", "-v", "error", "-nostdin", "-y",
            "-progress", "pipe:1", "-nostats",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-map", "0", "-c", "copy", "-map_metadata", "-1",
            "-fflags", "+bitexact", "-movflags", "+faststart",
            "-f", "mp4", str(out)]


def encode_command(paths: list[Path], infos: list[dict], out: Path) -> list[str]:
    width = _even(infos[0]["width"] or 1280)
    height = _even(infos[0]["height"] or 720)
    fps = infos[0]["fps"]
    sound = any(i["audio"] for i in infos)
    cmd = [_tool("ffmpeg") or "ffmpeg", "-v", "error", "-nostdin", "-y",
           "-progress", "pipe:1", "-nostats"]
    for path in paths:
        cmd += ["-i", str(path)]
    parts, links = [], []
    for n, info in enumerate(infos):
        parts.append(
            "[%d:v]scale=%d:%d:force_original_aspect_ratio=decrease,"
            "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=%s,format=yuv420p[v%d]"
            % (n, width, height, width, height, fps, n))
        links.append("[v%d]" % n)
        if sound:
            if info["audio"]:
                parts.append("[%d:a]aresample=48000,aformat=sample_fmts=fltp:"
                             "channel_layouts=stereo[a%d]" % (n, n))
            else:
                parts.append("anullsrc=r=48000:cl=stereo,atrim=duration=%.3f,"
                             "aformat=sample_fmts=fltp[a%d]"
                             % (max(info["duration"], 0.04), n))
            links.append("[a%d]" % n)
    parts.append("%sconcat=n=%d:v=1:a=%d[v]%s"
                 % ("".join(links), len(paths), 1 if sound else 0,
                    "[a]" if sound else ""))
    cmd += ["-filter_complex", ";".join(parts), "-map", "[v]"]
    if sound:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-threads", str(ENCODE_THREADS),
            "-map_metadata", "-1", "-fflags", "+bitexact",
            "-movflags", "+faststart", "-f", "mp4", str(out)]
    return cmd


# ── running one ───────────────────────────────────────────────────────

def _public(job: dict | None) -> dict:
    if job is None:
        return {"status": "idle"}
    return {k: job[k] for k in ("id", "status", "mode", "progress", "clips",
                                "output", "error", "startedAt", "finishedAt")}


def status() -> dict:
    with _LOCK:
        return _public(_job)


def _resolve(ids) -> list[Path]:
    if not isinstance(ids, list):
        raise StitchError("Send an `ids` array, in the order to join them.")
    if len(ids) < MIN_CLIPS:
        raise StitchError("Pick at least %d videos." % MIN_CLIPS)
    if len(ids) > MAX_CLIPS:
        raise StitchError("At most %d videos in one stitch." % MAX_CLIPS)
    paths = []
    for raw in ids:
        try:
            path = gallery_index.safe_path(str(raw))
        except (ValueError, OSError):
            raise StitchError("%s is not a generated file." % raw)
        if not path.name.lower().endswith(gallery_index.VIDEO_EXT):
            raise StitchError("%s is not a video." % path.name)
        if not path.is_file():
            raise StitchError("%s is not there any more." % path.name)
        if not gallery_index.settled(path):
            raise StitchError("%s is still being written." % path.name)
        paths.append(path)
    return paths


def start(ids) -> dict:
    """Start a stitch of `ids` (gallery path ids, in order); its status.

    Raises StitchError for a request that cannot run, and RuntimeError
    when one is already running or ffmpeg is missing."""
    global _job
    paths = _resolve(ids)
    if _tool("ffmpeg") is None or _tool("ffprobe") is None:
        raise RuntimeError("ffmpeg is not installed on this machine.")
    with _LOCK:
        if _job is not None and _job["status"] == "running":
            raise RuntimeError("A stitch is already running. Wait for it, or cancel it.")
        _job = {"id": uuid.uuid4().hex[:12], "status": "running", "mode": None,
                "progress": 0.0, "clips": len(paths), "output": None, "error": None,
                "startedAt": time.time(), "finishedAt": None, "cancel": False}
        job = _job
    threading.Thread(target=_run, args=(job, paths), name="stitch",
                     daemon=True).start()
    return _public(job)


def cancel() -> dict:
    with _LOCK:
        job, proc = _job, _proc
        if job is not None and job["status"] == "running":
            job["cancel"] = True
    if proc is not None and proc.poll() is None:
        proc.terminate()
    return status()


def _finish(job: dict, **changes) -> None:
    with _LOCK:
        job.update(changes, finishedAt=time.time())


def _ffmpeg(job: dict, cmd: list[str], total: float) -> tuple[int, str]:
    """Run one ffmpeg, following its -progress output; (returncode, stderr)."""
    global _proc
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors="replace")
    with _LOCK:
        _proc = proc
    err_lines: list[str] = []
    reader = threading.Thread(
        target=lambda: err_lines.extend(proc.stderr), daemon=True)
    reader.start()
    try:
        for line in proc.stdout:
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and total > 0 and value.isdigit():
                with _LOCK:
                    job["progress"] = min(0.99, int(value) / 1e6 / total)
        proc.wait()
    finally:
        reader.join(timeout=5)
        with _LOCK:
            _proc = None
    return proc.returncode, "".join(err_lines).strip()[-600:]


def _run(job: dict, paths: list[Path]) -> None:
    folder = Path(OUTPUT_DIR) / FOLDER
    stamp = time.strftime("%Y%m%d-%H%M%S")
    final = folder / ("stitch_%s_%s.mp4" % (stamp, job["id"][:4]))
    part = folder / (".%s.part" % final.name)
    list_file = folder / (".%s.txt" % final.name)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        infos = [probe(p) for p in paths]
        total = sum(i["duration"] for i in infos)
        tries = []
        if can_copy(infos, paths):
            list_file.write_text("".join(
                "file '%s'\n" % str(p).replace("'", "'\\''") for p in paths),
                encoding="utf-8")
            tries.append(("copy", copy_command(list_file, part)))
        tries.append(("encode", encode_command(paths, infos, part)))
        code, err = 1, ""
        for mode, cmd in tries:
            with _LOCK:
                job["mode"], job["progress"] = mode, 0.0
            code, err = _ffmpeg(job, cmd, total)
            if job["cancel"]:
                _finish(job, status="cancelled")
                return
            if code == 0 and part.is_file() and part.stat().st_size > 0:
                break
            log.warning("Stitch: %s failed (%s)%s", mode, code,
                        ", re-encoding instead" if mode == "copy" else "")
        if code != 0:
            _finish(job, status="failed", error=err or "ffmpeg failed (%s)" % code)
            return
        os.replace(part, final)
        gallery_index.note_new([final])
        key = gallery_index.key_for(final)
        log.info("Stitch: %d clip(s) → %s (%s)", len(paths), key, job["mode"])
        _finish(job, status="done", progress=1.0, output=key)
    except Exception as exc:                       # noqa: BLE001 — reported, not raised
        log.warning("Stitch failed: %s", exc)
        _finish(job, status="failed", error=str(exc))
    finally:
        part.unlink(missing_ok=True)
        list_file.unlink(missing_ok=True)
