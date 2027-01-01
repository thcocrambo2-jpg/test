"""The guest link: the same app, for one other person, on a second link.

Admin licences only. Set EMBER_GUEST_LINK=1 and the app opens a second port (PORT, loopback
only) with its own quick tunnel and its own key. Whoever uses it gets the
ordinary UI over the same ComfyUI and the same queue, but sees only the
pictures they uploaded and the files they generated. See
docs/features/guest-link.md.

Two layers, and each holds without the other:

1. `Gate`, here. It serves the same FastAPI app, but only the routes named
   in ROUTES; anything else is refused before it reaches the app. A list of
   what is allowed rather than what is not, so a route added later is
   closed to guests until somebody opens it.
2. `ember.guest`. The gate runs each request with `guest.active()` true,
   and the queue, the gallery index and the sources store answer only for
   the guest's own files and jobs.

The owner's link demands its key while EMBER_GUEST_LINK is set
(routes/common.py). Otherwise a guest who came across the owner's address
could simply open it.
"""

import json
import re
import secrets
import threading
import time

from ember import guest
from ember.licensing import seat as licensing
from ember.logs import log

PORT = 7875

_API = "/api/v1"

# (methods, path under _API). fullmatch, against the decoded path the
# router itself matches on.
ROUTES = tuple((methods, re.compile(pattern)) for methods, pattern in (
    ({"POST"}, r"/auth"),
    ({"GET"}, r"/(session|catalog|schemas|queue|stream)"),
    ({"POST"}, r"/jobs/[0-9a-f]+/cancel"),
    ({"POST"}, r"/uploads"),
    ({"GET"}, r"/(media|thumbs|recipe)/.+"),
    ({"GET"}, r"/sources(/all)?"),
    ({"GET"}, r"/sources/[^/]+(/thumb)?"),
    ({"POST"}, r"/sources/delete"),
    ({"GET"}, r"/gallery"),
    ({"POST"}, r"/gallery/(delete|like)"),
    ({"DELETE"}, r"/gallery/.+"),
    ({"GET"}, r"/presets/[^/]+"),
    ({"GET"}, r"/library/.+"),
    ({"GET"}, r"/schema/[^/]+"),
    ({"POST"}, r"/schema/[^/]+/apply"),
    ({"GET"}, r"/tabs/[^/]+/display"),
    ({"POST"}, r"/tabs/[^/]+/generate"),
))


def permitted(method: str, path: str) -> bool:
    """Whether the guest link serves this request at all."""
    if path != "/api" and not path.startswith("/api/"):
        # The page itself: open on the owner's link too, and no use
        # without a key.
        return method in ("GET", "HEAD")
    if not path.startswith(_API + "/"):
        return False
    rest = path[len(_API):]
    return any(method in methods and pattern.fullmatch(rest)
               for methods, pattern in ROUTES)


class Gate:
    """The app, as the guest link serves it. Plain ASGI, so it runs before
    any routing and covers the event stream as well."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        if not permitted(scope["method"], scope["path"]):
            body = json.dumps(
                {"detail": "That is not available on a guest link."}).encode()
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", b"%d" % len(body))]})
            await send({"type": "http.response.body", "body": body})
            return
        token = guest.enter()
        try:
            await self.app(scope, receive, send)
        finally:
            guest.leave(token)


# ── running it ────────────────────────────────────────────────────────

# The key the current link carries, fresh at every start; "" while stopped,
# which matches nothing (routes/common.py `_authorised`).
KEY = ""

_app = None
_tunnel_opener = None
# Serialises start and stop, which each take seconds.
_RUN = threading.Lock()
_state = {"server": None, "thread": None, "proc": None, "link": None,
          "error": None}


def configure(app, start_tunnel=None) -> None:
    """Called by serve() once the app is up: what to serve, and how to open
    a tunnel to it (None for a local-only app)."""
    global _app, _tunnel_opener
    _app, _tunnel_opener = app, start_tunnel


def status() -> dict:
    """What the header's Guest link panel shows."""
    server = _state["server"]
    running = server is not None and not server.should_exit
    return {"running": running,
            "link": _state["link"] if running else None,
            "error": _state["error"]}


def start() -> dict:
    """Open the guest link if it is not open; its status. Never raises: a
    failure is in status()["error"], and the owner's app carries on."""
    global KEY
    with _RUN:
        if status()["running"]:
            return status()
        _state["error"] = None
        if not licensing.is_admin():
            # Here as well as on the routes, so nothing that calls start()
            # can forget it.
            _state["error"] = "The guest link is for admin licences only."
            log.info("EMBER_GUEST_LINK is set, but the guest link is for "
                     "admin licences only — not opening it")
            return status()
        try:
            import uvicorn

            if _app is None:
                raise RuntimeError("the app is not up yet")
            KEY = secrets.token_urlsafe(32)
            # lifespan off: the owner's server already runs the app's.
            server = uvicorn.Server(uvicorn.Config(
                Gate(_app), host="127.0.0.1", port=PORT, lifespan="off",
                log_level="warning", access_log=False,
                timeout_graceful_shutdown=3))
            thread = threading.Thread(target=server.run, name="guestlink",
                                      daemon=True)
            thread.start()
            deadline = time.time() + 15
            while not server.started and thread.is_alive() \
                    and time.time() < deadline:
                time.sleep(0.1)
            if not server.started:
                server.should_exit = True
                raise RuntimeError("its server did not come up on port %d" % PORT)
        except (Exception, SystemExit) as exc:   # noqa: BLE001
            KEY = ""
            log.warning("The guest link did not start: %s", exc)
            _state["error"] = "The guest link did not start: %s" % exc
            return status()

        proc, url = None, "http://127.0.0.1:%d" % PORT
        if _tunnel_opener is not None:
            try:
                proc, url = _tunnel_opener(PORT)
            except Exception as exc:       # noqa: BLE001
                log.warning("The guest link has no tunnel (%s)", exc)
                _state["error"] = ("No public link (%s) — it is on this "
                                   "machine only." % exc)
        link = "%s/#k=%s" % (url.rstrip("/"), KEY)
        _state.update(server=server, thread=thread, proc=proc, link=link)
        print(">>> GUEST LINK: %s" % link, flush=True)
        return status()


def stop() -> dict:
    """Close the guest link: its server, its tunnel and its key. Their
    files stay, and a job of theirs already in the queue still runs."""
    global KEY
    with _RUN:
        KEY = ""
        server, thread, proc = _state["server"], _state["thread"], _state["proc"]
        if server is not None:
            server.should_exit = True
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:              # noqa: BLE001
                proc.kill()
        if thread is not None:
            thread.join(timeout=10)
        _state.update(server=None, thread=None, proc=None, link=None,
                      error=None)
        if server is not None:
            log.info("Guest link closed")
        return status()
