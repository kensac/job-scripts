"""Collecting payload objects that no row references.

Payloads are content-addressed (core.payloads.objects), so nothing that
writes one ever deletes one: a bundle whose rows moved to another bundle, an
upload whose insert lost its conflict, a listing value a later pull replaced
and the version 1 objects no reader opens all stay in the bucket. This module
finds them and deletes them, and is the only code that deletes a payload
object other than an account deletion (tasks.account_deletion), which removes
uploads/v1/ objects and is never collected here.

What is collected: an object under payloads/v1/, v2/ or v3/ whose key no row
names (REFERENCES), last written at least `grace` ago. A bundle is one object,
so it stays while any row names any of its members. uploads/v1/ (resume PDF
parts) and any key of another shape are never touched.

Deleting is two runs apart, so a reference that appears while a run looks
cannot lose its object:

1. Mark. A run lists the store, reads every reference in one statement, and
   records each unreferenced object older than the grace period in
   payload_collection_marks. Then it arms the marks it wrote with the next
   transaction id not yet handed out.
2. Sweep. A later run takes the marks that are at least `settle` old and
   whose arming id every transaction in this database has since passed (no
   transaction that could have written a reference before the mark existed
   is still open),
   reads every reference again, releases the marks whose key is now
   referenced, moves the rest to deleting in one short transaction, deletes
   their objects, then their marks.

A writer never loses an object to a mark it could not see, because it
claims every key before a row names it (core.payloads.objects.claim, over
payload_reference_claim from migration 5b1e7c9d2f40). A claim removes the
key's mark, so the sweep leaves the object alone; a key whose mark is
already deleting is refused, and the writer gets PayloadUnavailable, which
every writer already treats as storage being down.

- PayloadStore._put claims its key before every upload.
- A writer that names an object it did not upload in the same call claims
  it itself before its write: core.payloads.listings.reference_columns,
  which reuses a reference read from a stored listing. No other writer
  reuses one: page fetches, receipts, request bundles and task job lists
  always upload what they name.

What remains is a writer that claimed before the mark was made and commits
after the sweep read the references again. That window is at least
`settle`, which is longer than any task runs; the arming horizon makes it
exact for a transaction that was already open.

There are no triggers. The first version of this had them on every
reference table; the one on listings could not be created behind a long
upsert and stopped a roll (migration 5b1e7c9d2f40), and the claims above
cover every writer without a lock on any busy table.
"""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, LiteralString

from core.payloads.backends import MAX_CONNECTIONS, Objects
from core.pool import in_transaction, statement

logger = logging.getLogger(__name__)

# The keys a collection may delete. Version 1 (gzip) has no reader and no
# reference shape (core.payloads.objects.PayloadRef), so it is never
# referenced; versions 2 and 3 are named by the rows in REFERENCES.
_COLLECTABLE = re.compile(
    r"payloads/(?:v1/sha256/([0-9a-f]{64})\.json\.gz|v([23])/sha256/([0-9a-f]{64})\.json)"
)


@dataclass(frozen=True)
class Reference:
    """One place a row names a payload object: a digest expression over a
    table, the size of the canonical JSON it names, and the version of key it
    names. Compression (core.payloads.compression) walks the same list, so
    the objects it rewrites are the ones collection keeps."""

    table: LiteralString
    digest: LiteralString
    size: LiteralString
    version: int
    where: LiteralString


# Every reference to a payload object a row can hold. A new reference shape
# is added here, and its writer claims what it names, in the same change;
# tests/test_payload_collection.py holds every bytea `*_object` column to
# this list.
REFERENCES: tuple[Reference, ...] = (
    Reference(
        "listings",
        "description_object",
        "description_object_size",
        3,
        "description_object IS NOT NULL",
    ),
    Reference("listings", "raw_object", "raw_object_size", 3, "raw_object IS NOT NULL"),
    Reference(
        "page_fetches", "content_object", "content_object_size", 3, "content_object IS NOT NULL"
    ),
    Reference(
        "batch_result_receipts",
        "response_object",
        "response_object_size",
        3,
        "response_object IS NOT NULL",
    ),
    Reference("batch_objects", "decode(sha256, 'hex')", "size", 3, "TRUE"),
    # A request row written before batch_objects names its bundle itself
    # (observability.md). None was left on production on 2026-12-09 and no
    # writer makes one; it is read here so an old row still holds its object.
    Reference(
        "batch_requests",
        "decode(snapshot_ref->>'sha256', 'hex')",
        "(snapshot_ref->>'size')::bigint",
        3,
        "object_id IS NULL AND snapshot_ref ? 'sha256'",
    ),
    # A frozen job list (api.task_jobs), a version 2 object.
    Reference(
        "tasks",
        "decode(payload->'jobs_ref'->>'sha256', 'hex')",
        "(payload->'jobs_ref'->>'size')::bigint",
        2,
        "payload ? 'jobs_ref'",
    ),
)

