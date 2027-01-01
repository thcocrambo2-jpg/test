"""A visible, editable queue in front of every generation tab.

Why this module exists
----------------------
Generating inside the request that asked for it holds the button dead
until the render comes back, so a second idea has to wait for the first
picture *and* for a human to be sitting there to ask again. The pod idles
between jobs for no reason other than that nobody was watching.

Serialising the work is not enough on its own: a queue you cannot see and
cannot take anything back out of is a waiting room, not a queue.

So a click only *records* the work — which function, with which
arguments, for which tab — and returns in microseconds. The button comes
straight back, and a worker thread per lane runs the recorded jobs one at
a time in arrival order. `api.py` reads this module to draw the queue and
to carry each job's output back into the tab it came from, over SSE.

Lanes
-----
A lane is one worker, so a lane states the "only one of these at a time"
rule directly: image work runs on "comfy", video work on "wan" when it has
a ComfyUI instance of its own and on "comfy" when it shares one.
Registering a lane starts its worker, and each is registered with the
ComfyUI client that serves it so a running job can be interrupted.

Guests
------
A job submitted on the guest link (ember/guest.py) is marked `guest`, and
in each lane the guest's waiting jobs stand in front of all the owner's:
submit, move and unfreeze all keep that order, so _claim needs no rule of
its own. The running job is never touched. Freezing leaves guest jobs
alone; it is the owner's pile that gets held.

What a caller is told depends on who is asking, and that is decided here
rather than in the routes. To a guest the owner's jobs are "Another job":
enough to see there is a line, with no prompt, tab, output or error, and
nothing they can cancel.

Freezing
--------
Queue a pile of work, then start an experiment by hand, and every pause
between your test runs hands the GPU to the pile. freeze() marks every job
waiting at that moment as *held*. A worker never picks a held job, and
anything queued after the click (from the browser, a script, anywhere)
runs as normal. "Run next" on a held job (move to="top") releases that one
job and puts it at the front. unfreeze() releases the rest behind whatever
is still waiting, so the experiment finishes first. The job already
running is never touched, and every lane freezes at once.

The queue is frozen exactly while some job is held, so there is no flag
to fall out of step: release the last held job one at a time and the
queue is simply not frozen any more.

Everything here is process-wide, like the ComfyUI server it feeds. Two
browser tabs open on the same pod see one queue, which is the truthful
picture: there is one GPU behind them.
"""

import itertools
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from ember import guest
from ember.logs import log
from ember.settings import GUEST_MAX_JOBS

# Job states. QUEUED and RUNNING are the live ones; the other three are
# terminal and differ only in what they tell the customer.
QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
CANCELLED = "cancelled"

FINISHED = (DONE, FAILED, CANCELLED)

# How many finished jobs stay on the list. They are kept at all because a
# tab reads its gallery back out of its last job (see display_for) — drop
# them on completion and the images vanish the moment they arrive. Twenty
# is well past what anyone scrolls and costs only the paths.
HISTORY = 20


@dataclass
class Job:
    """One queued unit of work — a whole Generate click, batch and all.

    `fn` and `args` are the tab's own handler and the exact values its
    inputs held at click time, so nothing about a queued job can be
    changed by touching the controls afterwards: the recipe is frozen the
    moment it is submitted, which is the behaviour a queue has to have.
    """

    id: str
    lane: str
    tab: str                    # features.Key value — routes results back
    tab_label: str              # what the tab is called on screen
    title: str                  # the prompt (or "—"), trimmed for the list
    fn: Callable
    args: tuple
    # What the handler's yield tuple *means*, position by position:
    # ("images", "status", "seed") for a picture tab, ("videos", "latest",
    # "status", "seed") for the video one. The tab says so when it
    # submits, so _freeze can hand back a dict instead of a tuple and
    # nothing downstream has to know that "the status is the second one,
    # except on the video tab where it is the third".
    result_keys: tuple = ()
    submitted: float = field(default_factory=time.time)
    status: str = QUEUED
    progress: str = "Waiting for its turn"
    # The last thing `fn` yielded, keyed by result_keys. None until the
    # job has produced anything.
    result: dict | None = None
    revision: int = 0
    started: float | None = None
    finished: float | None = None
    # When the running job expects to be done, as a server timestamp, or
    # None when nothing can be said yet. Set by eta.py through report_eta;
    # only ever meaningful while RUNNING.
    eta_at: float | None = None
    # Waiting, but frozen: no worker takes it until it is released. See
    # "Freezing" above. Only ever True while QUEUED.
    held: bool = False
    # Submitted on the guest link. See "Guests" above.
    guest: bool = False
    _stop: threading.Event = field(default_factory=threading.Event)


