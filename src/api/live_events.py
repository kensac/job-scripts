"""The live feeds: Postgres notifications served to open pages as
server-sent events.

Each API process holds ONE listening connection (Listener) and fans what it
hears out to its open streams in memory (Hub), so a thousand open pages cost
one database connection, not a thousand. A notification names a kind and ids
(api.events); the listener reads the rows once per batch, only for a feed
someone is watching, and every matching stream gets the same frame.

Two feeds:
- a person's own (`user:<id>`): their tasks and their board rows, at
  /v1/events;
- the admin feed (`admin`): every task, at /v1/admin/events.

What a client reads (the contract every frontend builds against):
- A message (no `event:` line) carries one event as JSON:
  `{"type": "task", "task": {...}}`,
  `{"type": "board_row", ...}` or `{"type": "board_rows", ...}`.
- `event: ready` is sent once on every connection, after any replayed
  events, with `{"resumed": true|false}`. `resumed: false` means events may
  have been missed (a first connection, a reconnect this process cannot
  replay): the client re-reads whatever it keeps from events.
- Every frame has an `id:`. A reconnect that sends it back as
  `Last-Event-ID` (EventSource does) is replayed from this process's last
  REPLAY_SECONDS when nothing it needs has been dropped; otherwise it gets
  `resumed: false`. Another process, or this one after its listener
  reconnected, never resumes, because the ids are per listening session.
- A person holds at most STREAMS_PER_PERSON streams in one process; one
  more is refused with 429 and a Retry-After, and the client tries again
  later as after any failed connect.
- The server may end a stream at any time (a slow reader, a restart, the
  listener losing its connection). The client reconnects; EventSource does
  so on its own after the `retry:` the stream sets.
- A comment line every HEARTBEAT_SECONDS keeps an idle stream open through
  proxies. The response asks proxies not to buffer or transform it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import signal
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from api import db, events, metrics
from api.board.person_state import board_rows
from core import pool
from core.connection_settings import connect_kwargs

logger = logging.getLogger(__name__)

# LISTEN needs a session: a transaction pooler hands the connection back
# after each statement and the notifications go to whoever holds it next.
# NOTIFY is a statement and works through one, so only the listener needs a
# direct URL. Read here, not in core.pool, because nothing else uses it.
LISTEN_URL_VARIABLE = "JOBTRACKER_LISTEN_DATABASE_URL"
_LISTEN_URL_SET = os.environ.get("JOBTRACKER_LISTEN_DATABASE_URL", "")
LISTEN_DATABASE_URL = _LISTEN_URL_SET or pool.DATABASE_URL

# An idle stream sends a comment this often. Idle cuts in front of an API are
# commonly 60 s (nginx's proxy_read_timeout) or 100 s (Cloudflare); a quarter
# of the shorter survives a late tick. The listener checks its own connection
# on the same beat.
HEARTBEAT_SECONDS = 15.0

# How long a browser waits before reconnecting a stream that ended. 3 s is
# what browsers use when told nothing; stated so every browser waits the same.
RETRY_MS = 3000

# How far back a reconnect can be replayed. A reconnect follows a drop by
# RETRY_MS, or by a heartbeat or two when a proxy cut a stalled stream; a
# minute covers those with room. A client away longer re-reads, which is
# always correct, so this trades memory for avoided re-reads and nothing else.
REPLAY_SECONDS = 60.0

# Bytes held for one stream whose reader is behind. Frames leave as one write
# whenever the socket takes more, so the queue grows only behind a reader that
# is not keeping up; past this the stream is ended, and the client reconnects
# and re-reads. The largest burst measured, 4,655 tasks enqueued in one minute
# (2026-12-04) at about 600 bytes a task frame (7 days to 2026-12-05, p99 704),
# is about 2.8 MB, so a reader that is merely slow is not cut. A stalled
# stream holds this plus one write the server's transport took.
STREAM_QUEUE_BYTES = 4 * 1024 * 1024

# The listener's reconnect backoff: from a second, doubling, to a minute.
RECONNECT_FIRST_SECONDS = 1.0
RECONNECT_MAX_SECONDS = 60.0

# How long the listener waits to hear its own probe before saying it cannot.
# A notification is delivered at commit, so anything this slow is not latency.
PROBE_SECONDS = 10.0

# Streams one person may hold open at once in one API process, across both
# feeds. The web app shares one stream per feed per tab, so this is about a
# dozen tabs on both feeds, more than a person keeps open; past it a client
# is looping or a script is holding streams, and each stream holds a socket
# and up to STREAM_QUEUE_BYTES. The refusal is a 429, which a client treats
# like any failed connect: it waits and tries again.
STREAMS_PER_PERSON = 24

ADMIN = "admin"


class TooManyStreams(Exception):
    """This person already holds STREAMS_PER_PERSON streams here."""


def user_scope(user_id: int) -> str:
    return f"user:{user_id}"


def _frame(data: str, *, ident: str, event: str | None = None) -> str:
    head = f"id: {ident}\n" + (f"event: {event}\n" if event else "")
    return f"{head}data: {data}\n\n"


class Stream:
    """One open response's queue of frames."""

    def __init__(self, scope: str, holder: int | None = None) -> None:
        self.scope = scope
        self.holder = holder
        self._frames: deque[str] = deque()
        self._queued = 0
        self._wake = asyncio.Event()
        self.ended = False
        self.task: asyncio.Task[Any] | None = None

    def offer(self, frame: str) -> None:
        if self.ended:
            return
        if self._queued + len(frame) > STREAM_QUEUE_BYTES:
            metrics.LIVE_STREAMS_CUT.inc()
            self.end(drop=True)
            return
        self._frames.append(frame)
        self._queued += len(frame)
        self._wake.set()

    def end(self, *, drop: bool = False) -> None:
        """Stop the stream: the response finishes after what is queued, or
        at once with `drop`. A response stuck in a write to a reader that
        stopped reading is cancelled after a heartbeat."""
        self.ended = True
        if drop:
            self._frames.clear()
            self._queued = 0
        self._wake.set()
        task = self.task
        if task is not None and not task.done():
            task.get_loop().call_later(HEARTBEAT_SECONDS, task.cancel)

    async def next(self, timeout: float) -> list[str] | None:
        """The frames queued, an empty list when `timeout` passed with none,
        or None once the stream has ended and nothing is left."""
        if not self._frames and not self.ended:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout)
        self._wake.clear()
        if not self._frames:
            return None if self.ended else []
        frames = list(self._frames)
        self._frames.clear()
        self._queued = 0
        return frames


