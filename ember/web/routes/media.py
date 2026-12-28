"""Everything a generated file can be asked for: bytes, thumbnail, page,
deletion, and the settings it was made with — including, through
`/sources`, the picture a run was given.

`/media` and `/thumbs` are the only way a generated file reaches the
browser, and they contain themselves to OUTPUT_DIR through
`gallery_index.safe_path()` — the one implementation, shared with
`delete()`. A `path_id` is the OUTPUT_DIR-relative posix path, and no
absolute path ever crosses the wire.
"""

import mimetypes
import time
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from PIL import Image

from ember import features
from ember.web import gallery_index
from ember.web import likes
from ember.web import stitch
from ember.generation import recipes
from ember.generation import sources
from ember.web import tabschema
from ember.web.routes.common import (
    require_auth, require_feature, _media_list, _recipe_prompt, _source_url,
)

# The most files one bulk delete may name. A gallery page holds at most
# 100 (the `limit` on GET /gallery) and the selection is cleared when the
# page turns, so this is well past anything the UI can ask for — it is
# here to bound the loop, not to constrain the feature.
MAX_BULK_DELETE = 500

# mimetypes reads the Windows registry, where .webp is often absent and
# .mp4 sometimes is too — a thumbnail served as application/octet-stream
# downloads instead of rendering. Stated here rather than left to the
# machine the app happens to be running on.
_TYPES = {
    ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".mp4": "video/mp4", ".webm": "video/webm",
}


def _media_type(name: str) -> str:
    known = _TYPES.get(Path(name).suffix.lower())
    if known:
        return known
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def _matches(path: str, needle: str) -> bool:
    """Whether one listed file's path or prompt holds `needle` (lowercased).

    The recipe is looked up by the listing's own key rather than through
    `recipes.for_path`, which resolves the path on disk: a search reads
    every file in the listing, and that is one syscall per file.
    """
    key = gallery_index._rel_key(path)
    if needle in key.lower():
        return True
    recipe = recipes.get(key)
    return bool(recipe) and needle in _recipe_prompt(recipe).lower()