@dataclass(frozen=True)
class JobView:
    """A snapshot row. Frozen and free of `fn`/`args` on purpose: the UI
    renders these from a request thread while a worker mutates the real
    Job, and handing out the live object would be a data race with a
    friendly face."""

    id: str
    lane: str
    tab: str
    tab_label: str
    title: str
    status: str
    progress: str
    submitted: float
    place: int          # 1-based place among those waiting, 0 if not one
    # The job's own revision -- the same counter display_for answers with.
    # Carried so a caller reading the queue can tell whether the output it
    # holds for this job is the output the job has now, without asking.
    revision: int = 0
    # Seconds until the job expects to finish, as of when the snapshot was
    # taken; None when there is no estimate. Relative on purpose: the
    # browser's clock and this one need not agree.
    eta: float | None = None
    # Frozen in the queue: waiting, but no worker will take it until it is
    # released. A held job has place 0.
    held: bool = False
    # Submitted on the guest link.
    guest: bool = False


class GuestFull(Exception):
    """The guest already has GUEST_MAX_JOBS unfinished jobs."""


# One lock for everything. The critical sections are all "read or write a
# few fields", never IO — the ComfyUI calls that can block are made
# outside it (see cancel) — so a single lock costs nothing and removes
# every ordering question between the workers and the request threads.
_LOCK = threading.Lock()
_WAKE = threading.Condition(_LOCK)
_JOBS: list[Job] = []
_LANES: dict[str, Callable[[], None]] = {}
_WORKERS: dict[str, threading.Thread] = {}

# The job each worker thread is running. How eta.py, deep inside a tab's
# handler, finds the job its estimate is about without the handler having
# to pass it down or yield it — the handlers' yield tuples are a contract
# with every tab and stay as they are.
_CURRENT = threading.local()

# One counter behind both staleness checks the UI makes. Every change
# stamps the job it touched and the queue as a whole, so a poll can ask
# "newer than what I drew last time?" of either without diffing anything.
_TICKS = itertools.count(1)
_QUEUE_REVISION = 0

# Bumped whenever a background job writes a preset, so the tab's preset
# dropdown can be refilled by the same poll that carries the images back.
# The save no longer happens on the click that asked for it — it happens
# wherever the job eventually runs — so nothing else is in a position to
# notice it. Keyed by presets tab id.
_PRESET_REVISION: dict[str, int] = {}


def _stamp(job: Job | None = None) -> int:
    """Record a change. Caller holds _LOCK."""
    global _QUEUE_REVISION
    _QUEUE_REVISION = next(_TICKS)
    if job is not None:
        job.revision = _QUEUE_REVISION
    return _QUEUE_REVISION


def _trim() -> None:
    """Drop the oldest finished jobs past HISTORY. Caller holds _LOCK."""
    done = [job for job in _JOBS if job.status in FINISHED]
    for job in done[:max(0, len(done) - HISTORY)]:
        _JOBS.remove(job)


def register_lane(lane: str, interrupt: Callable[[], None]) -> None:
    """Declare a lane and start its worker.

    `interrupt` is how a *running* job on this lane is stopped — for both
    of ours, the ComfyUI /interrupt of the instance that serves it. Called
    at import time from ember.generation.runner, which declares both
    lanes; the worker parks on the condition variable until something is
    submitted, so starting it before ComfyUI is up costs nothing.
    """
    with _LOCK:
        _LANES[lane] = interrupt
        if lane in _WORKERS:
            return
        worker = threading.Thread(target=_worker, args=(lane,),
                                  name=f"jobqueue-{lane}", daemon=True)
        _WORKERS[lane] = worker
    worker.start()
    log.info("Job queue: %s lane ready", lane)


