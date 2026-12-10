"""The live feeds: what a publish reaches, who receives it, and what a
reconnect gets back (api.events, api.live_events, api.routers.live)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import pytest_asyncio

from api import db, events, live_events, queue
from api.live_events import ADMIN, Hub, Listener, user_scope
from core import pool
from tests.auth_support import auth_headers
from tests.client_support import client as client
from tests.factories import make_board_row, make_job, make_user


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _messages(chunk: str) -> list[dict[str, Any]]:
    """The events in a chunk of the stream, `ready` included as its own
    type, in order."""
    out = []
    for block in chunk.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "data" not in lines:
            continue
        data = json.loads(lines["data"])
        if lines.get("event") == "ready":
            data = {"type": "ready", **data}
        out.append({"id": lines.get("id"), **data})
    return out


def _queued(stream: live_events.Stream) -> list[dict[str, Any]]:
    return _messages("".join(stream._frames))


def _event(n: int) -> dict[str, Any]:
    return {"type": "task", "task": {"id": n}}


def test_a_feed_receives_only_its_own_events():
    hub = Hub()
    mine, _ = hub.open(user_scope(1), None)
    theirs, _ = hub.open(user_scope(2), None)
    admin, _ = hub.open(ADMIN, None)
    hub.deliver(user_scope(2), _event(2))
    hub.deliver(ADMIN, _event(3))
    hub.deliver(user_scope(1), _event(1))
    assert [m["task"]["id"] for m in _queued(mine)] == [1]
    assert [m["task"]["id"] for m in _queued(theirs)] == [2]
    assert [m["task"]["id"] for m in _queued(admin)] == [3]


def test_a_reconnect_inside_the_window_is_replayed_what_it_missed():
    clock = Clock()
    hub = Hub(clock)
    stream, first = hub.open(user_scope(1), None)
    ready = _messages(first)[-1]
    assert ready == {"id": ready["id"], "type": "ready", "resumed": False}
    hub.deliver(user_scope(1), _event(1))
    seen = _queued(stream)[-1]["id"]
    hub.close(stream)
    clock.now += live_events.REPLAY_SECONDS / 2
    hub.deliver(user_scope(1), _event(2))
    hub.deliver(user_scope(2), _event(99))
    hub.deliver(user_scope(1), _event(3))

    _, first = hub.open(user_scope(1), seen)
    got = _messages(first)
    assert [m["task"]["id"] for m in got if m["type"] == "task"] == [2, 3]
    assert got[-1]["type"] == "ready" and got[-1]["resumed"] is True
    # The ready id is the newest, so a drop right after it resumes from there.
    assert got[-1]["id"] == f"{hub.epoch}.{hub.seq}"


def test_a_reconnect_that_cannot_be_replayed_is_told_to_reread():
    clock = Clock()
    hub = Hub(clock)
    # Another process, or a made-up id.
    for other in ("0000.0", "garbage", f"{hub.epoch}.999"):
        stream, first = hub.open(user_scope(1), other)
        assert _messages(first)[-1]["resumed"] is False
        hub.close(stream)

    # Away longer than the window: the feed stopped being kept, so an event
    # in the gap was dropped and the old id cannot vouch for the gap.
    hub = Hub(clock)
    stream, first = hub.open(user_scope(1), None)
    seen = _messages(first)[-1]["id"]
    hub.close(stream)
    clock.now += live_events.REPLAY_SECONDS + 1
    hub.deliver(user_scope(1), _event(1))
    _, first = hub.open(user_scope(1), seen)
    assert _messages(first)[-1]["resumed"] is False

    # Kept, but evicted from the window by another feed's traffic.
    hub = Hub(clock)
    held, _ = hub.open(ADMIN, None)
    stream, first = hub.open(user_scope(1), None)
    hub.deliver(user_scope(1), _event(1))
    seen = _queued(stream)[-1]["id"]
    hub.close(stream)
    hub.deliver(user_scope(1), _event(2))
    clock.now += live_events.REPLAY_SECONDS + 1
    hub.deliver(ADMIN, _event(3))
    _, first = hub.open(user_scope(1), seen)
    assert _messages(first)[-1]["resumed"] is False
    assert held is not None

    # The listener reconnected: a new session, nothing before it replays.
    hub = Hub(clock)
    stream, first = hub.open(user_scope(1), None)
    seen = _messages(first)[-1]["id"]
    hub.restart()
    assert stream.ended
    hub.close(stream)
    _, first = hub.open(user_scope(1), seen)
    assert _messages(first)[-1]["resumed"] is False


@pytest.mark.asyncio
async def test_a_reader_that_falls_behind_is_cut_and_a_reader_that_keeps_up_is_not():
    hub = Hub()
    slow, _ = hub.open(ADMIN, None)
    frame = {"type": "task", "task": {"pad": "x" * 1000}}
    for _ in range(live_events.STREAM_QUEUE_BYTES // 1000 + 1):
        hub.deliver(ADMIN, frame)
    assert slow.ended and await slow.next(0) is None

    hub = Hub()
    reader, _ = hub.open(ADMIN, None)
    for _ in range(3 * live_events.STREAM_QUEUE_BYTES // 1000):
        hub.deliver(ADMIN, frame)
        if len(reader._frames) > 100:
            assert await reader.next(0)
    assert not reader.ended


def test_bulk_notifications_fit_under_the_notify_limit_and_carry_every_id():
    ids = list(range(10_000_000, 10_006_000))
    payloads = events._board_rows_notifications(7, ids, ["status", "hidden"])
    assert len(payloads) > 1
    assert all(len(p.encode()) < events.NOTIFY_LIMIT for p in payloads)
    assert [i for p in payloads for i in json.loads(p)["job_ids"]] == ids


async def _until(stream: live_events.Stream, n: int, timeout: float = 10.0) -> list[dict]:
    got: list[dict] = []
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while len(got) < n:
        left = deadline - loop.time()
        assert left > 0, f"got {got}"
        frames = await stream.next(left)
        if frames:
            got.extend(_messages("".join(frames)))
    return got


@pytest_asyncio.fixture
async def listening():
    hub = Hub()
    listener = Listener(hub, pool.DATABASE_URL)
    task = asyncio.create_task(listener.run())
    await asyncio.wait_for(listener._heard.wait(), 10)
    yield hub
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_a_task_reaches_the_admin_feed_and_its_owner_and_no_one_else(listening):
    hub = listening
    owner, other = make_user(), make_user()
    admin, _ = hub.open(ADMIN, None)
    mine, _ = hub.open(user_scope(owner), None)
    theirs, _ = hub.open(user_scope(other), None)

    task_id = await asyncio.to_thread(
        queue.enqueue, "draft_application", {"user_id": owner, "job_id": 41}
    )
    unowned = await asyncio.to_thread(queue.enqueue, "ingest_source", {"source": "acme"})

    got = await _until(admin, 2)
    assert [m["task"]["id"] for m in got] == [task_id, unowned]
    (event,) = await _until(mine, 1)
    assert event["task"]["user_id"] == owner and event["task"]["job_id"] == 41
    assert event["task"]["status"] == "pending"
    await asyncio.sleep(0.2)
    assert not theirs._frames


@pytest.mark.asyncio
async def test_a_push_inside_a_transaction_arrives_at_commit_and_never_on_rollback(listening):
    hub = listening
    admin, _ = hub.open(ADMIN, None)

    def rolled_back() -> int:
        task_id = 0
        with pytest.raises(RuntimeError), db.transaction():
            task_id = queue.enqueue("ingest_source", {"source": "gone"}) or 0
            raise RuntimeError
        return task_id

    def committed() -> int:
        with db.transaction():
            return queue.enqueue("ingest_source", {"source": "kept"}) or 0

    await asyncio.to_thread(rolled_back)
    kept = await asyncio.to_thread(committed)
    (event,) = await _until(admin, 1)
    assert event["task"]["id"] == kept and event["task"]["source"] == "kept"


@pytest.mark.asyncio
async def test_a_board_row_is_served_as_it_stands_whatever_its_size(listening):
    hub = listening
    user = make_user()
    job = make_job()
    # A status NOTIFY could not carry: the notification names the row and
    # the listener reads it.
    status = "x" * (events.NOTIFY_LIMIT * 2)
    make_board_row(user, job, status=status)
    feed, _ = hub.open(user_scope(user), None)

    await asyncio.to_thread(events.publish_board_row, user, job)
    (event,) = await _until(feed, 1)
    assert event == {
        "id": event["id"],
        "type": "board_row",
        "job_id": job,
        "status": status,
        "date_applied": None,
        "hidden": False,
    }


@pytest.mark.asyncio
async def test_a_bulk_patch_arrives_as_its_ids_and_the_fields_it_carried(listening):
    hub = listening
    user = make_user()
    jobs = [make_job() for _ in range(3)]
    for job in jobs:
        make_board_row(user, job, status="Applied")
    feed, _ = hub.open(user_scope(user), None)

    await asyncio.to_thread(events.publish_board_rows, user, jobs, {"status": "Applied"})
    (event,) = await _until(feed, 1)
    assert event["type"] == "board_rows"
    assert sorted(event["job_ids"]) == sorted(jobs)
    assert event["status"] == "Applied"
    # Not carried by the patch, so not reported.
    assert event["hidden"] is None and event["date_applied"] is None


@pytest.mark.asyncio
async def test_a_feed_nobody_watches_is_not_read(listening, monkeypatch):
    hub = listening
    reads: list[list[int]] = []
    real = live_events._read_tasks
    monkeypatch.setattr(live_events, "_read_tasks", lambda ids: reads.append(ids) or real(ids))
    owner = make_user()
    await asyncio.to_thread(queue.enqueue, "draft_application", {"user_id": owner})
    await asyncio.sleep(0.5)
    assert reads == []
    admin, _ = hub.open(ADMIN, None)
    task_id = await asyncio.to_thread(queue.enqueue, "draft_application", {"user_id": owner})
    (event,) = await _until(admin, 1)
    assert event["task"]["id"] == task_id and reads == [[task_id]]


async def _get(
    path: str, headers: dict[str, str], *, events_before_leaving: int = 0, method: str = "GET"
) -> tuple:
    """GET a feed through the whole application, as the server would run
    it, and leave once `ready` and the given number of events arrived."""
    path, _, query = path.partition("?")
    from api.app import app

    started: dict[str, Any] = {}
    body = ""
    left = asyncio.Event()

    async def receive() -> dict:
        await left.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        nonlocal body
        if message["type"] == "http.response.start":
            started.update(message)
        elif message["type"] == "http.response.body":
            body += message.get("body", b"").decode()
            msgs = _messages(body)
            if any(m["type"] == "ready" for m in msgs) and (
                sum(m["type"] != "ready" for m in msgs) >= events_before_leaving
            ):
                left.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": query.encode(),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }
    await asyncio.wait_for(app(scope, receive, send), 20)
    return started.get("status"), dict(started.get("headers", [])), _messages(body)


@pytest.mark.asyncio
async def test_the_feeds_answer_only_the_caller_they_are_for():
    person = auth_headers("live-person", "p@example.test", ["internal-testers"])
    admin = auth_headers("live-admin", "a@example.test", ["jobtracker-admins"])

    status, headers, got = await _get("/v1/events", person)
    assert status == 200
    assert headers[b"content-type"].startswith(b"text/event-stream")
    assert headers[b"cache-control"] == b"no-cache, no-transform"
    assert b"content-length" not in headers
    assert got[-1]["type"] == "ready"

    status, _, _ = await _get("/v1/admin/events", person)
    assert status == 403
    status, _, _ = await _get("/v1/events", {})
    assert status == 401
    status, _, got = await _get("/v1/admin/events", admin)
    assert status == 200 and got[-1]["type"] == "ready"


@pytest.mark.asyncio
async def test_a_stream_through_the_application_carries_its_events(monkeypatch):
    person = auth_headers("live-person", "p@example.test", ["internal-testers"])
    opened = asyncio.Event()

    class Watched(Hub):
        def open(self, scope: str, last_event_id: str | None, holder: int | None = None):
            got = super().open(scope, last_event_id, holder)
            opened.set()
            return got

    hub = Watched()
    monkeypatch.setattr(live_events, "HUB", hub)

    async def publish_once_open() -> None:
        await opened.wait()
        user = db.query_one("SELECT id FROM users WHERE sub = 'live-person'")
        assert user is not None
        hub.deliver(user_scope(user["id"]), _event(5))
        hub.deliver(ADMIN, _event(6))

    publisher = asyncio.create_task(publish_once_open())
    status, _, got = await _get("/v1/events", person, events_before_leaving=1)
    await publisher
    assert status == 200
    assert [m["task"]["id"] for m in got if m["type"] == "task"] == [5]
    # The response is gone and so is its stream.
    assert hub.open_streams() == 0


@pytest.mark.asyncio
async def test_a_stray_notification_on_the_channel_is_ignored(listening):
    hub = listening
    admin, _ = hub.open(ADMIN, None)
    for stray in ("not json", '{"kind": "task"}', '{"kind": "board_row", "user_id": "x"}'):
        await asyncio.to_thread(db.execute, "SELECT pg_notify(%s, %s)", (events.CHANNEL, stray))
    task_id = await asyncio.to_thread(queue.enqueue, "ingest_source", {"source": "after"})
    (event,) = await _until(admin, 1)
    assert event["task"]["id"] == task_id
    assert not admin.ended


def test_a_person_holds_a_bounded_number_of_streams_and_others_are_unaffected():
    hub = Hub()
    held = [hub.open(user_scope(1), None, 1)[0] for _ in range(live_events.STREAMS_PER_PERSON)]
    with pytest.raises(live_events.TooManyStreams):
        hub.open(ADMIN, None, 1)
    # Another person, and a stream with no holder, are not counted against them.
    hub.open(user_scope(2), None, 2)
    hub.open(user_scope(1), None)
    # A stream closing makes room again.
    hub.close(held[0])
    hub.open(ADMIN, None, 1)


@pytest.mark.asyncio
async def test_a_stream_past_the_limit_is_refused_with_a_retry(monkeypatch):
    person = auth_headers("live-person", "p@example.test", ["internal-testers"])
    monkeypatch.setattr(live_events, "STREAMS_PER_PERSON", 0)
    status, headers, _ = await _get("/v1/events", person)
    assert status == 429
    assert headers[b"retry-after"] == b"30"


# Stream tickets: a page on another origin reads a feed with a ticket its
# server minted (api.stream_tickets, /v1/stream).


def test_a_ticket_grants_its_person_and_feed_until_it_expires():
    from api import stream_tickets

    ticket, expires_at = stream_tickets.mint(7, "own", admin=False, now=1000)
    assert expires_at.timestamp() == 1000 + stream_tickets.LIFETIME_SECONDS
    granted = stream_tickets.redeem(ticket, now=1000 + stream_tickets.LIFETIME_SECONDS - 1)
    assert granted is not None and (granted.user_id, granted.feed, granted.admin) == (
        7,
        "own",
        False,
    )
    assert stream_tickets.redeem(ticket, now=1000 + stream_tickets.LIFETIME_SECONDS) is None


def test_a_tampered_or_foreign_ticket_grants_nothing(monkeypatch):
    import base64

    from api import stream_tickets

    ticket, _ = stream_tickets.mint(7, "own", admin=False)
    body, _, signature = ticket.partition(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))

    def encoded(changed: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(changed).encode()).rstrip(b"=").decode()

    # Another person, or the admin feed, under the original signature.
    assert stream_tickets.redeem(f"{encoded({**claims, 'u': 8})}.{signature}") is None
    assert (
        stream_tickets.redeem(f"{encoded({**claims, 'f': 'admin', 'a': True})}.{signature}") is None
    )
    # Signed properly, but for another purpose.
    other = encoded({**claims, "s": "something:else"})
    assert stream_tickets.redeem(f"{other}.{stream_tickets._sign(other)}") is None
    # Junk, and a ticket from an instance with another key.
    for junk in ("", "x", "x.y", f"{body}.", f".{signature}"):
        assert stream_tickets.redeem(junk) is None
    monkeypatch.setenv("APP_ENCRYPTION_KEY", "another-key")
    assert stream_tickets.redeem(ticket) is None


def test_a_ticket_is_minted_only_for_a_feed_the_caller_may_read(client):
    person = auth_headers("live-person", "p@example.test", ["internal-testers"])
    admin = auth_headers("live-admin", "a@example.test", ["jobtracker-admins"])
    minted = client.post("/v1/stream/tickets", json={"feed": "own"}, headers=person)
    assert minted.status_code == 201
    assert minted.json()["expires_in"] == 60 and minted.json()["ticket"]
    assert (
        client.post("/v1/stream/tickets", json={"feed": "admin"}, headers=person).status_code == 403
    )
    assert client.post("/v1/stream/tickets", json={"feed": "own"}).status_code == 401
    assert (
        client.post("/v1/stream/tickets", json={"feed": "admin"}, headers=admin).status_code == 201
    )


@pytest.mark.asyncio
async def test_a_ticket_opens_its_own_feed_and_nothing_else(monkeypatch):
    from api import stream_tickets

    opened: list[tuple[str, str | None]] = []

    class Watched(Hub):
        def open(self, scope: str, last_event_id: str | None, holder: int | None = None):
            opened.append((scope, last_event_id))
            return super().open(scope, last_event_id, holder)

    monkeypatch.setattr(live_events, "HUB", Watched())
    mine = make_user()
    ticket, _ = stream_tickets.mint(mine, "own", admin=False)
    status, headers, got = await _get(f"/v1/stream?ticket={ticket}&last_event_id=e.4", {})
    assert status == 200 and got[-1]["type"] == "ready"
    assert headers[b"content-type"].startswith(b"text/event-stream")
    # The header, when the browser sends one, wins over the query.
    await _get(f"/v1/stream?ticket={ticket}&last_event_id=e.4", {"Last-Event-ID": "e.9"})
    assert opened == [(user_scope(mine), "e.4"), (user_scope(mine), "e.9")]

    expired, _ = stream_tickets.mint(mine, "own", admin=False, now=0)
    status, _, _ = await _get(f"/v1/stream?ticket={expired}", {})
    assert status == 401
    # An admin feed ticket minted for someone who did not administer.
    forged, _ = stream_tickets.mint(mine, "admin", admin=False)
    status, _, _ = await _get(f"/v1/stream?ticket={forged}", {})
    assert status == 403
    assert len(opened) == 2


@pytest.mark.asyncio
async def test_only_the_listed_origins_may_read_the_ticket_stream(monkeypatch):
    from api import stream_tickets
    from api.routers import live

    monkeypatch.setattr(live, "STREAM_ORIGINS", frozenset({"https://allowed.example"}))
    ticket, _ = stream_tickets.mint(make_user(), "own", admin=False)
    url = f"/v1/stream?ticket={ticket}"

    _, headers, _ = await _get(url, {"Origin": "https://allowed.example"})
    assert headers[b"access-control-allow-origin"] == b"https://allowed.example"
    assert b"access-control-allow-credentials" not in headers
    assert headers[b"vary"] == b"Origin"
    _, headers, _ = await _get(url, {"Origin": "https://elsewhere.example"})
    assert b"access-control-allow-origin" not in headers
    # A refusal is readable by an allowed page too.
    status, headers, _ = await _get("/v1/stream?ticket=x", {"Origin": "https://allowed.example"})
    assert status == 401 and headers[b"access-control-allow-origin"] == b"https://allowed.example"

    preflight = {
        "Origin": "https://allowed.example",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "last-event-id",
    }
    status, headers, _ = await _get(url, preflight, method="OPTIONS")
    assert status == 204
    assert headers[b"access-control-allow-origin"] == b"https://allowed.example"
    assert headers[b"access-control-allow-methods"] == b"GET"
    assert headers[b"access-control-allow-headers"] == b"last-event-id"
    status, headers, _ = await _get(
        url, {**preflight, "Origin": "https://elsewhere.example"}, method="OPTIONS"
    )
    assert status == 204 and b"access-control-allow-origin" not in headers
    # The same-origin feeds answer no other origin.
    person = auth_headers("live-person", "p@example.test", ["internal-testers"])
    _, headers, _ = await _get("/v1/events", {**person, "Origin": "https://allowed.example"})
    assert b"access-control-allow-origin" not in headers
