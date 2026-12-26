"""Pic drop from the app's header: status, start, stop. Admin licences only.

Pic drop itself is ember.picdrop.server: a second page on its own port and
quick tunnel. These three routes are how an admin turns it on during a
run without EMBER_PICDROP having been set at boot, and off again.

The admin check is the licence server's word (`seat.is_admin()`, set when
the seat is taken), so a customer cannot make the button work by editing
the page: the header only hides it, and these routes are what refuse.
scripts/check_routes.py proves they answer 403 to a licence that is not
an admin's.

Started from here, Pic drop runs until Stop or the app's next restart —
it does not come back on by itself.
"""

from fastapi import APIRouter, Depends, HTTPException

from ember.licensing import seat as licensing
from ember.picdrop import server as picdrop
from ember.web.routes.common import require_auth


def require_admin() -> None:
    if not licensing.is_admin():
        raise HTTPException(403, "Pic drop is for admin licences only.")


def register(api: APIRouter) -> None:
    gate = [Depends(require_auth), Depends(require_admin)]

    @api.get("/picdrop", dependencies=gate)
    def picdrop_status():
        return picdrop.status()

    @api.post("/picdrop/start", dependencies=gate)
    def picdrop_start():
        """Blocks for the few seconds the server and its tunnel take."""
        return picdrop.start()

    @api.post("/picdrop/stop", dependencies=gate)
    def picdrop_stop():
        return picdrop.stop()