_VERSION: dict[int, LiteralString] = {2: "2", 3: "3"}

# One statement, so every reference is read from one snapshot. 9 to 18 s on
# production (2026-12-09) for 352,600 digests over 2.4M listings, 2.4M page
# fetches, 2.7M receipts and 1.1M tasks.
_REFERENCED: LiteralString = " UNION ".join(
    "SELECT "
    + _VERSION[r.version]
    + " AS version, "
    + r.digest
    + " AS digest FROM "
    + r.table
    + " WHERE "
    + r.where
    for r in REFERENCES
)

# Marks moved to deleting and deleted per transaction. A writer that names
# one of them in the meantime is refused until the batch is gone, so a batch
# stays small: at the 16 to 30 requests a second Garage served on 2026-10-03
# and 2026-11-26, a thousand deletes over MAX_CONNECTIONS take about a minute.
DELETE_BATCH = 1000


@dataclass
class Counts:
    objects: int = 0
    bytes: int = 0

    def add(self, size: int) -> None:
        self.objects += 1
        self.bytes += size


@dataclass
class Summary:
    """What a run found and did. In a dry run nothing is written, and
    `deleted` and `marked` say what a real run would have deleted and marked."""

    dry_run: bool
    listed: Counts = field(default_factory=Counts)
    referenced: Counts = field(default_factory=Counts)
    # Unreferenced, but written within the grace period.
    recent: Counts = field(default_factory=Counts)
    # Unreferenced and older than the grace period: marked, or already marked.
    unreferenced: Counts = field(default_factory=Counts)
    marked: Counts = field(default_factory=Counts)
    # Marks whose key was referenced again by the time the sweep looked.
    released: Counts = field(default_factory=Counts)
    deleted: Counts = field(default_factory=Counts)
    # Marks not yet old enough to sweep, or armed while a transaction that
    # is still open could have written a reference.
    waiting: Counts = field(default_factory=Counts)
    failed: int = 0
    # Keys of a shape this module does not collect (uploads/v1/, anything else).
    other: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def referenced() -> dict[int, set[bytes]]:
    """Every digest a row names, by the version of key it names."""
    found: dict[int, set[bytes]] = {2: set(), 3: set()}
    with statement() as conn:
        for row in conn.execute(_REFERENCED):
            found[row["version"]].add(bytes(row["digest"]))
    return found


# The same references with the canonical size each row names, for
# compression (core.payloads.compression), which needs a size to tell an
# object stored as its JSON from one stored compressed without reading it.
_REFERENCED_SIZES: LiteralString = " UNION ".join(
    "SELECT "
    + _VERSION[r.version]
    + " AS version, "
    + r.digest
    + " AS digest, "
    + r.size
    + " AS size FROM "
    + r.table
    + " WHERE "
    + r.where
    for r in REFERENCES
)


def key_of(version: int, digest: bytes) -> str:
    return f"payloads/v{version}/sha256/{digest.hex()}.json"


def referenced_sizes() -> dict[str, int | None]:
    """Every key a row names, with the size of the canonical JSON the rows
    say it holds, or None where rows name it with different sizes (every
    reader of such a row but one fails already; nothing here guesses which)."""
    found: dict[str, int | None] = {}
    with statement() as conn:
        for row in conn.execute(_REFERENCED_SIZES):
            key = key_of(row["version"], bytes(row["digest"]))
            size = None if row["size"] is None else int(row["size"])
            found[key] = size if found.get(key, size) == size else None
    return found


def _is_referenced(key: str, refs: dict[int, set[bytes]]) -> bool | None:
    """Whether a row names the object, or None for a key not collected."""
    match = _COLLECTABLE.fullmatch(key)
    if match is None:
        return None
    if match.group(1) is not None:
        return False
    return bytes.fromhex(match.group(3)) in refs[int(match.group(2))]


