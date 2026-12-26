"""Pic drop: upload pictures, and see only what was made from them.

A second, small page beside the app, on its own port (PORT, loopback
only) and its own Cloudflare quick tunnel. Admin licences only, and off
until asked for: an admin starts and stops it from the app's header
(ember/web/routes/picdrop.py), or EMBER_PICDROP=1 starts it at boot
(ember/web/serve.py). Either way it is off again after a restart unless
that variable says otherwise. See docs/features/pic-drop.md.

What it shows
-------------
Three things and nothing else:

1. pictures uploaded through it,
2. generated files whose recipe names one of those pictures — the
   outputs made from them (`recipes.keys_using`),
3. generated files liked (❤️) in the Gallery — the deliberate "show this
   one too" mark (`ember.web.likes`).

Every other file under OUTPUT_DIR answers 404 here, even to someone who
knows its path. The set is worked out again on every request, so a new
render from an uploaded picture, or a heart given or taken away in the
Gallery, shows up (or goes) at the page's next refresh.

Access
------
Every route sits under /<KEY>/, KEY being a fresh random token each time
Pic drop starts; anything else is a 404. The link carrying it is logged as
``>>> PIC DROP: …`` and written to LINK_FILE. A quick tunnel's address
changes on every start anyway, so a fresh key costs nothing.

Uploads
-------
Kept under ROOT/uploads, on the volume, and listed in INDEX with the name
`sources.keep` gave the picture. That same call is what puts it on the
app's Recent uploads strip (`sources.note_upload`), so an uploaded
picture can be picked on any image tab — and the recipe of whatever is
made from it then names it, which is how (2) above finds the output.
"""

import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.parse
from pathlib import Path

from ember.generation import recipes, sources
from ember.logs import log
from ember.settings import BASE_DIR, OUTPUT_DIR
from ember.web import likes

PORT = 7870
ROOT = BASE_DIR / "picdrop"
UPLOADS = ROOT / "uploads"
# {upload file name: its kept source name, or null when the app could not
# keep it (a video, or a format the image tabs do not take)}.
INDEX = ROOT / "index.json"
LINK_FILE = ROOT / "link.txt"
# Kept names of uploads deleted from the page, so what was made from them
# stays visible after the upload itself is gone. A JSON list.
RETIRED = ROOT / "retired.json"

# Replaced on every start(), so a stopped link stays dead when the next
# one opens. Read at request time, never captured.
KEY = secrets.token_urlsafe(18)

IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".heic", ".bmp"}
VIDEO = {".mp4", ".webm", ".mov", ".mkv"}
MAX_UPLOAD = 200 * 1024 * 1024

_LOCK = threading.Lock()


# ── uploads ───────────────────────────────────────────────────────────

def _read_index() -> dict:
    try:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_index(data: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_name(INDEX.name + ".%d.part" % os.getpid())
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, INDEX)


def _safe_name(name: str) -> str:
    """A unique, filesystem-safe name for an upload, keeping its extension."""
    stem, ext = os.path.splitext(os.path.basename(name))
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")[:80] or "pic"
    return "%s_%s_%s%s" % (time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(3),
                           stem, ext.lower())


def _keep(path: Path):
    """Hand one upload to the app's sources store and its Recent uploads
    strip; the kept name, or None when the app does not take the file."""
    if path.suffix.lower() not in IMAGE:
        return None
    try:
        from PIL import Image
        with Image.open(path) as image:
            fmt = image.format
    except Exception:                      # noqa: BLE001 — not a picture PIL reads
        return None
    name = sources.keep(path, fmt)
    if name:
        sources.note_upload(name)
    return name


def add_upload(path: Path) -> dict:
    """File an upload already written to `path` (under UPLOADS)."""
    kept = _keep(path)
    with _LOCK:
        data = _read_index()
        data[path.name] = kept
        _write_index(data)
    return {"name": path.name, "ember": bool(kept)}