def submit(*, lane: str, tab: str, tab_label: str, title: str,
           fn: Callable, args: tuple,
           result_keys: tuple = ("images", "status"),
           front: bool = False) -> JobView:
    """Record a click as a job and return its place in the queue.

    Returns a JobView rather than an id because the caller's next act is
    always to tell the customer where their work landed.

    `front` puts the job ahead of every job already waiting in its lane —
    "Generate next". It lands in the slot of the lane's first waiting job,
    the place move(to="top") would take it to, but in the same lock as the
    append: a submit-then-move from the browser would leave a moment where
    the worker could claim a job that was meant to wait behind this one.
    The running job is never touched.
    """
    job = Job(
        id=uuid.uuid4().hex[:12], lane=lane, tab=str(tab),
        tab_label=tab_label, title=title or "—",
        fn=fn, args=tuple(args), result_keys=tuple(result_keys),
        guest=guest.active(),
    )
    with _WAKE:
        if job.guest and sum(1 for j in _JOBS if j.guest
                             and j.status not in FINISHED) >= GUEST_MAX_JOBS:
            raise GuestFull(
                "You have %d job(s) in the queue already. Wait for one to "
                "finish, or cancel one." % GUEST_MAX_JOBS)
        # The owner's first waiting job: behind every guest job, whoever is
        # submitting. A guest's job always goes there.
        first = next((i for i, j in enumerate(_JOBS)
                      if j.lane == lane and j.status == QUEUED
                      and not j.guest), None)
        if (front or job.guest) and first is not None:
            _JOBS.insert(first, job)
        else:
            _JOBS.append(job)
        _stamp(job)
        _trim()
        _WAKE.notify_all()
        view = _view(job)
    log.info("Queued %s job %s%s — %s", tab_label, job.id,
             " to run next" if front else "", job.title)
    return view


def cancel(job_id: str) -> str:
    """Take a job out of the queue, or stop it if it has already started.

    Returns a line for the status box. Both halves are needed and they
    are genuinely different acts: a queued job is simply forgotten, while
    a running one has a prompt on the ComfyUI server that has to be
    interrupted or it would carry on rendering into a job nobody is
    waiting for any more.

    Stopping is asynchronous by nature. The interrupt aborts the prompt
    ComfyUI is executing *now*; the worker sees the flag at its next yield
    and stops feeding it the rest of the batch. So a multi-image job can
    still finish the picture it is on before the queue lets go of it —
    which is why this says "stopping" rather than "stopped".
    """
    with _LOCK:
        job = next((j for j in _JOBS if j.id == job_id and _theirs(j)), None)
        if job is None:
            return "⚠️ That job is no longer in the queue."
        title = job.title
        if job.status == QUEUED:
            job.status = CANCELLED
            job.held = False
            job.progress = "Removed before it started"
            job.finished = time.time()
            _stamp(job)
            return f"🗑️ Removed “{title}” from the queue."
        if job.status in FINISHED:
            _JOBS.remove(job)
            _stamp()
            return f"🗑️ Cleared “{title}”."
        job._stop.set()
        job.progress = "🛑 Stopping — interrupting ComfyUI…"
        _stamp(job)
        interrupt = _LANES.get(job.lane)
    # Outside the lock: this is an HTTP round trip to ComfyUI and must not
    # hold up the poll that is about to redraw the queue.
    if interrupt is not None:
        try:
            interrupt()
        except Exception as exc:      # noqa: BLE001 - reported, never fatal
            log.warning("Could not interrupt %s: %s", job_id, exc)
    return f"🛑 Stopping “{title}” …"


def _theirs(job: Job) -> bool:
    """Whether the caller may act on a job and see what is in it."""
    return job.guest or not guest.active()


def _owner_only() -> None:
    if guest.active():
        raise PermissionError("Only the owner can change the queue.")


MOVES = ("top", "up", "down", "bottom")