def _delete(objects: Objects, keys: list[tuple[str, int]]) -> tuple[list[tuple[str, int]], int]:
    """Delete the objects concurrently up to the store's connection pool.
    Returns those gone and how many failed."""
    if not keys:
        return [], 0

    def one(item: tuple[str, int]) -> bool:
        try:
            objects.delete(item[0])
            return True
        except Exception:
            logger.exception("Deleting payload object %s failed; retried next run", item[0])
            return False

    with ThreadPoolExecutor(max_workers=min(len(keys), MAX_CONNECTIONS)) as executor:
        done = list(executor.map(one, keys))
    gone = [item for item, ok in zip(keys, done, strict=True) if ok]
    return gone, len(keys) - len(gone)


def _forget(keys: Iterable[str]) -> None:
    with statement() as conn:
        conn.execute(
            "DELETE FROM payload_collection_marks WHERE key = ANY(%s) "
            "AND deleting_since IS NOT NULL",
            (list(keys),),
        )


def _finish_deleting(objects: Objects, summary: Summary) -> None:
    """Delete what an earlier run moved to deleting and did not finish: it
    stopped, or its store refused. Their keys are refused to writers until
    this is done."""
    with statement() as conn:
        rows = conn.execute(
            "SELECT key, size FROM payload_collection_marks WHERE deleting_since IS NOT NULL "
            "ORDER BY key"
        ).fetchall()
    for start in range(0, len(rows), DELETE_BATCH):
        batch = [(r["key"], r["size"]) for r in rows[start : start + DELETE_BATCH]]
        gone, failed = _delete(objects, batch)
        _forget(key for key, _ in gone)
        for _, size in gone:
            summary.deleted.add(size)
        summary.failed += failed


# The transactions open in this database, by id. Transaction ids are
# numbered across the server, so the oldest one still open anywhere
# (pg_snapshot_xmin) is held back by every other database's transactions: a
# parallel test worker's, or another application's sharing the server. Only a
# transaction connected to this database can write a reference here, so the
# server's open ids are narrowed to those: a session's own transaction
# (pg_stat_activity, whose backend_xid and datid every role can read) or a
# prepared one, which has no session.
_OPEN_HERE: LiteralString = (
    "SELECT open.xid::text::bigint AS xid "
    "FROM pg_snapshot_xip(pg_current_snapshot()) AS open(xid) "
    "WHERE EXISTS (SELECT 1 FROM pg_stat_activity a WHERE a.backend_xid = xid(open.xid) "
    "AND a.datid = (SELECT oid FROM pg_database WHERE datname = current_database())) "
    "OR EXISTS (SELECT 1 FROM pg_prepared_xacts p WHERE p.transaction = xid(open.xid) "
    "AND p.database = current_database())"
)


def _due(settle: datetime.timedelta) -> tuple[list[tuple[str, int]], Counts]:
    """The marks a sweep may take now, and what waits: younger than
    `settle`, unarmed, or armed while a transaction in this database that is
    still open had begun."""
    due: list[tuple[str, int]] = []
    waiting = Counts()
    with statement() as conn:
        rows = conn.execute(
            "WITH open AS (" + _OPEN_HERE + ") "
            "SELECT key, size, marked_at <= now() - %s AND armed_xmax IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM open WHERE open.xid < armed_xmax) AS due "
            "FROM payload_collection_marks WHERE deleting_since IS NULL ORDER BY key",
            (settle,),
        ).fetchall()
    for row in rows:
        if row["due"]:
            due.append((row["key"], row["size"]))
        else:
            waiting.add(row["size"])
    return due, waiting


