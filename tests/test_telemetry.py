"""Failures inside the service leave a record somewhere other than a log
line inside a container that the next roll replaces."""

from __future__ import annotations

import pytest

from api import telemetry, worker
from tasks import runtime
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers


class _Fake:
    def __init__(self):
        self.events: list[tuple[str, str, dict]] = []
        self.exceptions: list[tuple[BaseException, str, dict]] = []

    def capture(self, distinct_id, event, properties):
        self.events.append((event, distinct_id, properties))

    def capture_exception(self, exc, distinct_id, properties):
        self.exceptions.append((exc, distinct_id, properties))


@pytest.fixture
def fake(monkeypatch):
    client = _Fake()
    monkeypatch.setattr(telemetry, "_client", client)
    return client


def test_without_a_client_everything_is_a_no_op(monkeypatch):
    monkeypatch.setattr(telemetry, "_client", None)
    telemetry.capture("anything", properties={"x": 1})
    telemetry.capture_exception(RuntimeError("x"))
    telemetry.shutdown()


def test_every_record_carries_host_and_release(fake):
    telemetry.capture("thing", properties={"k": "v"})
    (event, distinct_id, props) = fake.events[0]
    assert (event, distinct_id, props["k"]) == ("thing", telemetry.SERVICE, "v")
    assert props["host"] == telemetry.HOST and props["release"] == telemetry.RELEASE


def test_a_telemetry_failure_never_becomes_the_second_failure(monkeypatch):
    class _Broken:
        def capture(self, **kw):
            raise RuntimeError("posthog down")

        def capture_exception(self, *a, **kw):
            raise RuntimeError("posthog down")

    monkeypatch.setattr(telemetry, "_client", _Broken())
    telemetry.capture("thing")
    telemetry.capture_exception(ValueError("original"))


@pytest.mark.asyncio
async def test_a_failed_task_records_the_traceback_and_a_queryable_event(fake, monkeypatch):
    async def bad_handler(task_id, payload):
        raise ValueError("boom")

    monkeypatch.setitem(worker.HANDLERS, "test_kind", bad_handler)
    tid = runtime.enqueue("test_kind", {"user_id": 7, "source": "acme"})
    await worker.run_once()

    ((exc, distinct_id, props),) = fake.exceptions
    assert isinstance(exc, ValueError) and distinct_id == telemetry.SERVICE
    assert props["task_id"] == tid and props["task_kind"] == "test_kind"
    assert props["error_class"] == "ValueError" and props["user_id"] == 7
    assert props["source"] == "acme" and props["worker"] == worker.WORKER_NAME
    assert [e[0] for e in fake.events] == ["task_failed"]


@pytest.mark.asyncio
async def test_a_transient_failure_is_a_requeue_event_not_an_exception(fake, monkeypatch):
    async def oom(task_id, payload):
        raise RuntimeError("can't start new thread")

    monkeypatch.setitem(worker.HANDLERS, "test_kind", oom)
    runtime.enqueue("test_kind", {})
    await worker.run_once()
    assert fake.exceptions == []
    assert [e[0] for e in fake.events] == ["task_requeued"]


def test_an_unhandled_request_error_names_the_caller_and_the_route(fake, client, user_headers):
    """The caller is the API's user id, the key the web frontend identifies
    the same person with, and never the identity provider's subject."""
    from fastapi import Depends

    from api import db
    from api.app import app
    from api.auth import require_user
    from api.identity import AuthedUser

    @app.get("/v1/__boom")
    def boom(_user: AuthedUser = Depends(require_user)):
        raise RuntimeError("handler broke")

    try:
        with pytest.raises(RuntimeError):
            client.get("/v1/__boom", headers=user_headers)
    finally:
        app.router.routes[:] = [
            r for r in app.router.routes if getattr(r, "path", "") != "/v1/__boom"
        ]
    ((exc, distinct_id, props),) = fake.exceptions
    assert str(exc) == "handler broke"
    row = db.query_one("SELECT id FROM users WHERE sub = %s", (user_headers["X-User-Sub"],))
    assert row is not None
    assert distinct_id == str(row["id"])
    assert (props["path"], props["method"]) == ("/v1/__boom", "GET")


def test_an_unhandled_error_before_anyone_is_known_is_the_services(fake, client, user_headers):
    """A route that resolves no user has no person to name, and a header
    claiming one is not proof of who called."""
    from api.app import app

    @app.get("/v1/__boom")
    def boom():
        raise RuntimeError("handler broke")

    try:
        with pytest.raises(RuntimeError):
            client.get("/v1/__boom", headers=user_headers)
    finally:
        app.router.routes[:] = [
            r for r in app.router.routes if getattr(r, "path", "") != "/v1/__boom"
        ]
    ((_exc, distinct_id, _props),) = fake.exceptions
    assert distinct_id == telemetry.SERVICE


def test_an_alert_opening_and_resolving_are_events(fake):
    from api import db
    from api.health import alerts

    found = [
        {
            "kind": "test_kind",
            "subject": "test-subject",
            "severity": "warning",
            "message": "m",
            "detail": {},
        }
    ]
    alerts.record(found)
    assert [(e[0], e[2]["kind"], e[2]["subject"]) for e in fake.events] == [
        ("alert_opened", "test_kind", "test-subject")
    ]
    # Re-firing refreshes the row and is not a second opening.
    alerts.record(found)
    assert len(fake.events) == 1
    db.execute(
        "UPDATE health_alerts SET last_seen = now() - interval '4 hours' "
        "WHERE kind = 'test_kind' AND subject = 'test-subject'"
    )
    alerts.record([])
    assert (
        fake.events[-1][0] == "alert_resolved" and fake.events[-1][2]["subject"] == "test-subject"
    )


def test_untraced_turns_instrumentation_off_inside_and_back_on_after(monkeypatch):
    from opentelemetry.instrumentation.utils import is_instrumentation_enabled

    from api import telemetry

    monkeypatch.setattr(telemetry, "_tracer", object())
    assert is_instrumentation_enabled()
    with telemetry.untraced():
        assert not is_instrumentation_enabled()
    assert is_instrumentation_enabled()


def test_untraced_is_a_no_op_without_tracing(monkeypatch):
    from opentelemetry.instrumentation.utils import is_instrumentation_enabled

    from api import telemetry

    monkeypatch.setattr(telemetry, "_tracer", None)
    ran = False
    with telemetry.untraced():
        assert is_instrumentation_enabled()
        ran = True
    assert ran


def test_an_exceptions_shipped_message_leaves_out_the_failing_row():
    """The client sends what the SDK builds from the exception, through
    scrub_event; a unique violation's DETAIL names the row's values."""
    from posthog.exception_utils import exc_info_from_error, exceptions_from_error_tuple

    try:
        try:
            raise ValueError("lookup failed\nDETAIL:  Key (email)=(someone@example.com) exists.")
        except ValueError as inner:
            raise RuntimeError("request failed\nCONTEXT:  token 'secret-token'") from inner
    except RuntimeError as exc:
        captured = exc
    event = {
        "properties": {
            "$exception_list": exceptions_from_error_tuple(exc_info_from_error(captured))
        }
    }
    shipped = telemetry.scrub_event(event)["properties"]["$exception_list"]
    assert {e["value"] for e in shipped} == {"lookup failed", "request failed"}
    assert all(e.get("stacktrace") for e in shipped)