def move(job_id: str, *, to: str | None = None,
         before: str | None = None) -> str:
    """Change where a waiting job stands in its lane's line.

    `to` is one of MOVES; `before` is the id of another waiting job in the
    same lane to land in front of, which is what a drag drops on. Returns
    a line for the status box, empty when the job is already there.

    Only waiting jobs move, and only among the waiting jobs of their own
    lane. A running job is already on the GPU, and putting a video job
    ahead of an image job that a different worker serves changes nothing.

    The waiting jobs keep the slots they hold in _JOBS and only trade
    places between them, so nothing else in the list is disturbed: not
    the finished history, and not another lane's order. _claim reads the
    same list under the same lock, so a move either lands before the
    worker looks or finds the job already started — never half of each.

    Guest jobs stay in front: a move past the line between them and the
    owner's stops at it.
    """
    _owner_only()
    with _WAKE:
        job = next((j for j in _JOBS if j.id == job_id), None)
        if job is None:
            return "⚠️ That job is no longer in the queue."
        if job.status != QUEUED:
            return f"⚠️ “{job.title}” has already started — it can't be moved."
        slots = [i for i, j in enumerate(_JOBS)
                 if j.lane == job.lane and j.status == QUEUED]
        line = [_JOBS[i] for i in slots]
        start = line.index(job)
        line.remove(job)
        if before is not None:
            anchor = next((j for j in line if j.id == before), None)
            if anchor is None:
                return "⚠️ The queue changed under that move — try again."
            target = line.index(anchor)
        elif to in MOVES:
            target = {"top": 0, "up": start - 1, "down": start + 1,
                      "bottom": len(line)}[to]
        else:
            return f"⚠️ Unknown move: {to!r}."
        guests = sum(1 for j in line if j.guest)
        low, high = (0, guests) if job.guest else (guests, len(line))
        target = max(low, min(high, target))
        line.insert(target, job)
        # "Run next" on a frozen job is how one job is let out of the
        # freeze: it goes to the front and is no longer held. Any other
        # move only reorders it among the waiting jobs and leaves it held.
        released = to == "top" and job.held
        if released:
            job.held = False
        if target == start and not released:
            return ""
        for slot, item in zip(slots, line):
            _JOBS[slot] = item
        _stamp(job)
        if released:
            _WAKE.notify_all()
    log.info("%s job %s to #%d in the %s lane",
             "Released" if released else "Moved", job_id, target + 1,
             job.lane)
    if target == 0:
        return f"⤒ “{job.title}” runs next."
    return f"↕️ Moved “{job.title}” to #{target + 1}."


def freeze() -> str:
    """Hold every job waiting right now, in every lane. See "Freezing".

    Freezing again while frozen also holds whatever was queued since,
    which is what the button means at that moment. Guest jobs are not
    held.
    """
    _owner_only()
    with _LOCK:
        caught = [job for job in _JOBS if job.status == QUEUED
                  and not job.held and not job.guest]
        for job in caught:
            job.held = True
            job.progress = "❄️ Frozen — waiting for the queue to unfreeze"
            _stamp(job)
    if not caught:
        return ""
    log.info("Queue frozen: %d waiting job(s) held", len(caught))
    return f"❄️ Froze {len(caught)} waiting job(s). New jobs still run."


def unfreeze() -> str:
    """Release every held job, behind the jobs still waiting.

    Per lane, the waiting jobs keep the slots they hold in _JOBS (as in
    move), with the ones queued during the freeze moved in front of the
    released ones. Within each group the order is kept.
    """
    _owner_only()
    with _WAKE:
        held = [job for job in _JOBS if job.status == QUEUED and job.held]
        if not held:
            return ""
        for lane in {job.lane for job in held}:
            slots = [i for i, j in enumerate(_JOBS)
                     if j.lane == lane and j.status == QUEUED]
            line = [_JOBS[i] for i in slots]
            line = ([j for j in line if not j.held]
                    + [j for j in line if j.held])
            for slot, item in zip(slots, line):
                _JOBS[slot] = item
        for job in held:
            job.held = False
            job.progress = "Waiting for its turn"
            _stamp(job)
        _WAKE.notify_all()
    log.info("Queue unfrozen: %d job(s) released", len(held))
    return f"▶️ Unfroze {len(held)} job(s)."


def clear_finished() -> str:
    """Drop every finished job from the list.

    The galleries showing their images are untouched — a gallery keeps
    whatever it was last given — so this only tidies the list.
    """
    _owner_only()
    with _LOCK:
        gone = [job for job in _JOBS if job.status in FINISHED]
        for job in gone:
            _JOBS.remove(job)
        if gone:
            _stamp()
    return f"🧹 Cleared {len(gone)} finished job(s)." if gone else ""


def on_worker() -> bool:
    """True on a lane's worker thread while it is running a job."""
    return getattr(_CURRENT, "job", None) is not None


def report_eta(finish_at: float | None) -> None:
    """Record when the job this thread is running expects to finish.

    No stamp of its own: the handler yields right after every report, and
    that yield stamps the job and carries the estimate out with it. A
    no-op anywhere but on a worker.
    """
    job = getattr(_CURRENT, "job", None)
    if job is None:
        return
    with _LOCK:
        job.eta_at = finish_at


def revision() -> int:
    """The queue's version. Changes on every submit, state change or
    removal, so a poll can skip redrawing when nothing has happened."""
    with _LOCK:
        return _QUEUE_REVISION


