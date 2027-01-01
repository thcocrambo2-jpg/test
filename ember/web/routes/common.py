"""What the route modules in this package share.

Auth and the licence gate, the upload resolvers, and the two translations
between what the rest of the app holds and what the browser is sent: one
generated file as the UI's MediaItem, and the job queue as JSON.

Nothing here registers a route. Each sibling module does that for its own
area, and `ember.web.api` calls them in turn.
"""

import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException, Request
from PIL import Image

from ember import features
from ember import guest
from ember.web import gallery_index
from ember.web import guestlink
from ember.web import likes
from ember.web import studio
from ember.generation import queue as jobqueue
from ember.generation import recipes
from ember.generation import ref_video
from ember.generation import sources
from ember.web import tabschema
from ember.settings import GUEST_LINK, TEMP_DIR, UI_KEY, UI_REQUIRE_TOKEN

PREFIX = "/api/v1"

# The cookie the SPA trades the fragment token for. HttpOnly so no script
# on the page can read it back out, SameSite=Lax so another site cannot
# make the browser spend it, Secure because the tunnel is HTTPS. Named
# without "session" because it is not one — there is no server-side
# session, only this process's token.
COOKIE = "ember_key"

# The name browsers are already holding. A cookie outlives a restart, so
# anyone who signed in before this build is still presenting this one, and
# accepting it is what keeps them signed in. Only COOKIE above is ever
# written, so each browser stops presenting it after its next exchange.
LEGACY_COOKIE = "krea2_key"

# The guest link's own (ember/web/guestlink.py). A different name because
# browsers keep one cookie jar per host whatever the port, and neither key
# is any use on the other link.
GUEST_COOKIE = "ember_guest_key"

# The same token, presented as a header instead of a cookie. Nothing in
# this repo sends either name — the browser uses the cookie — so both are
# here for an external client that holds the token itself.
KEY_HEADERS = ("x-ember-key", "x-krea2-key")

# On by default: whoever has the URL can use the app, and nothing has to
# be pasted or kept. The token below is still generated and still works —
# it is simply not demanded, so a link that lost its fragment (a chat app
# that ate it, a copy-paste, a bookmark) still opens.
#
# Set EMBER_UI_REQUIRE_TOKEN=1 to put the gate back. Worth doing wherever
# the URL travels further than the people meant to use it: the tunnel
# hostname is the only thing standing between a stranger and this app's
# GPU while the gate is down.
#
# EMBER_GUEST_LINK closes it too: with a second person about, an owner's
# link that asks for nothing would show them everything.
ALLOW_ANON = not UI_REQUIRE_TOKEN and not GUEST_LINK

# The app is served over a public tunnel URL, so the link cannot be the
# access control. This per-process token is printed in the URL
# **fragment**, and the SPA exchanges it for the HttpOnly cookie above and
# strips it with `history.replaceState`.
#
# The fragment is the point. Fragments are never sent to servers, so the
# token stays out of Cloudflare's logs, out of every proxy in between and
# out of `Referer` headers. A query parameter would be in all three.
#
# EMBER_UI_KEY fixes it, for scripts that have to hold it across restarts.
TOKEN = UI_KEY or secrets.token_urlsafe(32)

# Uploads land here and are read once, at submit. Under TEMP_DIR because
# that is already the ephemeral tree ember/comfy/server.py and the tunnel
# binary use.
UPLOADS = TEMP_DIR / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)

# Beside an upload the browser says was the user's own file — dropped,
# pasted, chosen from disk or picked off the Recent uploads strip — rather
# than a gallery picture or a library pose. Read by `_keep_one`, so
# the kept copy goes on the Recent uploads list (sources.py). Never an id
# itself: `_upload_path` takes only alphanumeric ids, and this has a dot.
OWN_SUFFIX = ".own"

# Beside an upload that came in on the guest link. A guest can only submit
# an id that has one.
GUEST_SUFFIX = ".guest"


# ─────────────────────────────────────────────────────────────── auth

def _is_https(request: Request) -> bool:
    """Is this connection actually TLS, directly or behind the tunnel?

    Decides only whether the auth cookie is marked Secure. Marking it so
    over plain http would make the browser drop it silently, which reads
    as "the login does not work" on a developer machine; not marking it
    over https would let it travel in the clear on the day somebody
    reaches the pod on port 80.
    """
    if request.url.scheme == "https":
        return True
    return request.headers.get("x-forwarded-proto", "").lower() == "https"


