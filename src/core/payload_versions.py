"""Which shape of a task's payload an image writes, and which it can read.

A roll goes host by host, so for a while two images share one queue. A
host still on the old image can claim a task a rolled host enqueued, and a
rolled host can claim a task the old image enqueued before it went. Gating
the claim on the kind alone stops an image claiming a kind it has no
handler for (api.worker_lifecycle.claims); this gates it on the shape too.

Each task row carries `payload_version`, stamped from the kind's declaration
when it is enqueued (api.queue.insert). A worker claims a task only when its
image reads that version of that kind, and otherwise leaves it for a worker
whose image does. So a payload is never read by code written for another
shape: the worst a roll can do is make a task wait for a host to roll.

A kind declares its versions in `DECLARED` only once its payload has changed
shape; a kind not listed writes and reads version 1, so adding a kind
touches nothing here. The declaration is here, below both, because the code
that writes a kind's payload is in `api` (routes, the scheduler) as well as
in `tasks`, and the code that reads it is the handler: this is the one
layer every writer and the worker can all import.

When to bump, and for how long to keep reading the old version, is in
docs/agents/migrations.md ("A task payload that changes shape").
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import LiteralString


@dataclass(frozen=True)
class PayloadVersions:
    """The payload shapes one kind's code handles: it writes `current`, and
    its handler reads every version from `oldest_read` to `current`."""

    current: int = 1
    oldest_read: int = 1

    def __post_init__(self) -> None:
        if not 1 <= self.oldest_read <= self.current:
            raise ValueError(
                f"payload versions need 1 <= oldest_read <= current, got "
                f"oldest_read={self.oldest_read}, current={self.current}"
            )

    @property
    def reads(self) -> tuple[int, ...]:
        return tuple(range(self.oldest_read, self.current + 1))


# A kind whose payload has never changed shape.
FIRST = PayloadVersions()

# Every kind whose payload has changed shape, by kind. Bump `current` in the
# release whose writers produce the new shape, with a handler that reads both
# (oldest_read stays); raise `oldest_read` in a later release, once nothing
# still writes or holds the old one. Each entry says what changed.
DECLARED: Mapping[str, PayloadVersions] = {}


def current(kind: str) -> int:
    """The version a payload of `kind` written by this image is."""
    return DECLARED.get(kind, FIRST).current


def readable(kinds: Iterable[str]) -> dict[str, list[int]]:
    """For each of `kinds`, the versions this image's handler reads: the
    value a claim binds as `payload_reads` (see READABLE). A kind absent
    from the result is one this image claims at no version."""
    return {kind: list(DECLARED.get(kind, FIRST).reads) for kind in kinds}


def readable_sql(reads: LiteralString, task: LiteralString) -> LiteralString:
    """True when the task row aliased `task` is of a kind and version the
    jsonb map `reads` (kind to versions, as `readable` builds it) names. A
    kind the map lacks is NULL, which no claim takes."""
    return f"(({reads}) -> {task}.kind) @> to_jsonb({task}.payload_version)"