def register(api: APIRouter) -> None:
    @api.get("/media/{path_id:path}", dependencies=[Depends(require_auth)])
    def media(path_id: str):
        """One generated file, contained to OUTPUT_DIR.

        Containment is gallery_index.safe_path() and nothing else — see
        the module docstring. Deliberately not reimplemented here: a
        second copy of a security check is a second chance to get it
        wrong, and this one has three callers.
        """
        return _send(path_id)

    @api.get("/thumbs/{path_id:path}", dependencies=[Depends(require_auth)])
    def thumb(path_id: str):
        """The 512px WebP for a generated file, or the file itself.

        Takes the **media** path_id rather than a thumbnail path, so the
        one containment check still applies: .thumbs/ is a dotted
        directory holding .webp files, and neither would pass safe_path.
        A file with no thumbnail — anything from before gallery_index
        existed, a video, one still encoding — falls back to the original,
        which is thumb_for()'s whole no-backfill policy.
        """
        return _send(path_id, thumb=True)

    @api.get("/sources", dependencies=[Depends(require_auth)])
    def recent_sources(limit: int = Query(default=24, ge=1, le=100)):
        """The user's own uploads still kept, newest first.

        What the "Recent uploads" strip under every image input lists.
        Only pictures that came off the user's disk or clipboard — the
        gallery and the pose library have strips of their own, see
        sources.py. Not gated on the Gallery feature: these are the
        user's own files, which every tab with an image input takes.
        """
        return {"items": [
            {"name": name, "url": _source_url(name),
             "thumbUrl": _source_url(name) + "/thumb",
             "usedAt": time.strftime("%Y-%m-%dT%H:%M:%S",
                                     time.localtime(at))}
            for name, at in sources.recent_uploads(limit)
        ]}

    @api.get("/sources/all", dependencies=[Depends(require_auth)])
    def all_sources():
        """Every one of the user's own uploads still kept, for the Gallery's
        Uploads section: newest first, with the size and shape of each
        and how many generated files' recipes name it.

        Registered above `/sources/{name}` so "all" is never taken for a
        name. It would not match one anyway, since names are hex digests.
        """
        uses = recipes.source_use_counts()
        items = []
        for name, at in sources.all_uploads():
            target = sources.path(name)
            if target is None:
                continue
            width = height = 0
            try:
                # Header-only, as for the gallery's rows.
                with Image.open(target) as image:
                    width, height = image.size
            except Exception:                    # noqa: BLE001
                pass
            try:
                size = target.stat().st_size
            except OSError:
                size = 0
            items.append({
                "name": name, "url": _source_url(name),
                "thumbUrl": _source_url(name) + "/thumb",
                "usedAt": time.strftime("%Y-%m-%dT%H:%M:%S",
                                        time.localtime(at)),
                "width": width, "height": height, "bytes": size,
                "uses": uses.get(name, 0),
            })
        return {"items": items}

    @api.post("/sources/delete", dependencies=[Depends(require_auth)])
    def delete_sources(body: dict = Body(default={})):
        """Delete uploads for good: `{"names": [...]}`.

        The same shape as the gallery's bulk delete, and for the same
        reason: one name that will not go must not take the rest with it.
        """
        names = body.get("names")
        if not isinstance(names, list) or not names:
            raise HTTPException(400, "Send a `names` array.")
        if len(names) > MAX_BULK_DELETE:
            raise HTTPException(
                400, "That is more than %d files in one request."
                % MAX_BULK_DELETE)
        deleted, failed = 0, []
        for raw in names:
            if sources.delete_upload(str(raw)):
                deleted += 1
            else:
                failed.append(str(raw))
        return {"deleted": deleted, "failed": failed}

    @api.get("/sources/{name}/thumb", dependencies=[Depends(require_auth)])
    def source_thumb(name: str):
        """A kept source's 512px WebP, for the Recent uploads strip.

        A phone photo can be 30 MB, and a strip of two dozen of them over
        the tunnel just to draw 64px tiles is the wrong trade. Contained
        by sources.path() exactly as /sources/{name} is.
        """
        target = sources.thumb(name)
        if target is None:
            raise HTTPException(404, "No such file.")
        return FileResponse(target, media_type=_media_type(target.name),
                            headers={"Cache-Control": "private, max-age=86400"})

    @api.get("/sources/{name}", dependencies=[Depends(require_auth)])
    def source(name: str):
        """A picture some run was given, kept so its recipe can return it.

        sources.path() is the containment: it resolves only names of the
        one shape sources.py writes, a hex digest and an image suffix, so
        nothing else on the disk can be asked for through here. Named by
        its own bytes, so it can be cached as hard as anything.
        """
        target = sources.path(name)
        if target is None:
            raise HTTPException(404, "No such file.")
        return FileResponse(target, media_type=_media_type(target.name),
                            headers={"Cache-Control": "private, max-age=86400"})

    def _send(path_id: str, thumb: bool = False):
        try:
            target = gallery_index.safe_path(path_id)
        except (ValueError, OSError):
            # 404 rather than 403: a path outside the output tree and a
            # path that is not there are the same answer to anyone who is
            # allowed to ask, and telling the difference is only useful to
            # someone who is not.
            raise HTTPException(404, "No such file.")
        if not target.exists():
            raise HTTPException(404, "No such file.")
        # Asked of the original, before the thumbnail swap below: /thumbs
        # falls back to the original for anything not encoded yet, so that
        # is the file whose state decides whether this answer is keepable.
        # A real thumbnail is written aside and renamed into place, so it
        # is never half a file in its own right.
        finished = gallery_index.settled(target)
        if thumb:
            target = Path(gallery_index.thumb_for(str(target)))
        media_type = _media_type(target.name)
        # A finished generated file never changes under a name — ComfyUI
        # counts up, and _run_tag puts each job in a namespace of its own —
        # so it is safe to cache hard. The zip is the one other thing that
        # would not be, and it is not indexed, so it cannot be served here.
        #
        # An unfinished one is the opposite of safe. ComfyUI writes a video
        # in place under its final name for the length of the encode, and
        # mp4's `+faststart` then rewrites the whole file to move the moov
        # atom to the front — so a request that lands in that window is
        # answered with bytes that are not a playable clip and are about to
        # be replaced. Handed max-age, a browser keeps them for a day and
        # will not revalidate, so one unlucky fetch leaves a clip that
        # never plays — not in the gallery, not in a fresh tab on the URL
        # itself — until the cache expires. no-store is the whole fix:
        # whatever it got, it asks again.
        cache = "private, max-age=86400" if finished else "no-store"
        return FileResponse(target, media_type=media_type,
                            headers={"Cache-Control": cache})

    # ── gallery ─────────────────────────────────────────────────────

    @api.get("/gallery", dependencies=[Depends(require_auth),
                                       Depends(require_feature(
                                           features.Key.GALLERY))])
    def gallery(cursor: str = Query(default=""),
                limit: int = Query(default=50, ge=1, le=100),
                kind: str = Query(default=""),
                liked: bool = Query(default=False),
                q: str = Query(default="", max_length=200),
                order: str = Query(default="newest")):
        """One page of the listing, newest first.

        `liked=1` narrows it to the favourites, on top of `kind`, and for
        the same reason as `kind`: the cursor is an offset into the
        listing, so hiding the unliked files from a page in hand would
        leave a few hearts and an Older button that skips the rest.

        `kind=image` narrows it to stills, which is what the reuse strip
        under every upload field asks for; `kind=image` and `kind=video`
        are also the gallery's own filter. It is not a filter the caller
        could apply to the answer itself: the cursor is an offset into the
        listing, so dropping the clips out of a page taken on a video tab
        leaves a handful of pictures and no way to ask for more — and a
        clip is not something an image input can take in any case.

        An unrecognised `kind` is refused rather than rounded down to
        "everything": handing videos to a caller that asked for stills is
        the one wrong answer this route can give.

        `q` keeps the files whose prompt or path holds it, case ignored,
        and `order=oldest` turns the listing round. Both narrow or reorder
        the whole listing before it is paged, for the reason `kind` does.
        """
        if kind not in ("", "image", "video"):
            raise HTTPException(400, "kind must be 'image', 'video', or left off.")
        if order not in ("newest", "oldest"):
            raise HTTPException(400, "order must be 'newest' or 'oldest'.")
        paths = (gallery_index.list_images() if kind == "image"
                 else gallery_index.list_videos() if kind == "video"
                 else gallery_index.list_media())
        if liked:
            # _rel_key rather than key_for: the same spelling for anything
            # the index listed, without a resolve() per file in the tree.
            hearts = likes.liked_keys()
            paths = [p for p in paths if gallery_index._rel_key(p) in hearts]
        needle = q.strip().lower()
        if needle:
            paths = [p for p in paths if _matches(p, needle)]
        if order == "oldest":
            paths = paths[::-1]
        start =int(cursor) if cursor.isdigit() else 0
        page = paths[start:start + limit]
        nxt = start + limit
        return {
            "items": _media_list(page),
            "nextCursor": str(nxt) if nxt < len(paths) else None,
            "total": len(paths),
        }

    @api.post("/gallery/delete",
              dependencies=[Depends(require_auth),
                            Depends(require_feature(features.Key.GALLERY))])
    def gallery_delete_many(body: dict = Body(default={})):
        """Delete a selection in one request.

        POST rather than DELETE-with-a-body, and registered above the
        single-file route so the two cannot be confused. A body on DELETE
        is permitted by the letter of the spec and dropped in practice by
        enough proxies — this app already has a Cloudflare tunnel in front
        of it — that it is not worth the elegance. `/gallery/delete` is an
        action path, which is what this is.

        Partial success is the normal outcome, not an exception: a file
        may already have gone, and one bad id in a selection of forty must
        not take the other thirty-nine with it. Each is tried, and the
        ones that would not go come back named so the UI can say which
        rather than "some".
        """
        ids = body.get("ids")
        if not isinstance(ids, list) or not ids:
            raise HTTPException(400, "Send an `ids` array.")
        if len(ids) > MAX_BULK_DELETE:
            raise HTTPException(
                400, "That is more than %d files in one request."
                % MAX_BULK_DELETE)

        deleted, failed = 0, []
        for raw in ids:
            path_id = str(raw)
            try:
                target = gallery_index.safe_path(path_id)
            except (ValueError, OSError):
                failed.append(path_id)
                continue
            if not gallery_index.delete(target):
                failed.append(path_id)
                continue
            recipes.forget(target)
            likes.forget(gallery_index.key_for(target))
            deleted += 1
        return {"deleted": deleted, "failed": failed}

    @api.post("/gallery/like",
              dependencies=[Depends(require_auth),
                            Depends(require_feature(features.Key.GALLERY))])
    def gallery_like(body: dict = Body(default={})):
        """Like or unlike files: `{"ids": [...], "liked": true|false}`.

        A list, so the selection bar can heart a whole selection in one
        request; the tile and the lightbox send a list of one. Only ids
        that name a generated file still on disk are recorded — anything
        else comes back in `failed`, the same shape the bulk delete uses.
        """
        ids = body.get("ids")
        liked = body.get("liked")
        if not isinstance(ids, list) or not ids:
            raise HTTPException(400, "Send an `ids` array.")
        if not isinstance(liked, bool):
            raise HTTPException(400, "Send `liked` as true or false.")
        if len(ids) > MAX_BULK_DELETE:
            raise HTTPException(
                400, "That is more than %d files in one request."
                % MAX_BULK_DELETE)

        keys, failed = [], []
        for raw in ids:
            path_id = str(raw)
            try:
                target = gallery_index.safe_path(path_id)
            except (ValueError, OSError):
                failed.append(path_id)
                continue
            key = gallery_index.key_for(target)
            # Unliking a file that has gone is still allowed — it is the
            # way a stale heart gets cleared.
            if key is None or (liked and not target.exists()):
                failed.append(path_id)
                continue
            keys.append(key)
        try:
            changed = likes.set_liked(keys, liked) if keys else 0
        except OSError:
            raise HTTPException(500, "The favourites could not be saved.")
        return {"changed": changed, "failed": failed}

    # ── stitch ──────────────────────────────────────────────────────

    gallery_only = [Depends(require_auth),
                    Depends(require_feature(features.Key.GALLERY))]

    @api.get("/stitch", dependencies=gallery_only)
    def stitch_status():
        """The current or last stitch: status, mode, progress, output."""
        return stitch.status()

    @api.post("/stitch", dependencies=gallery_only)
    def stitch_start(body: dict = Body(default={})):
        """Join videos into one: `{"ids": [...]}`, in the order wanted,
        with an optional `"trims"`: one per id, null or
        `{"start": s, "end": s|null}`. One trimmed id alone is a trim.

        Returns at once; the stitch runs in the background (stitch.py), and
        GET /stitch says how it is going. 400 for a request that cannot be
        stitched, 409 while another one runs."""
        try:
            return stitch.start(body.get("ids"), body.get("trims"))
        except stitch.StitchError as exc:
            raise HTTPException(400, str(exc))
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))

    @api.post("/stitch/cancel", dependencies=gallery_only)
    def stitch_cancel():
        return stitch.cancel()

    @api.delete("/gallery/{path_id:path}",
                dependencies=[Depends(require_auth),
                              Depends(require_feature(features.Key.GALLERY))])
    def gallery_delete(path_id: str):
        try:
            target = gallery_index.safe_path(path_id)
        except (ValueError, OSError):
            raise HTTPException(404, "No such file.")
        if not gallery_index.delete(target):
            raise HTTPException(500, "That file could not be deleted.")
        recipes.forget(target)
        likes.forget(gallery_index.key_for(target))
        return {"ok": True}

    @api.get("/recipe/{path_id:path}", dependencies=[Depends(require_auth)])
    def recipe(path_id: str):
        """The settings one generated file was made with, or nothing.

        None is the ordinary answer, not an error: anything generated
        before recipes.py existed, or copied into the output folder by
        hand, has none and every caller has to render that case anyway.
        """
        try:
            target = gallery_index.safe_path(path_id)
        except (ValueError, OSError):
            raise HTTPException(404, "No such file.")
        stored = recipes.for_path(target)
        if not stored:
            return {"recipe": None}
        return {"recipe": stored,
                "canLoad": str(stored.get("tab")) in tabschema.BY_KEY
                and features.enabled(str(stored.get("tab")))}
