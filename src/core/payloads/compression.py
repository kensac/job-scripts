"""Rewriting payload objects stored as plain JSON into their compressed form.

A reference names an object's canonical JSON, never how it is stored
(core.payloads.objects, stored_form), so compressing an object is a put of
smaller bytes at the same key and no row changes. That is also what lets this
run while the bucket is at its quota: a put that replaces an object with a
smaller one shrinks the bucket, and Garage admits a replacing put whose size
does not grow it (check_quotas in its src/api/s3/put.rs subtracts the
object replaced), where a new key would be refused. Each object's space is
given back as its put returns, so the first objects rewritten make room for
everything after them, writers included.

What is rewritten: an object under payloads/v2/ or v3/ that a row names
(core.payloads.collection.REFERENCES, the list the collector keeps objects
by), listed at exactly the size its rows give the canonical JSON. An object
listed smaller is already compressed, and is skipped without being read, so
a run that stops part way is resumed by the next one listing the store
again; nothing records where a run got to. An unreferenced object is left
for the collector, which deletes it.

Each object, concurrently up to the store's connection pool:

1. Claim the key (payload_reference_claim, as every writer does). A key the
   collector is deleting is refused and skipped. A claimed key cannot be
   marked and deleted for at least the collector's settle period, so the
   object is there for the rest of this.
2. Read it and check it against the digest its key names and the size its
   rows give.
3. Compress it, and decode the result here against the same digest before
   anything is put.
4. Put the compressed bytes at the same key, read them back and check them
   again. Were the read-back to differ, the JSON read in step 2 is put back.

A writer storing the same digest meanwhile puts the same JSON, compressed or
not, so whichever put lands last, the object decodes to what every reference
names; a writer's own read-back accepts either form.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from core.payloads.backends import MAX_CONNECTIONS
from core.payloads.collection import referenced_sizes
from core.payloads.objects import (
    JSON_TYPE,
    PayloadStore,
    PayloadUnavailable,
    canonical_bytes,
    claim,
    is_compressed,
    stored_form,
    verified_bytes,
)
from core.pool import in_transaction

logger = logging.getLogger(__name__)

# The keys a reference names: payloads/v2|v3/sha256/<hex>.json.
_KEY = re.compile(r"payloads/v[23]/sha256/([0-9a-f]{64})\.json")

# What one run rewrites at most, whichever it reaches first, so a run ends
# within the hour a scheduled one is given: at the 16 to 30 requests a second
# Garage served on 2026-10-03 and 2026-11-26, 10,000 objects are a GET and a
# PUT each, 20,000 requests, and 4 GB is a few minutes of transfer. The run
# finishes the page of the listing it is on, so it may pass either by a page.
RUN_OBJECTS = 10_000
RUN_BYTES = 4 * 10**9


@dataclass
class Counts:
    objects: int = 0
    bytes: int = 0

    def add(self, size: int) -> None:
        self.objects += 1
        self.bytes += size


type Outcome = Literal["rewritten", "already", "incompressible", "collecting", "mismatched"]


@dataclass
class Summary:
    """What a run found and did. Byte counts are of canonical JSON except
    `stored_after`, the bytes the rewritten objects take now."""

    listed: Counts = field(default_factory=Counts)
    # Referenced and listed smaller than their JSON: compressed already.
    already: Counts = field(default_factory=Counts)
    rewritten: Counts = field(default_factory=Counts)
    stored_after: int = 0
    # Compressing would not have made them smaller; stored as JSON still.
    incompressible: Counts = field(default_factory=Counts)
    # Being deleted by the collector when this run claimed them.
    collecting: int = 0
    # Listed larger than their rows say, read back with another digest or
    # size, or named by rows that disagree on the size: never rewritten.
    mismatched: int = 0
    failed: int = 0
    # Plain JSON this run left for the next one, having reached its bound.
    remaining: Counts = field(default_factory=Counts)
    # Not named by any row: the collector's.
    unreferenced: Counts = field(default_factory=Counts)
    # Keys of another shape (uploads/v1/, payloads/v1/).
    other: int = 0
    # Objects this run had to rewrite: rewritten, failed, or found mismatched
    # on reading (the progress total, so a run that rewrote none of them is
    # one the silent-sweep check flags).
    attempted: int = 0
    # The listing was walked to its end and every plain JSON object found was
    # rewritten or cannot be: a further run would find nothing to do.
    finished: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def rewrite(store: PayloadStore, key: str, size: int) -> tuple[Outcome, int]:
    """Store one object compressed (the module docstring's four steps).
    Returns what happened and the bytes the object is stored in now."""
    match = _KEY.fullmatch(key)
    if match is None:
        raise ValueError(f"{key} is not a payload key")
    digest = match.group(1)
    try:
        claim([key])
    except PayloadUnavailable:
        return "collecting", 0
    objects = store.objects
    stored = objects.read(key, size + 1)
    try:
        raw = verified_bytes(stored, size, digest)
    except PayloadUnavailable:
        logger.error("Payload object %s does not match its digest and size; left as it is", key)
        return "mismatched", len(stored)
    if is_compressed(stored):
        # A writer stored it compressed since the listing.
        return "already", len(stored)
    packed, content_type = stored_form(raw)
    if content_type == JSON_TYPE:
        return "incompressible", len(stored)
    if canonical_bytes(packed, size + 1) != raw:
        raise PayloadUnavailable(f"{key}: compressed bytes do not decode to the object")
    objects.put(key, packed, content_type)
    try:
        verified_bytes(objects.read(key, size + 1), size, digest)
    except Exception:
        # The bytes put were decoded and checked above, so this is the store
        # failing to read or keep them. Put back what was there, which needs
        # the store to accept a put that grows the object: at the quota the
        # restore can be refused, and the object stays as put, which decoded.
        logger.exception("Payload object %s did not read back compressed; restoring its JSON", key)
        objects.put(key, raw, JSON_TYPE)
        raise
    return "rewritten", len(packed)


def compress(
    store: PayloadStore,
    *,
    max_objects: int = RUN_OBJECTS,
    max_bytes: int = RUN_BYTES,
    stop: Callable[[], bool] = lambda: False,
    report: Callable[[Summary], None] = lambda summary: None,
) -> Summary:
    """One run: list the store, and rewrite the referenced objects stored as
    plain JSON until the run's bound. `stop` is asked between pages;
    `report` is given the summary after each. Outside transactions."""
    if in_transaction():
        raise RuntimeError("Payload compression cannot run inside a database transaction")
    summary = Summary()
    sizes = referenced_sizes()
    stopped = False
    for page in store.objects.listing():
        if stop():
            stopped = True
            break
        todo: list[tuple[str, int]] = []
        for key, stored_size, _ in page:
            summary.listed.add(stored_size)
            if _KEY.fullmatch(key) is None:
                summary.other += 1
                continue
            if key not in sizes:
                summary.unreferenced.add(stored_size)
                continue
            size = sizes[key]
            if size is None or stored_size > size:
                summary.mismatched += 1
            elif stored_size < size:
                summary.already.add(size)
            elif (
                summary.rewritten.objects + len(todo) >= max_objects
                or summary.rewritten.bytes + sum(s for _, s in todo) >= max_bytes
            ):
                summary.remaining.add(size)
            else:
                todo.append((key, size))
        _rewrite_all(store, todo, summary)
        report(summary)
    summary.finished = not stopped and summary.remaining.objects == 0 and summary.failed == 0
    report(summary)
    return summary


def _rewrite_all(store: PayloadStore, todo: list[tuple[str, int]], summary: Summary) -> None:
    if not todo:
        return

    def one(item: tuple[str, int]) -> tuple[Outcome, int] | None:
        try:
            return rewrite(store, *item)
        except Exception:
            logger.exception("Compressing payload object %s failed; retried next run", item[0])
            return None

    with ThreadPoolExecutor(max_workers=min(len(todo), MAX_CONNECTIONS)) as executor:
        done = list(executor.map(one, todo))
    for (_, size), result in zip(todo, done, strict=True):
        if result is None:
            summary.failed += 1
            summary.attempted += 1
            continue
        outcome, stored = result
        if outcome in ("rewritten", "mismatched"):
            summary.attempted += 1
        if outcome == "rewritten":
            summary.rewritten.add(size)
            summary.stored_after += stored
        elif outcome == "already":
            summary.already.add(size)
        elif outcome == "incompressible":
            summary.incompressible.add(size)
        elif outcome == "collecting":
            summary.collecting += 1
        else:
            summary.mismatched += 1