def _read_retired() -> set:
    try:
        data = json.loads(RETIRED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {name for name in data if isinstance(name, str)} if isinstance(data, list) else set()


def remove_upload(name: str) -> bool:
    """Delete one upload: its file, its index entry, and its place on the
    Recent uploads strip. False when it is not one. Outputs made from it
    stay visible (RETIRED), and the app's kept copy stays for their
    recipes until the sources sweep removes it."""
    if not name or "/" in name or name.startswith("."):
        return False
    with _LOCK:
        data = _read_index()
        if name not in data:
            return False
        kept = data.pop(name)
        _write_index(data)
        if kept:
            retired = _read_retired() | {kept}
            tmp = RETIRED.with_name(RETIRED.name + ".%d.part" % os.getpid())
            tmp.write_text(json.dumps(sorted(retired)), encoding="utf-8")
            os.replace(tmp, RETIRED)
        still_listed = kept in data.values()
    (UPLOADS / name).unlink(missing_ok=True)
    if kept and not still_listed:
        sources.forget_upload(kept)
    return True


def adopt_loose_files() -> int:
    """Move files left directly in ROOT (the first, stand-alone Pic drop
    kept them there) into UPLOADS and index them. How many."""
    moved = 0
    if not ROOT.is_dir():
        return 0
    UPLOADS.mkdir(parents=True, exist_ok=True)
    for entry in sorted(ROOT.iterdir(), key=lambda p: p.stat().st_mtime):
        if not entry.is_file() or entry.suffix.lower() not in IMAGE | VIDEO:
            continue
        target = UPLOADS / entry.name
        if target.exists():
            continue
        shutil.move(str(entry), str(target))
        add_upload(target)
        moved += 1
    return moved


# ── what is visible ───────────────────────────────────────────────────

def _item(prefix: str, rel: str, path: Path, **extra) -> dict | None:
    ext = path.suffix.lower()
    if ext not in IMAGE | VIDEO:
        return None
    try:
        stat = path.stat()
    except OSError:
        return None
    folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return dict({
        "name": path.name, "rel": rel, "folder": folder,
        "url": "/%s/f/%s/%s" % (KEY, prefix, urllib.parse.quote(rel)),
        "kind": "video" if ext in VIDEO else "image",
        "size": stat.st_size, "mtime": stat.st_mtime,
    }, **extra)


def uploads() -> list[dict]:
    with _LOCK:
        names = list(_read_index())
    items = []
    for name in names:
        item = _item("uploads", name, UPLOADS / name)
        if item:
            items.append(item)
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items


def _output_path(key: str) -> Path | None:
    """The file a generated-file key names, if it is one this page may
    serve: under OUTPUT_DIR, in no dotted folder, and there."""
    if not key or key.startswith("/") or any(
            part in ("", ".", "..") or part.startswith(".") for part in key.split("/")):
        return None
    path = OUTPUT_DIR / key
    try:
        if OUTPUT_DIR.resolve() not in path.resolve().parents or not path.is_file():
            return None
    except OSError:
        return None
    return path


def visible_outputs() -> dict:
    """{key: why} for every generated file this page shows."""
    with _LOCK:
        kept = {name for name in _read_index().values() if name} | _read_retired()
    why = {key: "from your upload" for key in recipes.keys_using(kept)}
    for key in likes.liked_keys():
        why[key] = "liked" if key not in why else why[key] + " · liked"
    return why


def outputs() -> list[dict]:
    items = []
    for key, reason in visible_outputs().items():
        path = _output_path(key)
        item = path and _item("output", key, path, why=reason)
        if item:
            items.append(item)
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items


# ── the web app ───────────────────────────────────────────────────────

def create_app():
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

    from ember.picdrop.page import PAGE

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    not_found = HTTPException(404, "not found")

    def check(key: str) -> None:
        if not secrets.compare_digest(key, KEY):
            raise not_found

    def send(path: Path):
        return FileResponse(path, headers={"Cache-Control": "private, max-age=3600",
                                           "Referrer-Policy": "no-referrer"})

    @app.get("/{key}/")
    def page(key: str):
        check(key)
        return HTMLResponse(PAGE.replace("__KEY__", KEY),
                            headers={"Cache-Control": "no-store",
                                     "Referrer-Policy": "no-referrer"})

    @app.get("/{key}/api/list")
    def listing(key: str):
        check(key)
        return JSONResponse({"uploads": uploads(), "outputs": outputs()},
                            headers={"Cache-Control": "no-store"})

    @app.put("/{key}/upload")
    async def upload(key: str, request: Request, name: str = "pic"):
        """The raw file as the body: PUT /<key>/upload?name=photo.jpg"""
        check(key)
        if os.path.splitext(name)[1].lower() not in IMAGE | VIDEO:
            raise HTTPException(400, "Only pictures and videos (%s)."
                                % ", ".join(sorted(IMAGE | VIDEO)))
        UPLOADS.mkdir(parents=True, exist_ok=True)
        final = UPLOADS / _safe_name(name)
        part = final.with_name(final.name + ".part")
        size = 0
        try:
            with part.open("wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, "Over %d MB." % (MAX_UPLOAD // 2**20))
                    out.write(chunk)
            if not size:
                raise HTTPException(400, "Empty file.")
            os.replace(part, final)
        finally:
            part.unlink(missing_ok=True)
        filed = add_upload(final)
        return dict(filed, ok=True,
                    url="/%s/f/uploads/%s" % (KEY, urllib.parse.quote(final.name)))

    @app.delete("/{key}/upload/{name}")
    def delete_upload(key: str, name: str):
        check(key)
        if not remove_upload(name):
            raise not_found
        return {"ok": True}

    @app.get("/{key}/f/uploads/{name}")
    def upload_file(key: str, name: str):
        check(key)
        with _LOCK:
            known = name in _read_index()
        path = UPLOADS / name
        if not known or "/" in name or not path.is_file():
            raise not_found
        return send(path)

    @app.get("/{key}/f/output/{rel:path}")
    def output_file(key: str, rel: str):
        check(key)
        path = _output_path(rel)
        if path is None or rel not in visible_outputs():
            raise not_found
        return send(path)

    return app


# ── running it ────────────────────────────────────────────────────────

# The quick-tunnel opener (serve.start_tunnel), or None for a local-only
# app (serve --no-tunnel). Set once by serve() through configure().
_tunnel_opener = None
# The running instance, if any. _RUN serialises start and stop, which each
# take seconds (uvicorn coming up, cloudflared naming its URL).
_RUN = threading.Lock()
_state = {"server": None, "thread": None, "proc": None, "link": None,
          "started_at": None, "error": None}


def configure(start_tunnel=None) -> None:
    """Called by serve() once the app is up: how to open a tunnel."""
    global _tunnel_opener
    _tunnel_opener = start_tunnel


def status() -> dict:
    """What the header's Pic drop panel shows."""
    server = _state["server"]
    running = server is not None and not server.should_exit
    return {"running": running,
            "link": _state["link"] if running else None,
            "startedAt": _state["started_at"] if running else None,
            "error": _state["error"]}


def start() -> dict:
    """Start Pic drop if it is not running; its status. Never raises:
    a failure is reported in status()["error"] and leaves the app alone."""
    global KEY
    with _RUN:
        if status()["running"]:
            return status()
        _state["error"] = None
        try:
            import uvicorn

            moved = adopt_loose_files()
            if moved:
                log.info("Pic drop: filed %d earlier upload(s) under %s", moved, UPLOADS)
            KEY = secrets.token_urlsafe(18)
            server = uvicorn.Server(uvicorn.Config(
                create_app(), host="127.0.0.1", port=PORT,
                log_level="warning", access_log=False))
            thread = threading.Thread(target=server.run, name="picdrop", daemon=True)
            thread.start()
            deadline = time.time() + 15
            while not getattr(server, "started", False) and thread.is_alive() \
                    and time.time() < deadline:
                time.sleep(0.1)
            if not getattr(server, "started", False):
                server.should_exit = True
                raise RuntimeError("its server did not come up on port %d" % PORT)
        except Exception as exc:           # noqa: BLE001
            log.warning("Pic drop did not start: %s", exc)
            _state["error"] = "Pic drop did not start: %s" % exc
            return status()

        proc, url = None, "http://127.0.0.1:%d" % PORT
        if _tunnel_opener is not None:
            try:
                proc, url = _tunnel_opener(PORT)
            except Exception as exc:       # noqa: BLE001
                log.warning("Pic drop has no tunnel (%s) — it is on %s only", exc, url)
                _state["error"] = "No public link (%s) — it is on this pod only." % exc
        link = "%s/%s/" % (url.rstrip("/"), KEY)
        _state.update(server=server, thread=thread, proc=proc, link=link,
                      started_at=time.time())
        try:
            ROOT.mkdir(parents=True, exist_ok=True)
            LINK_FILE.write_text(link + "\n", encoding="utf-8")
            os.chmod(LINK_FILE, 0o600)
        except OSError:
            pass
        print(">>> PIC DROP: %s" % link, flush=True)
        return status()


def stop() -> dict:
    """Stop Pic drop: its server and its tunnel. Uploads, and everything
    the page showed, stay where they are; only the link goes away."""
    with _RUN:
        server, thread, proc = _state["server"], _state["thread"], _state["proc"]
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=10)
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:              # noqa: BLE001
                proc.kill()
        _state.update(server=None, thread=None, proc=None, link=None,
                      started_at=None, error=None)
        LINK_FILE.unlink(missing_ok=True)
        if server is not None:
            log.info("Pic drop stopped")
        return status()
