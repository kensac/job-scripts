"""Which secrets this worker holds, and which task kinds it therefore leaves
to a worker that holds them (core.needs).

What a worker holds is read once, from its environment at start: a secret
does not arrive later. Each worker reports it (worker_status.capabilities)
so the others can see it.

A worker refuses a kind whose needs it does not meet only while another live
worker meets them. On one machine, or on a fleet where no host holds a
secret, nobody can do better: the kind is claimed as it always was, and the
task says what is missing when it reads it, as it did before any of this. A
self-hosted instance with every secret on one host therefore claims exactly
what it did. "Live" is the reaper's window (task_heartbeat_timeout_minutes):
a worker silent for less than that still holds its claims, so a restart or a
roll of the one host with the keys leaves its kinds waiting for it rather
than failing on a host without them.

A worker on an image older than the report holds every secret it was given
and says nothing, so it counts as holding all of them: a remote host waits
for it rather than claim what it cannot run. capabilities_release is the
release that wrote the report; an older image rewrites release and leaves
the report as the last newer image set it, so the report holds only while
the two agree, as worker_status.browser does (api.fetching).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Mapping

from api import db, outbound_mail
from api.config_keys.fleet import TASK_HEARTBEAT_TIMEOUT_MINUTES
from core.needs import NEEDS, Need
from core.providers import registry

logger = logging.getLogger(__name__)


def held_in(environ: Mapping[str, str], smtp: bool) -> frozenset[Need]:
    """The needs an environment meets. `smtp` is whether api.outbound_mail
    can send, which reads its relay from the environment at import."""
    found = set()
    if any(environ.get(p.api_key_env, "").strip() for p in registry.PROVIDERS.values()):
        found.add(Need.MODEL)
    # Its validity is checked at start (core.secret_env.problems).
    if environ.get("APP_ENCRYPTION_KEY", "").strip():
        found.add(Need.CREDENTIALS)
    if (
        environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
        and environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    ):
        found.add(Need.GMAIL)
    if smtp:
        found.add(Need.SMTP)
    return frozenset(found)


_held: frozenset[Need] | None = None


def held() -> frozenset[Need]:
    """The needs this process meets, read once."""
    global _held
    if _held is None:
        _held = held_in(os.environ, outbound_mail.configured())
    return _held


def unmet(holding: frozenset[Need]) -> dict[str, frozenset[Need]]:
    """Each kind whose needs `holding` does not meet, with what it lacks."""
    return {kind: needed - holding for kind, needed in NEEDS.items() if not needed <= holding}


def refused_by(lacking: Mapping[str, frozenset[Need]], others: list[frozenset[Need]]) -> list[str]:
    """Of the kinds this worker lacks a need for, those another live worker
    (each of `others` being what one holds) can run."""
    return sorted(
        kind for kind, needed in lacking.items() if any(needed <= other for other in others)
    )


_EVERYTHING = frozenset(Need)
_KNOWN = {n.value for n in Need}

# How long a reading of the other workers' reports is used. A worker reports
# once a minute (api.worker.HEARTBEAT_SECONDS), so a fresher reading would
# see nothing newer, and a claim is asked for every few seconds.
_REFRESH_SECONDS = 60.0

_cache: tuple[float, list[frozenset[Need]]] | None = None
_cache_lock = threading.Lock()


def _read_others(worker_name: str) -> list[frozenset[Need]]:
    rows = db.query(
        """
        SELECT CASE WHEN capabilities_release IS NOT DISTINCT FROM release
                    THEN capabilities END AS capabilities
        FROM worker_status
        WHERE name <> %(me)s
          AND last_seen > now() - make_interval(mins => %(minutes)s)
        """,
        {"me": worker_name, "minutes": TASK_HEARTBEAT_TIMEOUT_MINUTES.read()},
    )
    return [
        _EVERYTHING
        if row["capabilities"] is None
        else frozenset(Need(c) for c in row["capabilities"] if c in _KNOWN)
        for row in rows
    ]


def _others(worker_name: str) -> list[frozenset[Need]]:
    """What each other live worker holds, read at most once a refresh. A
    read that fails counts as one worker holding everything: waiting on a
    host that can run a kind beats failing it here."""
    global _cache
    with _cache_lock:
        now = time.monotonic()
        if _cache is None or now - _cache[0] > _REFRESH_SECONDS:
            try:
                _cache = (now, _read_others(worker_name))
            except Exception:
                logger.exception("reading the other workers' capabilities failed")
                return [_EVERYTHING]
        return _cache[1]


def refused(worker_name: str) -> list[str]:
    """The kinds this worker leaves to others for a secret it lacks."""
    lacking = unmet(held())
    if not lacking:
        return []
    return refused_by(lacking, _others(worker_name))


def left_to_others(needed: frozenset[Need], worker_name: str) -> bool:
    """Whether work needing `needed` is for another worker: this one lacks
    some of it and a live one holds all of it."""
    if needed <= held():
        return False
    return any(needed <= other for other in _others(worker_name))


def describe() -> str:
    """One line for the start log: what this worker holds and lacks."""
    holding = held()
    lacking = unmet(holding)
    have = ", ".join(sorted(holding)) or "none"
    if not lacking:
        return f"holds {have}"
    missing = ", ".join(sorted(set().union(*lacking.values())))
    return f"holds {have}; lacks {missing}, needed by {', '.join(sorted(lacking))}"
