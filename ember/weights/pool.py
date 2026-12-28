"""Running the model downloads side by side, without tripping rate limits.

Why
---
The downloads used to run one file at a time: thirteen groups in a fixed
order, and inside each group a loop. That is the right shape for one huge
file over a fast link, where hf_xet's own parallel streams already fill
the pipe. It is the wrong shape for everything else a cold pod fetches:
a dozen LoRAs, three VAEs, a CivitAI file that comes down one stream at a
time, each paying its own round trips before the first byte. Those are
latency-bound, not bandwidth-bound, and running a few at once is free time.

How
---
`submit(desc, fn)` puts one file's whole fetch on a shared thread pool and
returns at once; `wait()` blocks until every submitted job is done. The
group functions in downloads.py submit rather than loop, so the order
they used to run in is the order the pool starts them in — cheap shared
pieces first, then the tens of gigabytes. With EMBER_DOWNLOAD_WORKERS=1
`submit` runs the job inline, which is exactly the old behaviour.

Each job is self-contained: it logs and swallows its own failure, the way
every group already did, so one missing file still costs only the tab
that needs it.

Rate limits
-----------
Three things keep a pod (and a fleet of pods sharing one HF token) polite:

* **Per-source slots.** `slot("hf")` / `slot("civitai")` / `slot("r2")`
  bound how many transfers run against one host at once, whatever the
  pool size. CivitAI is the strictest and gets the fewest.
* **A shared cooldown.** When any job sees a 429, every job on that host
  waits out the same `Retry-After` before its next request, so four
  workers do not keep hammering a limit one of them has already hit.
* **No pointless retries.** A 401/403/404, a gated or missing repo, or
  CivitAI handing back a login page will not change in ten seconds, so
  `retry()` gives up on the first one and lets the caller fall through
  to the next source. huggingface_hub already retries 429 and 5xx inside
  every request (honouring `Retry-After`), so the outer retries here are
  for what it does not cover: a dropped connection mid-file, a xet error.

Two threads must never write one file. The same path can be named by two
groups, so `claim(dest)` serialises them: the second waits, then finds the
file on disk and reports it cached.
"""

import random
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from ember.logs import log
from ember.settings import DOWNLOAD_WORKERS

# The most transfers against one source at once. Below DOWNLOAD_WORKERS for
# CivitAI and signed R2 links: CivitAI rate-limits hard and per IP, and a
# signed link is one file each, so two is plenty.
SOURCE_LIMITS = {"hf": 4, "civitai": 2, "r2": 2}

# Outer retries, for failures huggingface_hub does not retry itself.
RETRIES = 3
BACKOFF_BASE = 5.0          # 5 s, 10 s, ... plus jitter
BACKOFF_MAX = 60.0
# A 429 with no Retry-After still means "slow down", for this long.
DEFAULT_COOLDOWN = 30.0
COOLDOWN_MAX = 300.0

_executor: ThreadPoolExecutor | None = None
_futures: list[Future] = []
_failures: list[Exception] = []
_lock = threading.Lock()

_slots = {name: threading.BoundedSemaphore(n) for name, n in SOURCE_LIMITS.items()}
_cooldown_until: dict[str, float] = {}

_claims: dict[str, threading.RLock] = {}

# Counted for the pod check's summary: retries are a health signal.
retries_total = 0


class Fatal(Exception):
    """A failure that retrying cannot fix: wrong id, no access, login page."""


# ───────────────────────────────────────────────────────────── the pool

def parallel() -> bool:
    return DOWNLOAD_WORKERS > 1


def submit(desc: str, fn, required: bool = False) -> None:
    """Run fn() on the pool (inline with one worker).

    Jobs log their own failures. An exception that escapes one is logged
    here, so a bug in one job cannot take the others with it; when the job
    is `required`, `wait()` raises the first such exception once every
    other job has finished. With one worker a required failure raises at
    once, which is what the old one-at-a-time loop did.
    """
    def run():
        try:
            fn()
        except Exception as exc:                 # noqa: BLE001
            if required:
                with _lock:
                    _failures.append(exc)
            log.error("Download %s failed: %s", desc, exc)

    if not parallel():
        if required:
            fn()
        else:
            run()
        return
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS,
                                           thread_name_prefix="dl")
        _futures.append(_executor.submit(run))