@dataclass(frozen=True)
class _Kept:
    seq: int
    at: float
    scope: str
    frame: str


class Hub:
    """The streams of one process and the frames they can be replayed.

    Touched only from the event loop, so its steps need no lock: a stream is
    registered and its replay taken in one step, with no frame between."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._streams: dict[str, set[Stream]] = {}
        self._left_at: dict[str, float] = {}
        self._kept: deque[_Kept] = deque()
        # Open streams per person, for STREAMS_PER_PERSON.
        self._held: dict[int, int] = {}
        # Kept beside _streams so a metrics scrape, on its own thread, reads
        # an int rather than iterating a dict the loop is changing.
        self._open = 0
        self.closing = False
        self._begin()

    def _begin(self) -> None:
        self.epoch = secrets.token_hex(4)
        self.seq = 0
        self._kept.clear()
        # The newest seq evicted from the replay window.
        self._evicted_through = 0
        # Per feed, the seq that stood when an event for it was not kept.
        self._skipped_through: dict[str, int] = {}

    def restart(self) -> None:
        """Begin a new listening session: what came before cannot be
        replayed, so every stream ends and its client re-reads."""
        self._begin()
        for streams in list(self._streams.values()):
            for stream in list(streams):
                stream.end()

    def close_all(self) -> None:
        """The process is stopping: end every stream, refuse new ones, so a
        server waiting for its responses to finish is not held open."""
        self.closing = True
        self.restart()

    def wants(self, scope: str) -> bool:
        """Whether an event for this feed should be kept: a stream is open,
        or one left recently enough to come back for it."""
        if self._streams.get(scope):
            return True
        left = self._left_at.get(scope)
        return left is not None and self._clock() - left <= REPLAY_SECONDS

    def skip(self, scope: str) -> None:
        """An event for this feed was not kept; no earlier id resumes it."""
        self._skipped_through[scope] = self.seq
        self._left_at.pop(scope, None)

    def lose(self, scopes: set[str]) -> None:
        """Events for these feeds could not be served: their streams end and
        no earlier id resumes them, so their clients re-read. Other feeds go
        on as they were."""
        for scope in scopes:
            self.skip(scope)
            for stream in list(self._streams.get(scope, ())):
                stream.end()

    def deliver(self, scope: str, event: dict[str, Any]) -> None:
        if not self.wants(scope):
            self.skip(scope)
            return
        self.seq += 1
        frame = _frame(json.dumps(event, default=str), ident=f"{self.epoch}.{self.seq}")
        now = self._clock()
        self._kept.append(_Kept(self.seq, now, scope, frame))
        self._evict(now)
        for stream in list(self._streams.get(scope, ())):
            stream.offer(frame)

    def _evict(self, now: float) -> None:
        while self._kept and now - self._kept[0].at > REPLAY_SECONDS:
            self._evicted_through = self._kept.popleft().seq
        # A departure older than the window wants nothing kept, and a skip
        # before the eviction point refuses no id the eviction does not.
        for scope in [s for s, at in self._left_at.items() if now - at > REPLAY_SECONDS]:
            del self._left_at[scope]
        for scope in [s for s, n in self._skipped_through.items() if n < self._evicted_through]:
            del self._skipped_through[scope]

    def _resumes(self, scope: str, last_event_id: str | None) -> int | None:
        """The seq to replay after, or None when the gap cannot be replayed."""
        if not last_event_id:
            return None
        epoch, _, number = last_event_id.strip().partition(".")
        if epoch != self.epoch or not number.isdigit():
            return None
        seen = int(number)
        if seen > self.seq or seen < self._evicted_through:
            return None
        if self._skipped_through.get(scope, -1) >= seen:
            return None
        return seen

    def open(
        self, scope: str, last_event_id: str | None, holder: int | None = None
    ) -> tuple[Stream, str]:
        """Register a stream, and the first chunk to send it: the replayed
        frames, then `ready`. `holder` is the person it is for; one who
        already holds STREAMS_PER_PERSON streams is refused."""
        if holder is not None and self._held.get(holder, 0) >= STREAMS_PER_PERSON:
            raise TooManyStreams
        stream = Stream(scope, holder)
        if self.closing:
            stream.ended = True
        self._evict(self._clock())
        seen = self._resumes(scope, last_event_id)
        replay = (
            [k.frame for k in self._kept if k.seq > seen and k.scope == scope]
            if seen is not None
            else []
        )
        self._streams.setdefault(scope, set()).add(stream)
        self._open += 1
        if holder is not None:
            self._held[holder] = self._held.get(holder, 0) + 1
        self._left_at.pop(scope, None)
        ready = _frame(
            json.dumps({"resumed": seen is not None}),
            ident=f"{self.epoch}.{self.seq}",
            event="ready",
        )
        return stream, f"retry: {RETRY_MS}\n\n" + "".join(replay) + ready

    def close(self, stream: Stream) -> None:
        streams = self._streams.get(stream.scope)
        if streams is None or stream not in streams:
            return
        streams.discard(stream)
        self._open -= 1
        if stream.holder is not None:
            left = self._held[stream.holder] - 1
            if left:
                self._held[stream.holder] = left
            else:
                del self._held[stream.holder]
        if not streams:
            del self._streams[stream.scope]
            self._left_at[stream.scope] = self._clock()

    def open_streams(self) -> int:
        return self._open


HUB = Hub()
metrics.LIVE_STREAMS.set_function(HUB.open_streams)

# Asks proxies and browsers to pass the stream through as it is written:
# no caching, no transformation (compression buffers), and no buffering in
# nginx, which honours X-Accel-Buffering per response.
STREAM_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
}


class EventStreamResponse(Response):
    """The ASGI response for one stream: the first chunk, then frames as
    they come and a comment when idle, until the client leaves or the stream
    ends. The client leaving is watched on `receive`, because a server may
    accept writes to a closed connection without saying so."""

    media_type = "text/event-stream"

    def __init__(self, hub: Hub, stream: Stream, first: str) -> None:
        # As StreamingResponse does: no body, so no Content-Length.
        self.status_code = 200
        self.background = None
        self.init_headers(STREAM_HEADERS)
        self.hub, self.stream, self.first = hub, stream, first

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        pump = asyncio.create_task(self._pump(send))
        self.stream.task = pump
        watch = asyncio.create_task(self._watch(receive))
        try:
            await asyncio.wait({pump, watch}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            pump.cancel()
            watch.cancel()
            await asyncio.gather(pump, watch, return_exceptions=True)
            self.hub.close(self.stream)
        if not pump.cancelled() and (failed := pump.exception()) is not None:
            if not isinstance(failed, OSError):
                raise failed

    async def _pump(self, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": self.raw_headers})
        await send({"type": "http.response.body", "body": self.first.encode(), "more_body": True})
        while (frames := await self.stream.next(HEARTBEAT_SECONDS)) is not None:
            body = "".join(frames) if frames else ":\n\n"
            await send({"type": "http.response.body", "body": body.encode(), "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    @staticmethod
    async def _watch(receive: Receive) -> None:
        while (await receive())["type"] != "http.disconnect":
            pass


def _where(url: str) -> str:
    """host:port/dbname of a connection string, without its credentials."""
    parts = conninfo_to_dict(url)
    return f"{parts.get('host', 'localhost')}:{parts.get('port', 5432)}/{parts.get('dbname', '')}"


def _read_tasks(ids: list[int]) -> dict[int, dict[str, Any]]:
    rows = db.query(
        f"SELECT {events.TASK_EVENT_COLUMNS} FROM tasks WHERE id = ANY(%s)",
        (ids,),
    )
    return {r["id"]: r for r in rows}


def _read_boards(wanted: dict[int, set[int]]) -> dict[int, dict[int, dict]]:
    return {user: board_rows(user, sorted(ids)) for user, ids in wanted.items()}


class Listener:
    """The process's one listening connection, feeding HUB."""

    def __init__(self, hub: Hub, url: str) -> None:
        self.hub = hub
        self.url = url
        self._probe: str | None = None
        self._heard = asyncio.Event()

    async def run(self) -> None:
        delay = RECONNECT_FIRST_SECONDS
        while True:
            self._heard.clear()
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except Exception:
                # A session that worked starts the backoff over; one that
                # never did (the database is down) keeps doubling it.
                if self._heard.is_set():
                    delay = RECONNECT_FIRST_SECONDS
                logger.exception(
                    "live events: the listening connection failed; reconnecting in %.0f s", delay
                )
            # Whatever was published while nobody listened is gone.
            self.hub.restart()
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_SECONDS)

    async def _session(self) -> None:
        async with await psycopg.AsyncConnection.connect(
            self.url,
            autocommit=True,
            connect_timeout=int(HEARTBEAT_SECONDS),
            **connect_kwargs(),
        ) as conn:
            await conn.execute(sql.SQL("LISTEN {}").format(sql.Identifier(events.CHANNEL)))
            self.hub.restart()
            inbox: asyncio.Queue[str] = asyncio.Queue()
            self._probe = secrets.token_hex(8)
            async with asyncio.TaskGroup() as group:
                group.create_task(self._read(conn, inbox))
                group.create_task(self._process(inbox))
                group.create_task(self._check_probe(self._probe))

    @staticmethod
    async def _read(conn: psycopg.AsyncConnection[Any], inbox: asyncio.Queue[str]) -> None:
        while True:
            async for notification in conn.notifies(timeout=HEARTBEAT_SECONDS):
                inbox.put_nowait(notification.payload)
            # A connection that died raises here, or times out when the peer
            # vanished without a reset and the kernel would wait minutes.
            await asyncio.wait_for(conn.execute("SELECT 1"), HEARTBEAT_SECONDS)

    async def _check_probe(self, token: str) -> None:
        await asyncio.to_thread(events.notify_probe, token)
        try:
            await asyncio.wait_for(self._heard.wait(), PROBE_SECONDS)
        except TimeoutError:
            logger.error(
                "live events: the listening connection (%s) did not hear a notification "
                "sent through DATABASE_URL within %.0f s. LISTEN needs a session "
                "connection to the same database: behind a transaction pooler, set %s "
                "to a direct or session-mode URL. Open pages will not update live.",
                _where(self.url),
                PROBE_SECONDS,
                LISTEN_URL_VARIABLE,
            )
            return
        logger.info("live events: listening on %s", _where(self.url))

    async def _process(self, inbox: asyncio.Queue[str]) -> None:
        while True:
            batch = [await inbox.get()]
            while not inbox.empty():
                batch.append(inbox.get_nowait())
            await self.handle(batch)

    async def handle(self, payloads: list[str]) -> None:
        """Serve one batch of notifications, in the order they came. The
        rows are read once for the batch, and only for a watched feed."""
        notes: list[dict[str, Any]] = []
        for payload in payloads:
            note = _parse(payload)
            if note is None:
                logger.warning("live events: ignored a notification of no known shape")
            elif note["kind"] == "probe":
                if note.get("token") == self._probe:
                    self._heard.set()
            else:
                notes.append(note)
        tasks: list[int] = []
        boards: dict[int, set[int]] = {}
        for note in notes:
            kind = note.get("kind")
            if kind == "task" and self._wanted(_task_scopes(note)):
                tasks.append(int(note["id"]))
            elif kind in ("board_row", "board_rows") and self._wanted([_board_scope(note)]):
                ids = [note["job_id"]] if kind == "board_row" else note["job_ids"]
                boards.setdefault(int(note["user_id"]), set()).update(int(i) for i in ids)
        if not tasks and not boards:
            return
        try:
            task_rows = await asyncio.to_thread(_read_tasks, tasks) if tasks else {}
            board_state = await asyncio.to_thread(_read_boards, boards) if boards else {}
        except Exception:
            logger.exception("live events: could not read the rows a batch names")
            self.hub.lose(_scopes(notes))
            return
        self._serve(notes, task_rows, board_state)

    def _wanted(self, scopes: list[str]) -> bool:
        wanted = False
        for scope in scopes:
            if self.hub.wants(scope):
                wanted = True
            else:
                self.hub.skip(scope)
        return wanted

    def _serve(
        self,
        notes: list[dict[str, Any]],
        task_rows: dict[int, dict[str, Any]],
        board_state: dict[int, dict[int, dict]],
    ) -> None:
        # A task named twice in a batch is served once, at its last place:
        # the row read is its latest state.
        last = {int(n["id"]): i for i, n in enumerate(notes) if n.get("kind") == "task"}
        for i, note in enumerate(notes):
            kind = note.get("kind")
            if kind == "task":
                row = task_rows.get(int(note["id"]))
                if row is None or last[int(note["id"])] != i:
                    continue
                event = events.task_event(row)
                for scope in _task_scopes(note):
                    self.hub.deliver(scope, event)
            elif kind == "board_row":
                user = int(note["user_id"])
                if user not in board_state:
                    continue
                job_id = int(note["job_id"])
                row = board_state[user].get(job_id, {})
                self.hub.deliver(_board_scope(note), events.board_row_event(job_id, row))
            elif kind == "board_rows":
                user = int(note["user_id"])
                if user not in board_state:
                    continue
                for event in _bulk_events(note, board_state[user]):
                    self.hub.deliver(_board_scope(note), event)


