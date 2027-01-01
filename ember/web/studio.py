"""🎬 Studio: cut Gallery videos together on a timeline and export one video.

A CapCut-style editor. The browser does the editing; this module keeps the
projects, tells the browser what it needs to know about each clip, and
hands an export to the renderer (ember/web/stitch.py).

Projects
--------
A project is a name and an ordered list of *pieces*. A piece is one Gallery
video and the part of it to keep, as {"id", "source", "start", "end"}:
`source` is the video's gallery key, `start` and `end` are seconds into it,
and `id` is the browser's own handle for the piece. The same video may be
used by any number of pieces, which is how a clip plays twice, or its end
comes back after another clip.

Each project is one JSON file, OUTPUT_DIR/.studio/projects/<id>.json,
written aside and renamed into place. The folder is dotted, so the gallery
index never lists it. The videos themselves are never touched: a project
only refers to them, and an export is a new file.

A piece whose video has since been deleted stays in the project, marked
missing when the project is read, so nothing the user cut is lost without
them seeing it. An export refuses while any piece is missing.

Saves are last-write-wins. One person edits one project at a time; two
devices on the same project would each overwrite the other's autosave.

Exports
-------
Rendered into OUTPUT_DIR/studio/<project name>_<when>_<id>.mp4, one at a
time (the renderer's rule), and listed in the Gallery like anything else.
OUTPUT_DIR/.studio/exports.json maps each exported file back to its
project, so the Gallery can offer "Open in Studio" on it.

Filmstrips
----------
The timeline draws each piece as a row of frames. strip() makes one image
per video: FRAMES frames from evenly spaced points, side by side, each
STRIP_HEIGHT pixels high, cached in OUTPUT_DIR/.studio/strips/. A
generated video never changes under its name, so the strip never goes
stale.
"""

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import uuid
from fractions import Fraction
from pathlib import Path

from ember.logs import log
from ember.settings import OUTPUT_DIR
from ember.web import gallery_index, stitch

ROOT = Path(OUTPUT_DIR) / ".studio"
PROJECTS = ROOT / "projects"
STRIPS = ROOT / "strips"
EXPORTS = ROOT / "exports.json"
FOLDER = "studio"

MAX_PIECES = 200
MAX_PROJECTS = 500
MAX_NAME = 80
MIN_LENGTH = stitch.MIN_LENGTH

FRAMES = 12
STRIP_HEIGHT = 72
# Strips are made on request, one ffmpeg each. Two at a time keeps a long
# timeline opening quickly without handing the CPU to it.
_STRIP_SLOTS = threading.BoundedSemaphore(2)
_STRIP_TIMEOUT = 60

_ID = re.compile(r"^[0-9a-f]{12}$")
_PIECE_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

_LOCK = threading.Lock()
# (path, mtime_ns, size) → probe. A video never changes under its name, so
# this only grows by one entry per video ever looked at.
_PROBES: dict[tuple, dict] = {}
_EXPORTS: dict[str, str] | None = None


class StudioError(ValueError):
    """A request Studio cannot carry out; its message is for the user."""


class NotFound(LookupError):
    """No project by that id."""


# ── projects ──────────────────────────────────────────────────────────

def _path(project_id: str) -> Path:
    if not isinstance(project_id, str) or not _ID.match(project_id):
        raise NotFound(project_id)
    return PROJECTS / ("%s.json" % project_id)


def _write_json(target: Path, data) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(".%s.%s.tmp" % (target.name, uuid.uuid4().hex[:6]))
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, target)


def _read(project_id: str) -> dict:
    target = _path(project_id)
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise NotFound(project_id)
    except (OSError, ValueError) as exc:
        log.warning("Studio: could not read project %s: %s", project_id, exc)
        raise NotFound(project_id)


