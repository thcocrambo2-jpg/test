#!/usr/bin/env python3
"""Assert that the guest link shows a guest their own work and nothing else.

    python scripts/check_guest.py

What it guards
--------------
The guest link (docs/features/guest-link.md) is the whole app served a
second time, to somebody who must not see the owner's uploads, outputs or
prompts. A hole in it looks like nothing at all: the page works, the guest
sees their pictures, and a request nobody tried would have returned
somebody else's.

So this tries them. It builds the real app with EMBER_GUEST_LINK set, puts
an owner's client on it and a guest's behind the real gate, gives each of
them uploads, jobs and files through the real routes and the real queue,
and then has the guest ask for every one of the owner's by name. Only the
generation itself is faked: a handler that writes a small picture.

It also checks the gate's list against the routes that exist, so a route
added to the app has to be put on one side or the other here.
"""

import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASE = Path(tempfile.mkdtemp(prefix="ember-guest-"))
OWNER_KEY = "check-guest-owner-key"
os.environ.update({
    "EMBER_BASE_DIR": str(BASE),
    "EMBER_CATALOG_FILE": str(ROOT / "license-validator" / "data" / "assets.json"),
    "EMBER_GUEST_LINK": "1",
    "EMBER_GUEST_TABS": "krea_v2_t2i,minimax_r2v",
    "EMBER_GUEST_MAX_JOBS": "3",
    "EMBER_UI_KEY": OWNER_KEY,
})
os.environ.pop("EMBER_UI_REQUIRE_TOKEN", None)

from ember import logs, settings  # noqa: E402

logs.setup()
settings.ensure_dirs()

API = "/api/v1"
TAB = "krea_v2_t2i"        # open to the guest
OTHER = "krea_t2i"         # licensed, and not open to the guest

# Every route the gate must refuse, by prefix. A route in neither this list
# nor guestlink.ROUTES fails the check.
CLOSED = ("/jobs/{job_id}/move", "/queue/freeze", "/queue/unfreeze",
          "/jobs/clear", "/studio/", "/plans", "/showcase", "/prompts",
          "/face-lora/", "/picdrop", "/guest")

failures = []


def expect(ok, text):
    if not ok:
        failures.append(text)


def picture(colour) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (32, 32), colour).save(out, "PNG")
    return out.getvalue()