def snapshot() -> tuple[int, list[JobView], int, int]:
    """(revision, rows, waiting, running) — everything the panel draws.

    Oldest first, which is the order they will run in. Taken in one lock
    so the counts cannot disagree with the rows they are counting.

    A guest is told of the owner's jobs only while they are in the line:
    not the finished ones, and not the frozen ones, which hold nobody up.
    """
    with _LOCK:
        jobs = [job for job in _JOBS if _theirs(job)
                or (job.status not in FINISHED and not job.held)]
        return (_QUEUE_REVISION,
                [_view(job) if _theirs(job) else _masked(job)
                 for job in jobs],
                sum(1 for job in jobs if job.status == QUEUED),
                sum(1 for job in jobs if job.status == RUNNING))


_STEP = re.compile(r"step \d+\s*/\s*\d+")


def _masked(job: Job) -> JobView:
    """One of the owner's jobs as a guest sees it. Caller holds _LOCK.

    Built up from nothing rather than blanked out, so a field added to
    JobView later stays at its default here instead of leaking. No tab
    either: the browser files a job under its tab, and this one belongs on
    none of theirs. Of the progress line only the step count is kept.
    """
    view = _view(job)
    step = _STEP.search(job.progress) if job.status == RUNNING else None
    return JobView(id=job.id, lane=job.lane, tab="", tab_label="Another job",
                   title="—", status=job.status,
                   progress=step.group(0) if step else
                   "Running…" if job.status == RUNNING
                   else "Waiting for its turn",
                   submitted=job.submitted, place=view.place,
                   revision=job.revision, eta=view.eta)


def _view(job: Job) -> JobView:
    """One row. Caller holds _LOCK.

    `place` is the job's position in its own lane's line, in list order,
    which is the order _claim takes them in. Not submit time — a moved
    job is out of submit order — and not across lanes, which counted
    image jobs into the place of a video job they were not holding up.
    """
    place = 0
    if job.status == QUEUED and not job.held:
        place = 1
        for other in _JOBS:
            if other is job:
                break
            if (other.status == QUEUED and other.lane == job.lane
                    and not other.held):
                place += 1
    return JobView(id=job.id, lane=job.lane, tab=job.tab,
                   tab_label=job.tab_label, title=job.title,
                   status=job.status, progress=job.progress,
                   submitted=job.submitted, place=place,
                   revision=job.revision, held=job.held, guest=job.guest,
                   eta=(max(0.0, job.eta_at - time.time())
                        if job.status == RUNNING and job.eta_at is not None
                        else None))


def display_for(tab: str) -> tuple[str | None, int, dict | None]:
    """(job id, revision, latest yield) for the run that tab should show.

    "Should be showing" is the newest job for that tab that has actually
    *produced something* — and the emphasis moved there from "has begun"
    to close a hole that lost whole pictures.

    Under the old reading, a run's output became unreachable the instant
    the next run on the same tab started: this returned the new job,
    whose `result` was still None, and the finished one could never be
    asked for again. Its revision was final, so no later event carried it
    either. Queue two runs and the first one's last picture was gone —
    from the tab, and from its row in the queue — which is exactly the
    "only one of the two showed up" this fixes.

    Nothing about what the tab *displays* changes, because the caller no
    longer infers that from here: the id comes back with the result, so a
    reader attaches output to the run that made it and takes which run is
    current from the queue, where it has always been stated outright.
    """
    with _LOCK:
        for job in reversed(_JOBS):
            if (str(job.tab) == str(tab) and job.result is not None
                    and _theirs(job)):
                return job.id, job.revision, job.result
    return None, 0, None


def display_of(job_id: str, tab: str | None = None
               ) -> tuple[str | None, int, dict | None]:
    """The same three, for one named run.

    What a poll uses to collect a run's last yield after a second run has
    taken its tab over. `tab` is checked rather than assumed because the
    route that answers this is gated per tab, and a job id from another
    tab must not be a way around that gate.
    """
    with _LOCK:
        for job in _JOBS:
            if job.id != job_id or not _theirs(job):
                continue
            if tab is not None and str(job.tab) != str(tab):
                return None, 0, None
            return job.id, job.revision, job.result
    return None, 0, None


def displays() -> list[tuple[str, str, int, dict]]:
    """(id, tab, revision, latest yield) for every job that has produced
    one, oldest first.

    The stream walks this rather than one job per tab, so a run that
    finishes while the next one is starting still gets its final output
    delivered. `result` is replaced wholesale by _freeze and never
    mutated in place, so handing the reference out is safe.
    """
    with _LOCK:
        return [(job.id, str(job.tab), job.revision, job.result)
                for job in _JOBS if job.result is not None and _theirs(job)]


def note_preset_saved(tab: str) -> int:
    """Called by the preset save itself — see _PRESET_REVISION."""
    with _LOCK:
        _PRESET_REVISION[tab] = next(_TICKS)
        return _PRESET_REVISION[tab]


