"""The guest link from the app's header: status, open, close. Admin
licences only, by the licence server's word (`seat.is_admin()`): 403 to any
other, whatever the page shows.

Only on the owner's link: the guest link's own gate (ember/web/guestlink.py)
does not list these, so a guest cannot read or close it. They answer 404
unless EMBER_GUEST_LINK is set, because that is also what makes the owner's
link demand its key. Opening a guest link on an app whose own link is open
to anyone would protect nothing.
"""

from fastapi import APIRouter, Depends, HTTPException

from ember.licensing import seat as licensing
from ember.settings import GUEST_LINK
from ember.web import guestlink
from ember.web.routes.common import require_auth


def require_guest_link() -> None:
    if not licensing.is_admin():
        raise HTTPException(403, "The guest link is for admin licences only.")
    if not GUEST_LINK:
        raise HTTPException(
            404, "Set EMBER_GUEST_LINK=1 and restart to use the guest link.")


def register(api: APIRouter) -> None:
    gate = [Depends(require_auth), Depends(require_guest_link)]

    @api.get("/guest", dependencies=gate)
    def guest_status():
        return guestlink.status()

    @api.post("/guest/start", dependencies=gate)
    def guest_start():
        """Blocks for the few seconds the server and its tunnel take."""
        return guestlink.start()

    @api.post("/guest/stop", dependencies=gate)
    def guest_stop():
        return guestlink.stop()
