"""Which payload store this instance keeps its payloads in, recorded in
`payload_stores` so a process on the wrong one refuses to start.

A directory is seen by one host. Two hosts each given a JOBTRACKER_DATA_DIR
would each write payloads the other cannot read, and every reference one
wrote would fail on the other, long after the fact and far from the cause.
That is cheap to catch at start: the first process records the store it
opened, and any later process whose store disagrees is refused with what to
change. A fleet of several hosts uses one S3-compatible bucket instead
(core.payloads.backends).

The rules, for a process opening store S:
- S was moved (its objects copied into another store, `moved_to`): refused,
  the instance's payloads are in that store now.
- S is a directory, and the instance records any other store not moved:
  refused, this is a second host, or a different directory.
- S is a bucket, and the instance records a directory not moved: refused, a
  host on a bucket cannot read what the directory holds; move it first.
Buckets are not compared with each other: a fleet on S3 has always been
trusted to name one bucket, and refusing on a difference would stop a
running fleet over a check it never had.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from core.payloads import backends
from core.payloads.backends import Kind, Objects
from core.pool import statement, transaction

logger = logging.getLogger(__name__)


class WrongStore(RuntimeError):
    """This process's store is not the one the instance keeps payloads in."""


@dataclass(frozen=True)
class Recorded:
    name: str
    kind: Kind
    location: str
    moved_to: str | None


def recorded() -> list[Recorded]:
    with statement() as conn:
        rows = conn.execute(
            "SELECT name, kind, location, moved_to FROM payload_stores ORDER BY first_used_at"
        ).fetchall()
    return [Recorded(r["name"], r["kind"], r["location"], r["moved_to"]) for r in rows]


def refusal(objects: Objects, stores: list[Recorded]) -> str | None:
    """Why a process on `objects` must not start, given what the instance
    records (including `objects` itself), or None."""
    mine = next((s for s in stores if s.name == objects.bucket), None)
    if mine is not None and mine.moved_to is not None:
        return (
            f"The payload store {objects.bucket} ({objects.describe()}) was moved into "
            f"{mine.moved_to}. Configure this process with that store."
        )
    others = [s for s in stores if s.name != objects.bucket and s.moved_to is None]
    if objects.kind == "filesystem" and others:
        other = others[0]
        return (
            f"This instance keeps its payloads in {other.name} ({other.location}), and "
            f"JOBTRACKER_DATA_DIR here is {objects.describe()}, store {objects.bucket}. "
            "A directory is seen by one host only: run every process of a one-machine "
            "instance on the same directory, or give every host the same S3-compatible "
            "bucket (JOBTRACKER_S3_*) once the payloads are moved into it with "
            "`python -m api.payload_moves to-s3`."
        )
    directories = [s for s in others if s.kind == "filesystem"]
    if objects.kind == "s3" and directories:
        other = directories[0]
        return (
            f"This instance keeps its payloads in the directory store {other.name} "
            f"({other.location}), which this host cannot read. Move them into "
            f"{objects.describe()} first with `python -m api.payload_moves to-s3`."
        )
    return None


def claim() -> Objects | None:
    """Record the store this process uses and raise WrongStore if the
    instance keeps its payloads elsewhere. Run at process start, after the
    schema is migrated. Returns the store, or None when none is configured;
    a store that is configured but cannot be opened raises, because a process
    that cannot write its payloads should not start believing it can."""
    if backends.configured() is None:
        logger.warning(
            "No payload store is configured (JOBTRACKER_DATA_DIR or JOBTRACKER_S3_*): "
            "payloads stay inline where they can, and work that needs a store fails"
        )
        return None
    objects = backends.from_env()
    with transaction(), statement() as conn:
        # One claim at a time, so two hosts first starting on two different
        # directories cannot each see the table empty and both record theirs.
        conn.execute("LOCK TABLE payload_stores IN SHARE ROW EXCLUSIVE MODE")
        conn.execute(
            "INSERT INTO payload_stores (name, kind, location) VALUES (%s, %s, %s) "
            "ON CONFLICT (name) DO NOTHING",
            (objects.bucket, objects.kind, objects.describe()),
        )
        stores = recorded()
        reason = refusal(objects, stores)
        if reason is not None:
            # Raised inside the transaction, so the store refused is not recorded.
            raise WrongStore(reason)
    logger.info("Payload store: %s %s (%s)", objects.kind, objects.bucket, objects.describe())
    return objects


_aliases: dict[str, frozenset[str]] = {}
_aliases_lock = threading.Lock()


def moved_into(name: str) -> frozenset[str]:
    """The stores whose objects were all copied into `name`, directly or
    through other moves: references naming them are read from `name`.
    Read once per process. A move is recorded only while nothing runs
    (api.payload_moves), so a process started after it reads it whole."""
    with _aliases_lock:
        found = _aliases.get(name)
        if found is None:
            moved = {s.name: s.moved_to for s in recorded() if s.moved_to is not None}
            found = set()
            frontier = {name}
            while frontier:
                frontier = {src for src, dst in moved.items() if dst in frontier} - found - {name}
                found |= frontier
            found = _aliases[name] = frozenset(found)
        return found


def forget_moves() -> None:
    """Drop what moved_into read (tests that record a move)."""
    with _aliases_lock:
        _aliases.clear()


def record_move(source: Objects, target: Objects) -> None:
    """Record that every object of `source` is in `target`: references
    naming `source` are read from `target` from now on, and a process opening
    `source` is refused. The target becomes current even if an earlier move
    left it marked as moved (moving back)."""
    with transaction(), statement() as conn:
        conn.execute("LOCK TABLE payload_stores IN SHARE ROW EXCLUSIVE MODE")
        for objects in (source, target):
            conn.execute(
                "INSERT INTO payload_stores (name, kind, location) VALUES (%s, %s, %s) "
                "ON CONFLICT (name) DO NOTHING",
                (objects.bucket, objects.kind, objects.describe()),
            )
        conn.execute(
            "UPDATE payload_stores SET moved_to = NULL, moved_at = NULL WHERE name = %s",
            (target.bucket,),
        )
        conn.execute(
            "UPDATE payload_stores SET moved_to = %s, moved_at = now() WHERE name = %s",
            (target.bucket, source.bucket),
        )
