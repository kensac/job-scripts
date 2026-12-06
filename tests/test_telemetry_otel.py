"""Logs and traces go where the errors go, and every error names its trace."""

from __future__ import annotations

import logging

import pytest

from api import telemetry, worker
from tasks import runtime


class _Fake:
    def __init__(self):
        self.events: list[tuple[str, str, dict]] = []
        self.exceptions: list[tuple[BaseException, str, dict]] = []

    def capture(self, distinct_id, event, properties):
        self.events.append((event, distinct_id, properties))

    def capture_exception(self, exc, distinct_id, properties):
        self.exceptions.append((exc, distinct_id, properties))


@pytest.fixture
def traced(monkeypatch):
    """A real in-process tracer with an in-memory exporter, beside a fake
    PostHog client, so spans and their ids can be read back."""
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    client = _Fake()
    monkeypatch.setattr(telemetry, "_client", client)
    monkeypatch.setattr(telemetry, "_tracer", trace.get_tracer("test", tracer_provider=provider))
    return client, exporter


def test_without_a_key_init_is_a_no_op_that_says_so(monkeypatch, caplog):
    monkeypatch.delenv("POSTHOG_API_KEY", raising=False)
    monkeypatch.setattr(telemetry, "_client", None)
    with caplog.at_level(logging.WARNING, logger=telemetry.__name__):
        telemetry.init("jobtracker-worker", "test-worker")
    assert telemetry._client is None and telemetry._tracer is None
    assert any("DISABLED" in r.message for r in caplog.records)
    with telemetry.task_span({"id": 1, "kind": "k", "payload": {}}, "w") as ids:
        assert ids == {}
    assert telemetry.trace_context() == {}


@pytest.mark.asyncio
async def test_a_task_runs_inside_a_span_and_its_failure_names_the_trace(traced, monkeypatch):
    client, exporter = traced

    async def bad(task_id, payload):
        raise ValueError("boom")

    monkeypatch.setitem(worker.HANDLERS, "test_kind", bad)
    tid = runtime.enqueue("test_kind", {"source": "acme"})
    await worker.run_once()

    (span,) = exporter.get_finished_spans()
    assert span.name == "task test_kind"
    assert span.attributes["task.id"] == tid and span.attributes["task.source"] == "acme"
    assert span.attributes["worker"] == worker.WORKER_NAME
    assert span.status.status_code.name == "ERROR"
    trace_id = format(span.get_span_context().trace_id, "032x")
    ((_, _, props),) = client.exceptions
    assert props["trace_id"] == trace_id and props["span_id"]
    assert props["instance"] == telemetry.INSTANCE
    assert client.events[0][2]["trace_id"] == trace_id


def test_an_event_inside_a_span_carries_the_trace_and_outside_carries_none(traced):
    client, _ = traced
    telemetry.capture("outside")
    assert "trace_id" not in client.events[0][2]
    with telemetry.task_span({"id": 9, "kind": "k", "payload": {"user_id": 3}}, "w") as ids:
        telemetry.capture("inside")
    assert ids["trace_id"] and client.events[1][2]["trace_id"] == ids["trace_id"]


def test_a_shipped_log_record_is_scrubbed_and_the_exporter_never_ships_its_own():
    """A log line is not written with an egress policy in mind: psycopg puts
    parameter values after CONTEXT and DETAIL, and the exporter logs its own
    send failures, which would ship, fail, and log again."""
    import logging as _logging

    own = _logging.LogRecord("opentelemetry.exporter.otlp", 30, "x", 1, "export failed", (), None)
    assert telemetry.shipped_form(own) is None
    mine = _logging.LogRecord(telemetry.__name__, 30, "x", 1, "capture failed", (), None)
    assert telemetry.shipped_form(mine) is None

    try:
        raise ValueError(
            "malformed array literal: \"x\"\nCONTEXT: unnamed portal parameter $5 = 'secret@example.com'"
        )
    except ValueError:
        import sys

        rec = _logging.LogRecord(
            "jobtracker_worker", 40, "x", 1, "Task %s failed", (42,), sys.exc_info()
        )
    shipped = telemetry.shipped_form(rec)
    assert shipped is not None and shipped is not rec
    assert shipped.getMessage().startswith("Task 42 failed [ValueError: malformed array literal")
    assert (
        "secret@example.com" not in shipped.getMessage() and "CONTEXT" not in shipped.getMessage()
    )
    assert shipped.exc_info is None and shipped.args == ()
    # The original record is untouched for the stdout handler.
    assert rec.exc_info is not None and rec.args == (42,)
    assert telemetry.scrub("x" * 5000).endswith("[truncated]")


