"""🎬 Studio's routes: projects, clip info, filmstrips and the export.

The editing happens in the browser; ember/web/studio.py keeps the
projects and starts the render. Everything here is gated on the Gallery
feature, because Studio only works on Gallery videos: a licence without
the Gallery gets none of it.
"""

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import FileResponse

from ember import features
from ember.web import studio
from ember.web.routes.common import require_auth, require_feature


def register(api: APIRouter) -> None:
    gallery_only = [Depends(require_auth),
                    Depends(require_feature(features.Key.GALLERY))]

    def _project(fn, *args):
        try:
            return fn(*args)
        except studio.NotFound:
            raise HTTPException(404, "No such project.")
        except studio.StudioError as exc:
            raise HTTPException(400, str(exc))

    @api.get("/studio/projects", dependencies=gallery_only)
    def studio_projects():
        """Every project, most recently changed first."""
        return {"projects": studio.list_projects()}

    @api.post("/studio/projects", dependencies=gallery_only)
    def studio_create(body: dict = Body(default={})):
        """A new project: `{"name"?, "clips"?}`, pieces as in PUT."""
        return _project(studio.create, body.get("name"), body.get("clips"))

    @api.get("/studio/projects/{project_id}", dependencies=gallery_only)
    def studio_project(project_id: str):
        """A project, with what the timeline needs about each video."""
        project = _project(studio.get, project_id)
        ids = [piece["source"] for piece in project.get("clips") or []]
        return {"project": project, "sources": studio.sources(ids)}

    @api.put("/studio/projects/{project_id}", dependencies=gallery_only)
    def studio_save(project_id: str, body: dict = Body(default={})):
        """Replace the name and/or the pieces:
        `{"name"?, "clips"?: [{id, source, start, end}, ...]}`."""
        return _project(studio.save, project_id, body)

    @api.delete("/studio/projects/{project_id}", dependencies=gallery_only)
    def studio_delete(project_id: str):
        """Delete a project. Videos exported from it stay in the Gallery."""
        _project(studio.delete, project_id)
        return {"ok": True}

    @api.post("/studio/sources", dependencies=gallery_only)
    def studio_sources(body: dict = Body(default={})):
        """`{"ids": [gallery keys]}` → length, size, frame rate and the
        URLs the timeline draws each video with."""
        return _project(studio.sources, body.get("ids"))

    @api.get("/studio/strip/{path_id:path}", dependencies=gallery_only)
    def studio_strip(path_id: str):
        """A video's filmstrip: studio.FRAMES frames side by side."""
        try:
            target = studio.strip(path_id)
        except studio.StudioError as exc:
            raise HTTPException(404, str(exc))
        return FileResponse(target, media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=86400"})

    @api.post("/studio/projects/{project_id}/export", dependencies=gallery_only)
    def studio_export(project_id: str):
        """Render the project into one new Gallery video. Returns at once;
        GET /studio/export says how it is going. 409 while another runs."""
        try:
            return _project(studio.export, project_id)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))

    @api.get("/studio/export", dependencies=gallery_only)
    def studio_export_status():
        """The current or last export: status, progress, output."""
        return studio.status()

    @api.post("/studio/export/cancel", dependencies=gallery_only)
    def studio_export_cancel():
        return studio.cancel()