def main() -> None:
    from check_routes import _routes, _stub_comfy
    _stub_comfy()

    from fastapi.testclient import TestClient

    from ember import features, guest
    features.resolve([f.key for f in features.FEATURES])
    from ember.licensing import seat as licensing
    from ember.generation import queue as jobqueue
    from ember.generation import recipes, sources
    from ember.web import api, gallery_index, guestlink, tabschema

    app = api.create_app()
    guestlink.KEY = "check-guest-guest-key"
    gate = guestlink.Gate(app)

    # ── a handler that waits to be let go, then writes a picture ────
    go = threading.Semaphore(0)
    order = []

    def output(files, status):
        """A yield in the tab's own shape: videos have a `latest` as well."""
        if jobqueue._CURRENT.job.tab == "minimax_r2v":
            return files, files[-1] if files else None, status, 1
        return files, status, 1

    def fake(*args):
        prompt = next(a for a in args if isinstance(a, str) and a.startswith(("OWNER", "GUEST")))
        order.append(prompt)
        yield output([], "step 1/4 " + prompt)
        go.acquire()
        target = settings.OUTPUT_DIR / (prompt.replace(" ", "_") + ".png")
        target.write_bytes(picture("red"))
        recipes.note_output([str(target)])
        gallery_index.note_new([str(target)])
        yield output([str(target)], "done " + prompt)

    for key in (TAB, OTHER, "minimax_r2v"):
        object.__setattr__(tabschema.BY_KEY[key], "handler", fake)

    owner = TestClient(app, headers={"x-ember-key": OWNER_KEY})
    visitor = TestClient(gate, headers={"x-ember-key": guestlink.KEY})

    # ── admin licences only ─────────────────────────────────────────
    guestlink.configure(app)
    licensing.is_admin = lambda: False
    for method, path in (("GET", "/guest"), ("POST", "/guest/start"), ("POST", "/guest/stop")):
        code = owner.request(method, API + path).status_code
        expect(code == 403, "%s %s answered %d on a licence that is no admin's" % (method, path, code))
    expect(not owner.get(API + "/session").json()["guestLink"], "the button shows on a licence that is no admin's")
    expect(not guestlink.start()["running"], "the guest link opened on a licence that is no admin's")
    licensing.is_admin = lambda: True
    expect(owner.get(API + "/guest").status_code == 200, "an admin cannot read the guest link's status")

    # ── the keys ────────────────────────────────────────────────────
    def status(asgi, key):
        headers = {"x-ember-key": key} if key else {}
        return TestClient(asgi, headers=headers).get(API + "/session").status_code

    expect(status(app, None) == 401, "the owner's link opened without a key")
    expect(status(app, guestlink.KEY) == 401, "the guest's key opened the owner's link")
    expect(status(gate, None) == 401, "the guest link opened without a key")
    expect(status(gate, OWNER_KEY) == 401, "the owner's key opened the guest link")
    browser = TestClient(gate)
    expect(browser.post(API + "/auth", json={"token": OWNER_KEY}).status_code == 401,
           "the guest link traded the owner's key for a cookie")
    browser.post(API + "/auth", json={"token": guestlink.KEY})
    expect(browser.get(API + "/session").status_code == 200,
           "the guest's cookie did not open the guest link")
    spare = TestClient(app, cookies=dict(browser.cookies))
    expect(spare.get(API + "/session").status_code == 401,
           "the guest's cookie opened the owner's link")
    key, guestlink.KEY = guestlink.KEY, ""
    expect(status(gate, None) == 401 and status(gate, key) == 401,
           "a closed guest link still answered")
    guestlink.KEY = key

    # ── the gate covers every route, one way or the other ───────────
    for path, methods in _routes(app):
        if not path.startswith(API):
            continue
        rest = path[len(API):]
        concrete = (rest.replace("{job_id}", "ab12").replace("{path_id:path}", "a/b.png"))
        while "{" in concrete:
            left, _, tail = concrete.partition("{")
            concrete = left + "x" + tail.partition("}")[2]
        closed = rest.startswith(CLOSED) or "/autoprompt" in rest
        for method in methods - {"HEAD", "OPTIONS"}:
            opened = guestlink.permitted(method, API + concrete)
            if closed:
                expect(not opened, "the gate lets %s %s through" % (method, rest))
                code = visitor.request(method, API + concrete).status_code
                expect(code == 403, "%s %s answered a guest %d" % (method, rest, code))
            else:
                expect(opened, "%s %s is neither in guestlink.ROUTES nor in "
                               "this file's CLOSED" % (method, rest))
    for path in ("/api/v1/studio/../session/x", "/api/v2/session", "/api",
                 "/api/v1//session", "/api/v1/session/", "/API/v1/plans\n"):
        if path.lower().startswith("/api"):
            expect(path.startswith("/API") or not guestlink.permitted("GET", path),
                   "the gate accepts the odd path %r" % path)

    # ── tabs ────────────────────────────────────────────────────────
    session = visitor.get(API + "/session").json()
    expect(sorted(session["features"]) == ["gallery", TAB, "minimax_r2v"],
           "the guest's tabs are %s" % session["features"])
    expect(session["guest"] and not session["guestLink"] and not session["isAdmin"]
           and session["planName"] is None and session["expiresAt"] is None,
           "the guest's session says too much: %s" % session)
    mine = owner.get(API + "/session").json()
    expect(mine["guestLink"] and not mine["guest"] and OTHER in mine["features"],
           "the owner's session changed: %s" % mine)
    catalog = visitor.get(API + "/catalog").json()
    expect({t["key"] for t in catalog["tabs"]} == {TAB, "minimax_r2v"},
           "/catalog described other tabs to the guest")
    expect(not any(t["autoprompt"] for t in catalog["tabs"]), "the guest is offered Auto prompt")
    expect(not any(f["name"] in ("save_preset", "preset_name")
                   for t in catalog["tabs"] for f in t["fields"]),
           "the guest is offered preset saving")
    expect(visitor.post(API + "/tabs/%s/generate" % OTHER,
                        json={"values": {"prompt": "GUEST no"}}).status_code == 403,
           "the guest could queue on a closed tab")

    # ── uploads ─────────────────────────────────────────────────────
    def upload(client, colour):
        return client.post(API + "/uploads", data={"origin": "own"},
                           files={"file": ("a.png", picture(colour), "image/png")}).json()["id"]

    def generate(client, prompt, tab=TAB, **more):
        body = {"values": {"prompt": prompt, **more.pop("values", {})}, **more}
        return client.post(API + "/tabs/%s/generate" % tab, json=body)

    owner_up, guest_up = upload(owner, "blue"), upload(visitor, "green")
    both_owner, both_guest = upload(owner, "white"), upload(visitor, "white")
    refs = {"references": [owner_up, both_owner]}
    bad = generate(visitor, "GUEST steal", "minimax_r2v", values={"references": [owner_up]})
    expect(bad.status_code == 400, "the guest submitted the owner's upload (%d)" % bad.status_code)

    # ── the queue ───────────────────────────────────────────────────
    ids = {}

    def queued(client, prompt, *args, **more):
        answer = generate(client, prompt, *args, **more)
        expect(answer.status_code == 200, "%s: %d %s" % (prompt, answer.status_code, answer.text[:200]))
        ids[prompt] = answer.json().get("jobId")
        return answer

    def wait(test, what):
        deadline = time.time() + 10
        while not test():
            if time.time() > deadline:
                failures.append("timed out waiting for " + what)
                return
            time.sleep(0.02)

    queued(owner, "OWNER running", "minimax_r2v", values=refs)
    wait(lambda: order == ["OWNER running"], "the first job")
    queued(owner, "OWNER two")
    queued(visitor, "GUEST one", "minimax_r2v", values={"references": [guest_up, both_guest]})
    queued(owner, "OWNER front", next=True)
    answer = queued(visitor, "GUEST two", next=True, preset="",
                    values={"save_preset": True, "preset_name": "stolen"})
    expect("OWNER" not in answer.text, "a submit's answer named the owner's job")
    expect(answer.json()["place"] == 2, "the guest's second job is at place %s" % answer.json()["place"])
    queued(visitor, "GUEST three")
    full = generate(visitor, "GUEST four")
    expect(full.status_code == 429, "a fourth guest job answered %d" % full.status_code)

    def line():
        return [row.title for row in jobqueue.snapshot()[1] if row.status == jobqueue.QUEUED]

    expect(line() == ["GUEST one", "GUEST two", "GUEST three", "OWNER front", "OWNER two"],
           "the line is %s" % line())
    owner.post(API + "/jobs/%s/move" % ids["OWNER two"], json={"to": "top"})
    expect(line() == ["GUEST one", "GUEST two", "GUEST three", "OWNER two", "OWNER front"],
           "after the owner's Run next the line is %s" % line())
    owner.post(API + "/jobs/%s/move" % ids["GUEST three"], json={"to": "bottom"})
    expect(line()[:3] == ["GUEST one", "GUEST two", "GUEST three"],
           "a guest job was moved behind the owner's: %s" % line())

    seen = visitor.get(API + "/queue")
    expect("OWNER" not in seen.text, "the guest's queue names the owner's prompts")
    rows = seen.json()["jobs"]
    others = [row for row in rows if not row["guest"]]
    expect(len(others) == 3 and all(
        row["tab"] == "" and row["tabLabel"] == "Another job" and not row["canCancel"]
        for row in others), "the owner's jobs reach the guest as %s" % others)
    expect(others[0]["step"] == {"step": 1, "total": 4}, "the running job lost its progress bar")
    expect(all(row["canCancel"] and not row["canMove"] for row in rows if row["guest"]),
           "the guest's own jobs have the wrong controls")
    expect("GUEST one" in owner.get(API + "/queue").text, "the owner cannot see the guest's jobs")

    for name in ("OWNER running", "OWNER two"):
        visitor.post(API + "/jobs/%s/cancel" % ids[name])
    live = {row.title: row.status for row in jobqueue.snapshot()[1]}
    expect(live["OWNER running"] == jobqueue.RUNNING and live["OWNER two"] == jobqueue.QUEUED,
           "the guest cancelled the owner's job: %s" % live)
    got = visitor.get(API + "/tabs/minimax_r2v/display", params={"job": ids["OWNER running"]}).json()
    expect(got["job"] is None and not got["result"], "the guest read the owner's run: %s" % got)
    got = visitor.get(API + "/tabs/minimax_r2v/display").json()
    expect(got["job"] is None, "a tab showed the guest the owner's run")
    token = guest.enter()
    try:
        expect(not jobqueue.displays(), "the event stream would carry the owner's run")
        for act in (lambda: jobqueue.move(ids["GUEST one"], to="top"), jobqueue.freeze,
                    jobqueue.unfreeze, jobqueue.clear_finished):
            try:
                act()
                failures.append("the queue let a guest reorder, freeze or clear it")
            except PermissionError:
                pass
    finally:
        guest.leave(token)

    owner.post(API + "/queue/freeze")
    held = {row.title for row in jobqueue.snapshot()[1] if row.held}
    expect(held == {"OWNER two", "OWNER front"}, "Freeze held %s" % held)
    rows = visitor.get(API + "/queue").json()
    expect(not rows["frozen"] and len(rows["jobs"]) == 4, "the guest sees the frozen pile")
    owner.post(API + "/queue/unfreeze")
    visitor.post(API + "/jobs/%s/cancel" % ids["GUEST three"])
    expect("GUEST three" not in line(), "the guest could not cancel their own job")

    for _ in range(5):
        go.release()
    wait(lambda: not any(row.status in (jobqueue.QUEUED, jobqueue.RUNNING)
                         for row in jobqueue.snapshot()[1]), "the queue to empty")
    expect(order == ["OWNER running", "GUEST one", "GUEST two", "OWNER two", "OWNER front"],
           "the jobs ran in the order %s" % order)

    # ── files ───────────────────────────────────────────────────────
    theirs, other = "GUEST_one.png", "OWNER_running.png"
    page = visitor.get(API + "/gallery")
    listed = {row["id"] for row in page.json()["items"]}
    expect(listed == {"GUEST_one.png", "GUEST_two.png"} and page.json()["total"] == 2,
           "the guest's gallery holds %s" % listed)
    for params in ({"q": "OWNER"}, {"kind": "image", "order": "oldest"}, {"liked": 1}):
        expect("OWNER" not in json.dumps(visitor.get(API + "/gallery", params=params).json()),
               "a filtered gallery showed the guest the owner's files")
    expect(owner.get(API + "/gallery").json()["total"] == 5, "the owner's gallery is not everything")
    loose = settings.OUTPUT_DIR / "OWNER_loose.png"     # no recipe at all
    loose.write_bytes(picture("red"))
    for name in (other, loose.name):
        for path in ("/media/", "/thumbs/", "/recipe/"):
            expect(visitor.get(API + path + name).status_code == 404,
                   "the guest opened %s%s" % (path, name))
        expect(visitor.delete(API + "/gallery/" + name).status_code == 404, "the guest's DELETE found " + name)
        body = visitor.post(API + "/gallery/delete", json={"ids": [name]}).json()
        expect(body["deleted"] == 0, "the guest deleted " + name)
        body = visitor.post(API + "/gallery/like", json={"ids": [name], "liked": True}).json()
        expect(body["changed"] == 0, "the guest liked " + name)
        for what in ("recipe", "refine"):
            code = visitor.post(API + "/schema/%s/apply" % TAB, json={what: name}).status_code
            expect(code == 404, "the guest applied %s of %s (%d)" % (what, name, code))
    for odd in ("../outputs/" + other, "%2e%2e/" + other, str(settings.OUTPUT_DIR / other)):
        expect(visitor.get(API + "/media/" + odd).status_code in (403, 404), "the guest opened " + odd)
    for path in ("/media/", "/thumbs/", "/recipe/"):
        expect(visitor.get(API + path + theirs).status_code == 200, "the guest cannot open their own " + path)
    expect((settings.OUTPUT_DIR / other).exists() and loose.exists(), "the owner's files are gone")

    # ── kept pictures ───────────────────────────────────────────────
    def names(client, path="/sources/all"):
        return {row["name"] for row in client.get(API + path).json()["items"]}

    owners, guests = names(owner), names(visitor)
    expect(len(guests) == 2 and len(owners) == 3 and guests < owners,
           "uploads: owner %d, guest %d" % (len(owners), len(guests)))
    expect(names(visitor, "/sources") == guests, "the Recent uploads strip differs")
    private = (owners - guests).pop()
    for path in ("/sources/%s", "/sources/%s/thumb"):
        expect(visitor.get(API + path % private).status_code == 404, "the guest opened the owner's upload")
        expect(all(visitor.get(API + path % n).status_code == 200 for n in guests),
               "the guest cannot open their own upload")
    expect(visitor.post(API + "/sources/delete", json={"names": [private]}).json()["deleted"] == 0,
           "the guest deleted the owner's upload")
    back = visitor.post(API + "/schema/minimax_r2v/apply", json={"recipe": theirs}).json()
    expect(len(back["values"].get("references") or []) == 2, "the guest's settings came back without their pictures")
    gone = visitor.post(API + "/sources/delete", json={"names": sorted(guests)}).json()
    expect(gone["deleted"] == 2 and not names(visitor), "the guest could not delete their uploads")
    left = names(owner)
    expect(private in left and len(left) == 2 and len(list(sources.SOURCES_DIR.glob("*.png"))) == 2,
           "deleting the guest's pictures left the owner with %d" % len(left))

    visitor.delete(API + "/gallery/" + theirs)
    expect(not (settings.OUTPUT_DIR / theirs).exists(), "the guest could not delete their own file")

    if failures:
        print("%d guest-link failure(s):" % len(failures))
        for text in failures:
            print("  - %s" % text)
        sys.exit(1)
    print("guest link OK - a guest sees and changes only their own uploads, "
          "jobs and files, and every route is on one side of the gate")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(BASE, ignore_errors=True)