def test_every_export_attempt_is_counted_by_outcome():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from api.metrics import TELEMETRY_EXPORTS

    ok = TELEMETRY_EXPORTS.labels("traces", "ok")
    before = ok._value.get()
    exporter = telemetry._counted(InMemorySpanExporter(), "traces")
    exporter.export([object(), object()])
    assert ok._value.get() == before + 2
    failed = TELEMETRY_EXPORTS.labels("traces", "failed")
    before_failed = failed._value.get()
    exporter.shutdown()
    exporter.export([object()])
    assert failed._value.get() == before_failed + 1


def test_the_host_is_the_fleet_name_never_the_container_id(monkeypatch):
    monkeypatch.delenv("JOBTRACKER_HOST_NAME", raising=False)
    monkeypatch.setenv("JOBTRACKER_WORKER_NAME", "host-b")
    assert telemetry._host_name() == "host-b"
    monkeypatch.setenv("JOBTRACKER_HOST_NAME", "host-a")
    assert telemetry._host_name() == "host-a"
    monkeypatch.delenv("JOBTRACKER_HOST_NAME")
    monkeypatch.delenv("JOBTRACKER_WORKER_NAME")
    assert telemetry._host_name()


def test_uvicorns_request_log_is_shipped_too():
    """uvicorn sets propagate=False on its loggers, so the root handler never
    saw a request line; the shipping handler is attached to them directly."""
    assert set(telemetry._NON_PROPAGATING_LOGGERS) >= {"uvicorn.access", "uvicorn.error"}
    rec = logging.LogRecord("uvicorn.access", 20, "x", 1, "GET /v1/healthz 200", (), None)
    shipped = telemetry.shipped_form(rec)
    assert shipped is not None and shipped.getMessage() == "GET /v1/healthz 200"


def test_only_tasks_and_requests_start_traces():
    """A database statement or outbound call made outside any task or request
    (the worker's heartbeat, claim and scheduler polls) starts no trace; one
    made inside a task is part of the task's trace."""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.sdk.trace.sampling import ParentBased
    from opentelemetry.trace import SpanKind

    exporter = InMemorySpanExporter()
    provider = TracerProvider(sampler=ParentBased(telemetry._root_sampler(1.0)))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")

    with tracer.start_as_current_span("SELECT heartbeat", kind=SpanKind.CLIENT):
        pass
    with (
        tracer.start_as_current_span("task ingest_source"),
        tracer.start_as_current_span("SELECT jobs", kind=SpanKind.CLIENT),
    ):
        pass
    with tracer.start_as_current_span("GET /v1/jobs", kind=SpanKind.SERVER):
        pass

    assert sorted(span.name for span in exporter.get_finished_spans()) == [
        "GET /v1/jobs",
        "SELECT jobs",
        "task ingest_source",
    ]


def test_probe_access_lines_are_not_shipped():
    probe = logging.LogRecord(
        "uvicorn.access",
        20,
        "x",
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/healthz", "1.1", 200),
        None,
    )
    request = logging.LogRecord(
        "uvicorn.access",
        20,
        "x",
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5000", "GET", "/v1/jobs?page=2", "1.1", 200),
        None,
    )
    assert telemetry.shipped_form(probe) is None
    assert telemetry.shipped_form(request) is not None


@pytest.fixture
def request_loggers_unset():
    """The request loggers and the root as a fresh process has them: unset,
    under a root at INFO, as app.py and worker.py configure it."""
    names = ("httpx", "httpx2", "api.worker")
    saved = {name: logging.getLogger(name).level for name in names}
    root = logging.getLogger()
    saved_root = root.level
    for name in names:
        logging.getLogger(name).setLevel(logging.NOTSET)
    root.setLevel(logging.INFO)
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)
    root.setLevel(saved_root)


def test_request_loggers_log_from_warning_up(request_loggers_unset):
    assert logging.getLogger("httpx").isEnabledFor(logging.INFO)

    telemetry.quiet_request_loggers()

    for name in ("httpx", "httpx2"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO)
        assert logging.getLogger(name).isEnabledFor(logging.WARNING)
    assert logging.getLogger("api.worker").isEnabledFor(logging.INFO)