def _number(value, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise StudioError("A piece's %s must be a number of seconds." % what)
    if value < 0 or value > 24 * 3600:
        raise StudioError("A piece's %s is out of range." % what)
    return round(float(value), 3)


def _name(raw) -> str:
    name = " ".join(str(raw or "").split())[:MAX_NAME]
    return name or "Untitled"


def _pieces(raw) -> list[dict]:
    """The pieces out of a request, checked. Sources are not resolved
    here: a project may hold a piece whose video has gone (see above)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise StudioError("Send `clips` as a list.")
    if len(raw) > MAX_PIECES:
        raise StudioError("At most %d pieces in one project." % MAX_PIECES)
    pieces, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise StudioError("A piece is {id, source, start, end}.")
        piece_id = str(item.get("id") or "")
        if not _PIECE_ID.match(piece_id) or piece_id in seen:
            piece_id = uuid.uuid4().hex[:10]
        seen.add(piece_id)
        source = item.get("source")
        if not isinstance(source, str) or not source or len(source) > 500:
            raise StudioError("A piece needs the video it comes from.")
        start = _number(item.get("start", 0), "start")
        end = _number(item.get("end"), "end")
        if end - start < MIN_LENGTH:
            raise StudioError("A piece must be at least %.1f s long." % MIN_LENGTH)
        pieces.append({"id": piece_id, "source": source, "start": start, "end": end})
    return pieces


def _cover(key: str | None) -> str | None:
    """A thumbnail URL for a project's first video, when there is one."""
    from urllib.parse import quote
    from ember.web.routes.common import PREFIX

    if not key:
        return None
    try:
        path = gallery_index.safe_path(key)
    except (ValueError, OSError):
        return None
    if not gallery_index.has_thumb(path):
        return None
    return "%s/thumbs/%s" % (PREFIX, quote(key))


def _summary(project: dict) -> dict:
    clips = project.get("clips") or []
    return {
        "id": project["id"],
        "name": project.get("name") or "Untitled",
        "createdAt": project.get("createdAt"),
        "updatedAt": project.get("updatedAt"),
        "clipCount": len(clips),
        "duration": round(sum(c["end"] - c["start"] for c in clips), 3),
        "cover": clips[0]["source"] if clips else None,
        "coverUrl": _cover(clips[0]["source"] if clips else None),
        "lastExport": project.get("lastExport"),
    }


def list_projects() -> list[dict]:
    """Every project, most recently changed first."""
    out = []
    try:
        files = list(PROJECTS.glob("*.json"))
    except OSError:
        files = []
    for target in files:
        if not _ID.match(target.stem):
            continue
        try:
            out.append(_summary(_read(target.stem)))
        except (NotFound, KeyError, TypeError):
            continue
    out.sort(key=lambda p: p.get("updatedAt") or 0, reverse=True)
    return out


def create(name=None, clips=None) -> dict:
    with _LOCK:
        try:
            count = sum(1 for _ in PROJECTS.glob("*.json"))
        except OSError:
            count = 0
        if count >= MAX_PROJECTS:
            raise StudioError("There are %d projects already. Delete some first."
                              % MAX_PROJECTS)
        now = time.time()
        project = {"id": uuid.uuid4().hex[:12], "name": _name(name),
                   "createdAt": now, "updatedAt": now,
                   "clips": _pieces(clips), "lastExport": None}
        _write_json(_path(project["id"]), project)
    log.info("Studio: new project %s (%s)", project["id"], project["name"])
    return project


def get(project_id: str) -> dict:
    return _read(project_id)


def save(project_id: str, body: dict) -> dict:
    """Replace a project's name and pieces. Either may be left out."""
    if not isinstance(body, dict):
        raise StudioError("Send the project as an object.")
    with _LOCK:
        project = _read(project_id)
        if "name" in body:
            project["name"] = _name(body.get("name"))
        if "clips" in body:
            project["clips"] = _pieces(body.get("clips"))
        project["updatedAt"] = time.time()
        _write_json(_path(project_id), project)
    return project


def delete(project_id: str) -> None:
    """Delete a project. Its exported videos stay in the Gallery."""
    target = _path(project_id)
    with _LOCK:
        try:
            target.unlink()
        except FileNotFoundError:
            raise NotFound(project_id)
        exports = _exports()
        for key in [k for k, v in exports.items() if v == project_id]:
            del exports[key]
        _write_json(EXPORTS, exports)
    log.info("Studio: deleted project %s", project_id)


# ── what the browser needs to know about a clip ───────────────────────

def _fps(rate) -> float:
    try:
        value = float(Fraction(str(rate)))
    except (ValueError, ZeroDivisionError):
        return 30.0
    return value if 1 <= value <= 240 else 30.0


def _probe(path: Path) -> dict:
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _LOCK:
        cached = _PROBES.get(key)
    if cached is not None:
        return cached
    info = stitch.probe(path)
    with _LOCK:
        _PROBES[key] = info
    return info


def _video(source) -> Path:
    """A piece's source as a finished video inside the output tree."""
    try:
        path = gallery_index.safe_path(str(source))
    except (ValueError, OSError):
        raise StudioError("%s is not a generated file." % source)
    if not path.name.lower().endswith(gallery_index.VIDEO_EXT):
        raise StudioError("%s is not a video." % path.name)
    if not path.is_file():
        raise StudioError("%s is not there any more." % path.name)
    if not gallery_index.settled(path):
        raise StudioError("%s is still being written." % path.name)
    return path


def sources(ids) -> dict[str, dict]:
    """{gallery key: what the timeline needs about that video}.

    `missing` is set, and nothing else is known, for a video that has been
    deleted, is not a video, or could not be read.
    """
    from ember.web.routes.common import _media   # the Gallery's own shape

    if not isinstance(ids, list):
        raise StudioError("Send `ids` as a list.")
    out = {}
    for raw in ids[:MAX_PIECES]:
        key = str(raw)
        if key in out:
            continue
        try:
            path = _video(key)
            info = _probe(path)
        except (StudioError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            out[key] = {"id": key, "missing": True, "error": str(exc)}
            continue
        media = _media(path)
        out[key] = {
            "id": key,
            "missing": False,
            "url": media["url"],
            "thumbUrl": media.get("thumbUrl"),
            "stripUrl": media["url"].replace("/media/", "/studio/strip/", 1),
            "prompt": media.get("prompt"),
            "duration": round(info["duration"], 3),
            "width": info["width"],
            "height": info["height"],
            "fps": round(_fps(info["fps"]), 3),
            "audio": info["audio"] is not None,
            "frames": FRAMES,
        }
    return out


def strip(source) -> Path:
    """The filmstrip image for one video, made the first time it is asked
    for. Raises StudioError when it cannot be made."""
    path = _video(source)
    name = hashlib.sha1(gallery_index.key_for(path).encode("utf-8")).hexdigest()[:20]
    target = STRIPS / ("%s.jpg" % name)
    if target.is_file() and target.stat().st_mtime >= path.stat().st_mtime:
        return target
    exe = stitch._tool("ffmpeg")
    if exe is None:
        raise StudioError("ffmpeg is not installed on this machine.")
    try:
        duration = _probe(path)["duration"]
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        raise StudioError(str(exc))
    cmd = [exe, "-v", "error", "-nostdin", "-y"]
    for n in range(FRAMES):
        cmd += ["-ss", "%.3f" % max(0.0, (n + 0.5) * duration / FRAMES), "-i", str(path)]
    scale = ";".join("[%d:v]scale=-2:%d,setsar=1,trim=end_frame=1[f%d]"
                     % (n, STRIP_HEIGHT, n) for n in range(FRAMES))
    graph = "%s;%shstack=inputs=%d[out]" % (
        scale, "".join("[f%d]" % n for n in range(FRAMES)), FRAMES)
    STRIPS.mkdir(parents=True, exist_ok=True)
    part = target.with_name(".%s.%s.jpg" % (target.stem, uuid.uuid4().hex[:6]))
    cmd += ["-filter_complex", graph, "-map", "[out]", "-frames:v", "1",
            "-q:v", "5", str(part)]
    with _STRIP_SLOTS:
        try:
            result = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, timeout=_STRIP_TIMEOUT)
        except subprocess.TimeoutExpired:
            part.unlink(missing_ok=True)
            raise StudioError("Making the filmstrip took too long.")
    if result.returncode != 0 or not part.is_file():
        part.unlink(missing_ok=True)
        raise StudioError(result.stderr.decode("utf-8", "replace").strip()[-300:]
                          or "ffmpeg could not make a filmstrip")
    os.replace(part, target)
    return target


# ── export ────────────────────────────────────────────────────────────

def _exports() -> dict[str, str]:
    """The exported file → project map. Caller holds _LOCK."""
    global _EXPORTS
    if _EXPORTS is None:
        try:
            data = json.loads(EXPORTS.read_text(encoding="utf-8"))
            _EXPORTS = {str(k): str(v) for k, v in data.items()} \
                if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _EXPORTS = {}
    return _EXPORTS


def project_of(key: str | None) -> str | None:
    """The project an exported file came from, if it still exists."""
    if not key:
        return None
    with _LOCK:
        project_id = _exports().get(key)
    if project_id is None or not _path(project_id).is_file():
        return None
    return project_id


def forget(key: str | None) -> None:
    """Called when a Gallery file is deleted."""
    if not key:
        return
    with _LOCK:
        exports = _exports()
        if exports.pop(key, None) is not None:
            _write_json(EXPORTS, exports)


def _stem(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:40]
    return slug or "studio"


def export(project_id: str) -> dict:
    """Start rendering a project; the render's status.

    Raises StudioError for a project that cannot be rendered, and
    RuntimeError while another export runs or without ffmpeg."""
    project = _read(project_id)
    clips = project.get("clips") or []
    if not clips:
        raise StudioError("Add a clip to the timeline first.")
    paths, cuts = [], []
    for n, piece in enumerate(clips, 1):
        try:
            path = _video(piece["source"])
        except StudioError as exc:
            raise StudioError("Piece %d: %s" % (n, exc))
        paths.append(path)
        cuts.append((float(piece["start"]), float(piece["end"])))

    def done(key: str) -> None:
        with _LOCK:
            exports = _exports()
            exports[key] = project_id
            _write_json(EXPORTS, exports)
            try:
                current = _read(project_id)
            except NotFound:
                return
            current["lastExport"] = key
            _write_json(_path(project_id), current)

    log.info("Studio: exporting %s (%d piece(s))", project_id, len(paths))
    return stitch.render(paths, cuts, folder=FOLDER,
                         stem=_stem(project.get("name") or ""),
                         project=project_id, on_done=done)


def status() -> dict:
    return stitch.status()


def cancel() -> dict:
    return stitch.cancel()