def _parse(payload: str) -> dict[str, Any] | None:
    """A notification as api.events sends it, ids as ints, or None for
    anything else on the channel, so a stray NOTIFY cannot fail the batch."""
    try:
        note = json.loads(payload)
        kind = note["kind"]
        if kind == "task":
            user = note.get("user_id")
            return {
                "kind": kind,
                "id": int(note["id"]),
                "user_id": None if user is None else int(user),
            }
        if kind == "board_row":
            return {"kind": kind, "user_id": int(note["user_id"]), "job_id": int(note["job_id"])}
        if kind == "board_rows":
            return {
                "kind": kind,
                "user_id": int(note["user_id"]),
                "job_ids": [int(i) for i in note["job_ids"]],
                "fields": [f for f in note.get("fields", []) if f in events.BOARD_FIELDS],
            }
        if kind == "probe":
            return {"kind": kind, "token": note.get("token")}
    except ValueError, TypeError, KeyError:
        pass
    return None


def _scopes(notes: list[dict[str, Any]]) -> set[str]:
    return {
        scope
        for note in notes
        for scope in (_task_scopes(note) if note["kind"] == "task" else [_board_scope(note)])
    }


def _task_scopes(note: dict[str, Any]) -> list[str]:
    user = note.get("user_id")
    return [ADMIN] if user is None else [ADMIN, user_scope(int(user))]