def preset_revision(tab: str) -> int:
    with _LOCK:
        return _PRESET_REVISION.get(tab, 0)


# ------------------------------------------------------------------ workers

def _worker(lane: str) -> None:
    """Run this lane's jobs, one at a time, forever."""
    while True:
        job = _claim(lane)
        try:
            _run(job)
        except Exception:                       # noqa: BLE001
            # _run handles its own failures; anything reaching here is a
            # bug in this module, and a dead worker would silently stop
            # the whole lane.
            log.exception("Job queue: %s worker recovered from a crash", lane)


def _claim(lane: str) -> Job:
    """Block until this lane has a queued job, and mark it running."""
    with _WAKE:
        while True:
            for job in _JOBS:
                if (job.lane == lane and job.status == QUEUED
                        and not job.held):
                    job.status = RUNNING
                    job.started = time.time()
                    job.progress = "Starting…"
                    _stamp(job)
                    return job
            _WAKE.wait()


def _run(job: Job) -> None:
    """Drive one job's handler to the end, recording what it yields.

    The handlers are the same generators the click used to consume, so
    every partial render — "job 2/4", a half-finished gallery — still
    arrives here exactly as it used to arrive in the browser. It is
    recorded on the job instead, and the UI's poll picks it up.
    """
    outcome = None
    failure = None
    _CURRENT.job = job
    try:
        outcome = job.fn(*job.args)
        if hasattr(outcome, "__next__"):
            for value in outcome:
                with _LOCK:
                    job.result = _freeze(job, value)
                    job.progress = _progress_of(job, job.result)
                    _stamp(job)
                if job._stop.is_set():
                    break
        else:
            with _LOCK:
                job.result = _freeze(job, outcome)
                job.progress = _progress_of(job, job.result)
                _stamp(job)
    except Exception as exc:                    # noqa: BLE001
        # A handler that raises is a bug, but it must not take the lane
        # down with it — the next job is someone else's work.
        log.exception("Job %s (%s) failed", job.id, job.tab_label)
        failure = f"❌ {type(exc).__name__}: {exc}"
    finally:
        # Closing the generator is what actually abandons a batch: the
        # handler is parked on its last yield, and close() raises
        # GeneratorExit there so its `for job in jobs` loop unwinds
        # instead of queueing the rest of the batch to a ComfyUI nobody
        # is waiting on.
        if outcome is not None and hasattr(outcome, "close"):
            outcome.close()
        _CURRENT.job = None

    with _LOCK:
        job.finished = time.time()
        job.eta_at = None
        if failure is not None:
            job.status, job.progress = FAILED, failure
        elif job._stop.is_set():
            job.status, job.progress = CANCELLED, "🛑 Stopped"
        else:
            job.status = DONE
            job.progress = _progress_of(job, job.result) or "✅ Finished"
        _stamp(job)


def _freeze(job: Job, value) -> dict:
    """A yield, named and copied so it cannot change under its reader.

    **Named**, because a positional tuple makes every consumer guess:
    `result[1]` is the status on four tabs and `result[2]` on the video
    one. Zipping `job.result_keys` on removes the question.

    **Copied**, and that half is load-bearing in a way that looks like
    tidiness. _run_jobs builds one gallery list and extends it in place,
    so the list it yields after job 1 is the *same object* it yields after
    job 4. Recorded as-is, a job would rewrite its own history — and
    worse, the poll asking "has this tab's gallery changed since I last
    drew it?" would be comparing a list against itself and always
    answering no. The images from a finished batch would then never reach
    the screen at all.

    Shallow on purpose: the members are paths, strings and numbers.

    A handler that yields fewer values than it has keys — an early "that
    model is not downloaded" bails before it knows a seed — simply
    contributes fewer keys, and the reader treats a missing key the way it
    used to treat a short tuple.
    """
    row = value if isinstance(value, tuple) else (value,)
    return {key: (list(item) if isinstance(item, list) else item)
            for key, item in zip(job.result_keys, row)}


def _progress_of(job: Job, result: dict | None) -> str:
    """The status line out of a handler's yield.

    One lookup on every tab now. It used to be an index the tab had to
    supply — second for most, third for the video tab, which yields two
    output components before its status — and an index is exactly the kind
    of thing that stays right until somebody adds an output.
    """
    value = (result or {}).get("status")
    return value.strip() if isinstance(value, str) and value.strip() \
        else job.progress