def _authorised(request: Request) -> bool:
    """Does this request carry the process token?

    Three ways in, and the order is deliberate. The cookie is the ordinary
    one. The header is for a client that would rather hold the token
    itself than have a browser hold it. The query parameter is accepted
    **only** on the exchange route below, never here.
    """
    if guest.active():
        # Never anonymous, and never the owner's key: the two links do not
        # open each other.
        return any(_is_guest_key(value) for value in
                   [request.cookies.get(GUEST_COOKIE)]
                   + [request.headers.get(name) for name in KEY_HEADERS])
    if ALLOW_ANON:
        return True
    for name in (COOKIE, LEGACY_COOKIE):
        cookie = request.cookies.get(name)
        if cookie and secrets.compare_digest(cookie, TOKEN):
            return True
    for name in KEY_HEADERS:
        header = request.headers.get(name, "")
        if header and secrets.compare_digest(header, TOKEN):
            return True
    return False


def _is_guest_key(value) -> bool:
    """Whether `value` is the open guest link's key. Nothing is while it is
    closed."""
    return bool(value and guestlink.KEY
                and secrets.compare_digest(value.encode(), guestlink.KEY.encode()))


def require_auth(request: Request) -> None:
    if not _authorised(request):
        raise HTTPException(401, "This link is missing its access key.")


def require_feature(key):
    """A dependency that answers 403 unless the licence grants `key`.

    Layer one of four. Attached by `_mount_tabs()` to every per-tab route
    at registration time, which is the only place per-tab routes are
    created — see the module docstring on why not drawing a tab is not by
    itself a gate.
    """
    def check() -> None:
        if not features.enabled(key):
            raise HTTPException(
                403, "%s is not part of this licence." % features.label_for(key)
            )
    return check


# ─────────────────────────────────────────────────────── upload ids

def _upload_path(upload_id: str) -> Path:
    """An upload id -> its file, or a 400.

    The id is generated here and is a bare hex string, so anything with a
    separator or a dot in it did not come from this server. Checked rather
    than sanitised: there is no legitimate upload id that needs cleaning
    up, and a check that rejects is easier to be sure of than one that
    repairs.
    """
    if not upload_id or not upload_id.isalnum():
        raise HTTPException(400, "That is not an upload id.")
    path = UPLOADS / upload_id
    if not path.is_file() or (
            guest.active()
            and not (UPLOADS / (upload_id + GUEST_SUFFIX)).exists()):
        raise HTTPException(
            400, "That upload has expired — choose the file again."
        )
    return path


def _pil(upload_id: str) -> Image.Image:
    """An upload id -> a PIL image, which is what the handlers take.

    Loaded eagerly (`.load()`), because the file behind it is temporary
    and the handler runs later, on a worker thread, after the request that
    supplied it is long gone.
    """
    with Image.open(_upload_path(upload_id)) as image:
        image.load()
        return image.convert("RGBA") if image.mode == "P" else image.copy()


def _resolve_uploads(schema, raw: dict) -> dict:
    """Turn every upload reference in a submitted bag into what it means.

    Done here, on the request thread, rather than in the worker: the
    values a job runs on are frozen the moment it is queued (jobqueue.Job)
    and that is the behaviour a queue has to have — changing a control, or
    closing the page, after pressing Generate must not reach a job already
    in the line.

    Only `image`, `images` and `video` fields need it; each picture's
    upload id becomes a PIL image, and a video's a RefVideo. An `images`
    field sends a list of ids and gets a list of images back, in the same
    order. Its count is checked here as well as by
    Field.coerce, so a list longer than the field takes is refused before
    a single file is opened.
    """
    values = dict(raw)
    for field in schema.named():
        value = values.get(field.name)
        if field.kind == "image":
            values[field.name] = _pil(value) if value else None
        elif field.kind == "images":
            values[field.name] = _pils(field, value)
        elif field.kind == "video":
            values[field.name] = _video(field, value)
    return values


def _video(field, value):
    """A `video` field's upload id -> a RefVideo, or None for no video.

    Raises tabschema.Invalid (422) for a file that is not a video.
    """
    if not value:
        return None
    if not isinstance(value, str):
        raise tabschema.Invalid(field.name, "expected an upload id")
    try:
        return ref_video.load(_upload_path(value))
    except ref_video.VideoError as exc:
        raise tabschema.Invalid(field.name, str(exc))


def _pils(field, value) -> list:
    """An `images` field's upload ids -> PIL images, in the order sent.

    Raises tabschema.Invalid, which the routes answer with 422 and the
    field's name: a list that is not a list of ids, one more picture than
    the field takes, or a file that is not a picture at all.
    """
    if not value:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise tabschema.Invalid(field.name, "expected a list of upload ids")
    if field.hi is not None and len(value) > int(field.hi):
        raise tabschema.Invalid(field.name, "at most %d images" % int(field.hi))
    images = []
    for number, upload_id in enumerate(value, start=1):
        try:
            images.append(_pil(upload_id))
        except (OSError, SyntaxError, ValueError):
            # Image.open's UnidentifiedImageError is an OSError. The browser
            # skips anything that is not a picture before it uploads, so this
            # is a client that did not.
            raise tabschema.Invalid(
                field.name, "image %d is not a picture this app can read" % number)
    return images