def _sweep(
    objects: Objects,
    due: list[tuple[str, int]],
    refs: dict[int, set[bytes]],
    summary: Summary,
    stop: Callable[[], bool],
    report: Callable[[Summary], None],
) -> None:
    released = [(key, size) for key, size in due if _is_referenced(key, refs) is not False]
    doomed = [(key, size) for key, size in due if _is_referenced(key, refs) is False]
    for _, size in released:
        summary.released.add(size)
    if summary.dry_run:
        for _, size in doomed:
            summary.deleted.add(size)
        return
    if released:
        with statement() as conn:
            conn.execute(
                "DELETE FROM payload_collection_marks WHERE key = ANY(%s) "
                "AND deleting_since IS NULL",
                ([key for key, _ in released],),
            )
    for start in range(0, len(doomed), DELETE_BATCH):
        if stop():
            return
        keys = [key for key, _ in doomed[start : start + DELETE_BATCH]]
        # One short statement: a writer claiming one of these keys waits on
        # it at most this long, then is refused. A mark a writer is claiming
        # right now is locked, and skipped: the writer is about to remove it.
        with statement() as conn:
            taken = conn.execute(
                "UPDATE payload_collection_marks SET deleting_since = now() WHERE key IN ("
                "SELECT key FROM payload_collection_marks WHERE key = ANY(%s) "
                'AND deleting_since IS NULL ORDER BY key COLLATE "C" FOR UPDATE SKIP LOCKED) '
                "RETURNING key, size",
                (keys,),
            ).fetchall()
        gone, failed = _delete(objects, [(r["key"], r["size"]) for r in taken])
        _forget(key for key, _ in gone)
        for _, size in gone:
            summary.deleted.add(size)
        summary.failed += failed
        report(summary)


def _mark(
    objects: Objects,
    refs: dict[int, set[bytes]],
    grace: datetime.timedelta,
    summary: Summary,
    stop: Callable[[], bool],
    report: Callable[[Summary], None],
) -> None:
    cutoff = datetime.datetime.now(datetime.UTC) - grace
    for page in objects.listing():
        if stop():
            return
        candidates = []
        for key, size, written in page:
            summary.listed.add(size)
            held = _is_referenced(key, refs)
            if held is None:
                summary.other += 1
            elif held:
                summary.referenced.add(size)
            elif written > cutoff:
                summary.recent.add(size)
            else:
                summary.unreferenced.add(size)
                candidates.append((key, size, written))
        if not candidates:
            continue
        if summary.dry_run:
            with statement() as conn:
                known = {
                    row["key"]
                    for row in conn.execute(
                        "SELECT key FROM payload_collection_marks WHERE key = ANY(%s)",
                        ([key for key, _, _ in candidates],),
                    )
                }
            for key, size, _ in candidates:
                if key not in known:
                    summary.marked.add(size)
        else:
            with statement() as conn:
                new = conn.execute(
                    "INSERT INTO payload_collection_marks (key, size, last_modified) "
                    "SELECT * FROM unnest(%s::text[], %s::bigint[], %s::timestamptz[]) "
                    "ON CONFLICT (key) DO NOTHING RETURNING size",
                    tuple(map(list, zip(*candidates, strict=True))),
                ).fetchall()
            for row in new:
                summary.marked.add(row["size"])
        report(summary)


def _arm() -> None:
    """Arm every mark written so far with the next transaction id not yet
    handed out. Its own statement, after the marks committed: any
    transaction that ran its claim before a mark existed has an id below
    it, so once no transaction open in this database is below it, every
    reference such a transaction wrote is committed and visible to the
    sweep."""
    with statement() as conn:
        conn.execute(
            "UPDATE payload_collection_marks "
            "SET armed_xmax = pg_snapshot_xmax(pg_current_snapshot())::text::bigint "
            "WHERE armed_xmax IS NULL"
        )


def collect(
    objects: Objects,
    *,
    grace: datetime.timedelta,
    settle: datetime.timedelta,
    dry_run: bool,
    stop: Callable[[], bool] = lambda: False,
    report: Callable[[Summary], None] = lambda summary: None,
) -> Summary:
    """One run: finish interrupted deletes, sweep the marks that are due,
    then mark what is unreferenced now (the module docstring has the
    protocol). A dry run writes and deletes nothing and reports what a real
    run would do. `stop` is asked between batches and pages; `report` is
    given the summary as it grows. Outside transactions."""
    if in_transaction():
        raise RuntimeError("Payload collection cannot run inside a database transaction")
    summary = Summary(dry_run=dry_run)
    if not dry_run:
        _finish_deleting(objects, summary)
    # The due marks are read before the references, so the references are
    # read after every transaction the arming waited for has committed.
    due, summary.waiting = _due(settle)
    refs = referenced()
    _sweep(objects, due, refs, summary, stop, report)
    _mark(objects, refs, grace, summary, stop, report)
    if not dry_run:
        _arm()
    report(summary)
    return summary