def wait() -> None:
    """Block until every submitted job has finished, then retire the pool.
    Raises the first required job's failure, if there was one."""
    global _executor
    while True:
        with _lock:
            pending = [f for f in _futures if not f.done()]
            if not pending:
                _futures.clear()
                if _executor is not None:
                    _executor.shutdown(wait=True)
                    _executor = None
                failures = list(_failures)
                _failures.clear()
                break
        for future in pending:
            future.result()
    if failures:
        raise failures[0]


# ───────────────────────────────────────────────── sources and cooldowns

def _wait_cooldown(source: str) -> None:
    while True:
        with _lock:
            until = _cooldown_until.get(source, 0.0)
        left = until - time.time()
        if left <= 0:
            return
        time.sleep(min(left, 5.0))


def cool_down(source: str, seconds: float | None) -> None:
    """Hold every job's next request to `source` for `seconds`."""
    wait_for = min(max(seconds or DEFAULT_COOLDOWN, 1.0), COOLDOWN_MAX)
    with _lock:
        until = time.time() + wait_for
        if until > _cooldown_until.get(source, 0.0):
            _cooldown_until[source] = until
            log.warning("%s is rate-limiting this pod — pausing its downloads "
                        "for %ds", source, wait_for)


@contextmanager
def slot(source: str):
    """One transfer against `source`: waits out any cooldown, then for a free
    slot. Unknown sources are not limited."""
    _wait_cooldown(source)
    sem = _slots.get(source)
    if sem is None:
        yield
        return
    with sem:
        yield


@contextmanager
def claim(dest: Path):
    """Exclusive right to write `dest`. A second job for the same path waits
    here and then finds the file already there."""
    key = str(dest)
    with _lock:
        lock = _claims.setdefault(key, threading.RLock())
    with lock:
        yield


# ──────────────────────────────────────────────────────── classification

_FATAL_STATUS = {400, 401, 403, 404, 410}


def _status(exc) -> int | None:
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None)
    if isinstance(code, int):
        return code
    code = getattr(exc, "code", None)            # urllib.error.HTTPError
    return code if isinstance(code, int) else None


def _retry_after(exc) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or getattr(exc, "headers", None)
    if not headers:
        return None
    value = headers.get("Retry-After") or headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def fatal(exc) -> bool:
    """Whether retrying `exc` is pointless."""
    if isinstance(exc, Fatal):
        return True
    try:
        from huggingface_hub import errors as hf
        if isinstance(exc, (hf.RepositoryNotFoundError, hf.RevisionNotFoundError,
                            hf.RemoteEntryNotFoundError, hf.GatedRepoError,
                            hf.DisabledRepoError)):
            return True
        # Raised offline, when the network is the problem: worth retrying.
        if isinstance(exc, hf.LocalEntryNotFoundError):
            return False
    except ImportError:
        pass
    return _status(exc) in _FATAL_STATUS


def retry(fn, desc: str, source: str):
    """Call fn() with backoff retries, inside one `source` slot per attempt.

    Gives up at once on a fatal failure. On a 429 that got past
    huggingface_hub's own retries, every job on `source` cools down for the
    server's Retry-After before the next attempt. Jittered, so a fleet of
    pods that failed together does not come back together."""
    global retries_total
    for attempt in range(1, RETRIES + 1):
        try:
            with slot(source):
                return fn()
        except Exception as exc:
            if fatal(exc) or attempt == RETRIES:
                raise
            if _status(exc) == 429:
                cool_down(source, _retry_after(exc))
            wait_for = min(BACKOFF_BASE * 2 ** (attempt - 1), BACKOFF_MAX)
            wait_for *= random.uniform(0.75, 1.25)
            with _lock:
                retries_total += 1
            # The format is read by the Runpod sniper's retry count: keep it.
            log.warning("%s failed (attempt %d/%d): %s — retrying in %ds",
                        desc, attempt, RETRIES, exc, wait_for)
            time.sleep(wait_for)