def _keep_sources(schema, raw: dict) -> dict:
    """{field name: kept source name} for every image a submission carries.

    What lets "Load these settings" put the picture back: the upload is
    temporary, so each one is copied into the source store (sources.py)
    and the recipe records the copy's name in that field's slot. Called
    after `_resolve_uploads`, which has already refused an id that is not
    there. A field whose image could not be kept is simply absent, and its
    recipe row stays None, which is what every recipe held before. An
    `images` field's entry is the list of its kept names, in order.
    """
    kept = {}
    for field in schema.named():
        value = raw.get(field.name)
        if field.kind == "image" and value:
            name = _keep_one(value)
            if name:
                kept[field.name] = name
        elif field.kind == "images" and value:
            # The names in order. One that could not be kept is left out,
            # so a recipe hands back the rest, renumbered.
            names = [name for name in map(_keep_one, value) if name]
            if names:
                kept[field.name] = names
    return kept


def _keep_one(upload_id: str) -> str | None:
    """Copy one upload into the source store; its kept name, or None."""
    path = _upload_path(upload_id)
    try:
        with Image.open(path) as image:
            fmt = image.format
    except Exception:                            # noqa: BLE001
        return None
    name = sources.keep(path, fmt)
    own = (UPLOADS / (upload_id + OWN_SUFFIX)).exists()
    if name and guest.active():
        sources.note_guest(name, own)
    if name and own:
        sources.note_upload(name)
    return name


def _source_url(name: str) -> str:
    """Where the browser fetches a kept source image back from."""
    return "%s/sources/%s" % (PREFIX, quote(name))


# ─────────────────────────────────────────────────────────── media

def _media(path, recipe=None) -> dict:
    """One generated file, as the UI's MediaItem.

    `id` and `path` are both the OUTPUT_DIR-relative posix key. The
    absolute path is deliberately not here: it names this pod's
    filesystem, and there is no version of the browser knowing
    /workspace/ember/output/... that is worth the leak.
    """
    key = gallery_index.key_for(path) or Path(path).name
    quoted = quote(key)
    is_video = key.lower().endswith(gallery_index.VIDEO_EXT)
    row = {
        "id": key,
        "path": key,
        "url": "%s/media/%s" % (PREFIX, quoted),
        "kind": "video" if is_video else "image",
        # A placeholder ratio for video, so a grid of tiles does not
        # collapse to nothing while the browser loads metadata. Replaced
        # below by the thumbnail's own shape when there is one — reading
        # the real dimensions still needs a container parse, and the
        # thumbnail already answers the only question the grid asks.
        "width": 16 if is_video else 0,
        "height": 9 if is_video else 0,
        "createdAt": "",
        "liked": likes.is_liked(key),
    }
    if is_video:
        # Made by a Studio export: the project it came from, so the
        # Gallery can offer to open it again.
        project = studio.project_of(key)
        if project:
            row["studio"] = project
    try:
        stat = Path(path).stat()
        row["createdAt"] = time.strftime(
            "%Y-%m-%dT%H:%M:%S", time.localtime(stat.st_mtime))
    except OSError:
        pass
    # Only when there is really a thumbnail on disk. /thumbs falls back to
    # the original for anything gallery_index never encoded — anything from
    # before the module existed, or a clip on a pod with no ffmpeg — and a
    # caller told "here is a thumbnail" fetches it, so the fallback would
    # hand the same multi-megabyte file down a second time, under a second
    # cache key, to be shown at 512px. Absent is the honest answer, and
    # `thumbUrl?` on the TypeScript side has always said it was one of the
    # possible ones.
    has_thumb = gallery_index.has_thumb(path)
    if has_thumb:
        row["thumbUrl"] = "%s/thumbs/%s" % (PREFIX, quoted)
    # Header-only: PIL does not decode pixels until you ask it to, so a
    # page of two dozen costs two dozen small reads.
    #
    # A still is measured from the original, because that is both its true
    # size and the shape the grid wants. A clip cannot be — the container
    # is not a picture — so it is measured from its thumbnail instead,
    # which was fitted inside a 512px box without being reshaped and so
    # carries the clip's aspect ratio even though it does not carry its
    # dimensions. The grid asks only about shape; the lightbox, which asks
    # about size, does not print these for video.
    if not is_video or has_thumb:
        try:
            measure = gallery_index.thumb_path(path) if is_video else path
            with Image.open(measure) as image:
                row["width"], row["height"] = image.size
        except Exception:                        # noqa: BLE001
            pass
    if recipe is None:
        recipe = recipes.for_path(path)
    if recipe:
        row["seed"] = recipe.get("seed")
        row["tab"] = recipe.get("tab")
        row["tabLabel"] = recipe.get("tab_label")
        row["prompt"] = _recipe_prompt(recipe)
    return row