def _board_scope(note: dict[str, Any]) -> str:
    return user_scope(int(note["user_id"]))


def _bulk_events(note: dict[str, Any], rows: dict[int, dict]) -> list[dict[str, Any]]:
    """The rows a bulk write named, grouped by the values of the fields it
    carried as they now stand: one event per group, which is one event
    unless a later write moved some of them."""
    fields = [f for f in note.get("fields", []) if f in events.BOARD_FIELDS]
    groups: dict[tuple[Any, ...], list[int]] = {}
    for raw in note["job_ids"]:
        job_id = int(raw)
        row = rows.get(job_id)
        if row is None:
            continue
        key = tuple(row.get(f) for f in fields)
        groups.setdefault(key, []).append(job_id)
    return [
        events.board_rows_event(ids, dict(zip(fields, key, strict=True)))
        for key, ids in groups.items()
    ]


_listener_task: asyncio.Task[None] | None = None


def _end_streams_on_exit(loop: asyncio.AbstractEventLoop) -> None:
    """End every stream when the server is told to stop. A server waits for
    open responses before it shuts down, and a stream never finishes on its
    own, so without this a roll waits out its kill timeout. The server's own
    handler still runs after."""
    if threading.current_thread() is not threading.main_thread():
        return
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous = signal.getsignal(signum)
        if not callable(previous):
            continue

        def chained(number: int, frame: Any, previous: Callable[..., Any] = previous) -> None:
            loop.call_soon_threadsafe(HUB.close_all)
            previous(number, frame)

        signal.signal(signum, chained)


async def start() -> None:
    """Start this process's listener. Called once from the API's lifespan."""
    global _listener_task
    HUB.closing = False
    source = LISTEN_URL_VARIABLE if _LISTEN_URL_SET else "DATABASE_URL"
    logger.info(
        "live events: LISTEN on %s (from %s). LISTEN needs a session connection; "
        "if DATABASE_URL goes through a transaction pooler, set %s to a direct URL.",
        _where(LISTEN_DATABASE_URL),
        source,
        LISTEN_URL_VARIABLE,
    )
    _listener_task = asyncio.create_task(Listener(HUB, LISTEN_DATABASE_URL).run())
    _end_streams_on_exit(asyncio.get_running_loop())


async def stop() -> None:
    HUB.close_all()
    if _listener_task is not None:
        _listener_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _listener_task
