"""A reference video off the browser, checked and made ready for ComfyUI.

MiniMax R2V's node takes a reference video as frames at 24 fps, with no
way to be told another rate, and trims the picture to the clip's length
but not the sound. So the file is converted first: 24 fps, picture and
sound both cut to the clip's length, and scaled down (never up) to the
clip's pixel area, because every reference frame rides through every
sampling step and the node would otherwise take a large one at 768p.

The upload travels as bytes from submit to the worker (`RefVideo`), the
way a picture travels as a PIL image: a queued job must not depend on an
upload that is swept after a few hours, and bytes go when the job does.

ffmpeg and ffprobe are read off PATH, as the Gallery's thumbnails and
Stitch do. The Docker image has both; without them only a run that has a
video is refused.
"""

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

# The containers phones, browsers and editors write. A list and not
# "whatever ffmpeg opens": some of its formats are playlists, which name
# other files on this disk or on the network for it to read.
FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi"

PROBE_TIMEOUT = 30
CONVERT_TIMEOUT = 300
# Rendering uses the CPU too, so a conversion takes a share of it.
THREADS = 4


class VideoError(ValueError):
    """A video this app will not use. The message is for the user."""


@dataclass(frozen=True)
class RefVideo:
    """One uploaded video, as a handler gets it."""

    data: bytes

    def __repr__(self) -> str:
        return "<RefVideo %d bytes>" % len(self.data)


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise VideoError("A reference video needs %s, which is not installed "
                         "here. Remove the video to run without it." % name)
    return path


def _streams(path: Path) -> list:
    """ffprobe's streams for a file, or VideoError when it is no video."""
    try:
        result = subprocess.run(
            [_tool("ffprobe"), "-v", "error", "-format_whitelist", FORMATS,
             "-show_streams", "-of", "json", str(path)],
            stdin=subprocess.DEVNULL, capture_output=True,
            timeout=PROBE_TIMEOUT)
        streams = json.loads(result.stdout or b"{}").get("streams") or []
    except (subprocess.TimeoutExpired, ValueError):
        streams = []
    # A song's cover art is a video stream as far as ffprobe is concerned.
    if not any(s.get("codec_type") == "video"
               and not (s.get("disposition") or {}).get("attached_pic")
               for s in streams):
        raise VideoError("That file is not a video this app can read. "
                         "Use MP4, MOV, WebM, MKV or AVI.")
    return streams


def load(path: Path) -> RefVideo:
    """An uploaded file -> RefVideo, once ffprobe agrees it is a video."""
    _streams(path)
    return RefVideo(path.read_bytes())


def prepare(video: RefVideo, *, frames: int, fps: int, max_area: int,
            min_frames: int, sound: bool) -> tuple[bytes, bool]:
    """(MP4 bytes, whether it carries sound) for one clip.

    At most `frames` frames at `fps`, no more than about `max_area` pixels
    a frame, and the sound only when it is asked for and there is some.
    Raises VideoError when the video is shorter than `min_frames` or
    ffmpeg cannot convert it.
    """
    ffmpeg = _tool("ffmpeg")
    seconds = "%.6f" % (frames / fps)
    with tempfile.TemporaryDirectory(prefix="ember_refvideo_") as folder:
        source, out = Path(folder) / "source", Path(folder) / "out.mp4"
        source.write_bytes(video.data)
        has_sound = sound and any(s.get("codec_type") == "audio"
                                  for s in _streams(source))
        # iw and ih are the upright picture's: ffmpeg applies a phone's
        # rotation before the filters run. Even sides, for yuv420p.
        scale = "min(1,sqrt(%d/(iw*ih)))" % max_area
        command = [
            ffmpeg, "-v", "error", "-nostdin", "-y",
            "-format_whitelist", FORMATS, "-i", str(source),
            "-map", "0:V:0", *(["-map", "0:a:0"] if has_sound else []),
            "-vf", "fps=%d,scale=w='max(32,trunc(iw*%s/2)*2)'"
                   ":h='max(32,trunc(ih*%s/2)*2)',setsar=1"
                   % (fps, scale, scale),
            "-frames:v", str(frames), "-t", seconds,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
            "-pix_fmt", "yuv420p",
            *(["-c:a", "aac", "-b:a", "192k"] if has_sound else []),
            "-map_metadata", "-1", "-threads", str(THREADS), str(out),
        ]
        try:
            result = subprocess.run(command, stdin=subprocess.DEVNULL,
                                    capture_output=True,
                                    timeout=CONVERT_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise VideoError("Converting the reference video took too long. "
                             "Try a shorter or smaller one.")
        if result.returncode != 0 or not out.is_file():
            detail = result.stderr.decode("utf-8", "replace").strip()
            raise VideoError("The reference video could not be converted%s"
                             % (": " + detail.splitlines()[-1][:200]
                                if detail else "."))
        picture = next(s for s in _streams(out)
                       if s.get("codec_type") == "video")
        if int(picture.get("nb_frames") or 0) < min_frames:
            raise VideoError("The reference video is too short.")
        return out.read_bytes(), has_sound
