"""Logs and traces go where the errors go, and every error names its trace."""

from __future__ import annotations

import logging

import pytest

import api.app  # noqa: F401  (the api guards its access log on import)
from api import telemetry, worker
from api.metrics import TELEMETRY_EXPORTS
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


def _access_line(path: str) -> logging.LogRecord:
    return logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access",
        logging.INFO,
        "x",
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5000", "GET", path, "1.1", 200),
        None,
    )


def test_a_stream_ticket_never_reaches_an_access_line():
    """A stream ticket opens a person's live feed until it expires, and it
    travels in the URL, so the request log names the request without it:
    on stdout and in what ships alike. The api guards its log on import."""
    telemetry.guard_access_log()
    access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, telemetry.AccessCredentials) for f in access.filters) == 1

    record = _access_line("/v1/stream?ticket=eyJzIjoi.c2lnbmF0dXJl&last_event_id=ab.7")
    assert access.filter(record)
    line = record.getMessage()
    assert "eyJzIjoi" not in line and "c2lnbmF0dXJl" not in line
    assert "/v1/stream?ticket=[redacted]&last_event_id=ab.7" in line
    shipped = telemetry.shipped_form(record)
    assert shipped is not None and "eyJzIjoi" not in shipped.getMessage()

    other = _access_line("/v1/jobs?page=2")
    assert access.filter(other)
    assert "/v1/jobs?page=2" in other.getMessage()


def test_a_live_feed_is_never_a_span():
    """Every live feed, the ticket stream included, is a request held open
    for hours: as a span it is a trace of heartbeats, and the ticket
    stream's URL carries its credential. Other requests are traced."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    def answer() -> dict[str, str]:
        return {}

    app = FastAPI()
    for path in ("/v1/events", "/v1/admin/events", "/v1/stream", "/v1/jobs"):
        app.add_api_route(path, answer)
    telemetry.instrument_app(app, tracer_provider=provider)
    with TestClient(app) as client:
        for path in ("/v1/events", "/v1/admin/events", "/v1/stream?ticket=secret", "/v1/jobs"):
            assert client.get(path).status_code == 200

    spans = exporter.get_finished_spans()
    assert {span.name for span in spans if span.parent is None} == {"GET /v1/jobs"}
    assert not any("secret" in str(dict(span.attributes or {})) for span in spans)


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


def test_a_host_that_sets_nothing_ships_warnings_and_a_tenth_of_traces(monkeypatch):
    """The defaults are sized against PostHog's allowance (observability.md,
    "How much goes"), so every host gets them without its own environment."""
    monkeypatch.delenv("POSTHOG_TRACE_SAMPLE", raising=False)
    monkeypatch.delenv("POSTHOG_LOG_LEVEL", raising=False)
    assert telemetry.volume() == (0.1, logging.WARNING)


def test_a_hosts_environment_overrides_the_defaults(monkeypatch):
    monkeypatch.setenv("POSTHOG_TRACE_SAMPLE", "0.5")
    monkeypatch.setenv("POSTHOG_LOG_LEVEL", "info")
    assert telemetry.volume() == (0.5, logging.INFO)


def test_the_default_level_ships_warnings_and_not_info():
    """What the default level means at the handler: an INFO line stays on
    stdout, a WARNING is shipped."""
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor

    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler = telemetry._shipping_handler(
        logging.getLevelName(telemetry.DEFAULT_LOG_LEVEL), provider
    )
    shipped = logging.getLogger("test.telemetry.default_level")
    shipped.setLevel(logging.DEBUG)
    shipped.propagate = False
    shipped.addHandler(handler)
    try:
        shipped.info("a pull's summary")
        shipped.warning("a fallback taken")
    finally:
        shipped.removeHandler(handler)
    assert [r.log_record.body for r in exporter.get_finished_logs()] == ["a fallback taken"]


def test_the_ratio_keeps_about_its_share_of_task_and_request_traces():
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.sdk.trace.sampling import ParentBased

    exporter = InMemorySpanExporter()
    provider = TracerProvider(
        sampler=ParentBased(telemetry._root_sampler(telemetry.DEFAULT_TRACE_SAMPLE))
    )
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    for i in range(10_000):
        with tracer.start_as_current_span(f"task {i}"):
            pass
    # Trace ids are random. 10,000 roots at 0.1 keep 1,000 with a standard
    # deviation of 30, so 800 to 1,200 is over six of them either side.
    assert 800 <= len(exporter.get_finished_spans()) <= 1_200
