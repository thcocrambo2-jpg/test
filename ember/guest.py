"""Is this request the guest's? One context variable, and what it allows.

The guest link (ember/web/guestlink.py) is the same app on a second port
with its own key. Every request that arrives there runs inside `enter()`,
and everything that decides what somebody may see asks `active()`:

  * features.enabled           which tabs exist for them
  * generation/queue.py        whose jobs are named, and who may cancel one
  * generation/sources.py      whose uploaded pictures can be fetched
  * web/gallery_index.py       whose generated files can be opened

Those four sit under every route, so a route added later is covered
without knowing that guests exist. `active()` is False everywhere else: on
the owner's requests, and on the queue's worker threads, which run
everybody's jobs.

Imports nothing from the rest of the app but settings, because `features`
and the queue both import it.
"""

from contextvars import ContextVar

from ember.settings import GUEST_TABS

_ACTIVE: ContextVar[bool] = ContextVar("ember_guest", default=False)

# The Gallery is always theirs: it is how they get at what they made, and
# it lists nothing else.
ALLOWED = frozenset(GUEST_TABS) | {"gallery"}


def active() -> bool:
    """True while serving a request that came in on the guest link."""
    return _ACTIVE.get()


def allows(key) -> bool:
    """Whether the current request may use feature `key` at all."""
    return not active() or str(key) in ALLOWED


def enter():
    """Mark the current context as the guest's; pass the result to leave()."""
    return _ACTIVE.set(True)


def leave(token) -> None:
    _ACTIVE.reset(token)