def _recipe_prompt(recipe) -> str:
    """The prompt out of a stored recipe, for the gallery caption.

    Taken by position from the tab's schema rather than by searching the
    rows for something long: `prompt_field` names it, and the recipe's
    fields are in submission order, so the two line up exactly.
    """
    schema = tabschema.BY_KEY.get(str(recipe.get("tab")))
    if schema is None:
        return ""
    names = [f.name for f in schema.named()]
    try:
        index = names.index(schema.prompt_field)
    except ValueError:
        return ""
    rows = recipe.get("fields") or []
    if index >= len(rows):
        return ""
    row = rows[index]
    value = row[1] if isinstance(row, (list, tuple)) and len(row) > 1 else None
    return value if isinstance(value, str) else ""


def _media_list(paths) -> list:
    return [_media(path) for path in paths]


def _display_json(schema, result) -> dict:
    """One job's latest yield, with paths turned into media rows.

    The keys are the tab's own result_keys, so the video tab's "videos"
    and "latest" arrive under those names rather than as positions 0 and
    1 — which is the whole reason jobqueue stopped carrying an int.
    """
    if not result:
        return {}
    row = {}
    for key, value in result.items():
        if key in ("images", "videos") and isinstance(value, list):
            row[key] = _media_list(value)
        elif key == "latest" and value:
            row[key] = _media(value)
        else:
            row[key] = value
    return row


# ─────────────────────────────────────────────────────────── the queue

# "step 3/8" inside a handler's status line. The handlers build that text
# in _run_jobs / _run_wan_jobs, so the format is this app's own and not a
# guess about somebody else's output.
_STEP = re.compile(r"step (\d+)\s*/\s*(\d+)")


def _progress_pair(text: str):
    """(step, total) out of a status line, or None.

    A bridge, and worth naming as one. `ember.comfy.client` already
    yields `{"type": "progress", "step", "total"}` as structured data;
    `_run_jobs` formats it into a sentence and the queue records the
    sentence. Reading it back out here is a regex over text this
    repository writes, which is safe but is not where this wants to end
    up.

    The structural version is to carry step/total on the Job alongside
    the line, which is also what a live latent preview would ride on.
    Until then, one regex in one place beats a determinate progress bar
    that nobody can have.
    """
    found = _STEP.search(text or "")
    if not found:
        return None
    step, total = int(found.group(1)), int(found.group(2))
    return {"step": step, "total": total} if total else None


def _failure(status: str, text: str):
    """The error out of a job, or None.

    Not simply `status == FAILED`. A handler that refuses a run — no
    model downloaded, nothing painted, ComfyUI not up — yields a line
    beginning with a cross and then *returns normally*, so the job
    finishes DONE carrying a message that is plainly a failure. jobqueue
    is right not to call that a crash; the UI would be wrong to render it
    as a success. FAILED itself is the narrower case: the handler raised.

    The cross is the whole convention and it is used consistently across
    all fifteen handlers, so matching on it is matching on a rule this app
    already keeps rather than on a coincidence.
    """
    line = (text or "").strip()
    if status == jobqueue.FAILED:
        return line or "The handler raised."
    return line if line.startswith("❌") else None


def _queue_json() -> dict:
    revision, rows, waiting, running = jobqueue.snapshot()
    held = sum(1 for row in rows if row.held)
    return {
        "revision": revision,
        "waiting": waiting,
        "running": running,
        # Frozen exactly while a job is held -- see queue "Freezing".
        # `waiting` still counts held jobs.
        "held": held,
        "frozen": held > 0,
        "jobs": [{
            "id": row.id, "lane": row.lane, "tab": row.tab,
            "tabLabel": row.tab_label, "title": row.title,
            "status": row.status, "progress": row.progress,
            "step": _progress_pair(row.progress),
            "error": _failure(row.status, row.progress),
            "submitted": row.submitted, "place": row.place,
            "revision": row.revision,
            "held": row.held,
            # Queued on the guest link; the owner's drawer says so.
            "guest": row.guest,
            # Whether whoever is asking may stop it, and reorder it. The
            # queue module refuses regardless; this is what the UI draws.
            "canCancel": row.guest or not guest.active(),
            "canMove": not guest.active(),
            # Seconds left, or null — see eta.py. Rounded: the browser
            # counts down between snapshots itself.
            "eta": None if row.eta is None else round(row.eta, 1),
        } for row in rows],
    }
