"""The metrics port opens only when JOBTRACKER_METRICS_PORT names one: an
instance without a Prometheus reading it listens on nothing it did not ask
for."""

from __future__ import annotations

from api import metrics


def test_no_port_is_opened_unless_one_is_named(monkeypatch):
    bound: list[int] = []
    monkeypatch.setattr(metrics, "start_http_server", bound.append)

    monkeypatch.delenv("JOBTRACKER_METRICS_PORT", raising=False)
    assert metrics.serve() is False
    monkeypatch.setenv("JOBTRACKER_METRICS_PORT", " ")
    assert metrics.serve() is False
    assert bound == []

    monkeypatch.setenv("JOBTRACKER_METRICS_PORT", "9555")
    assert metrics.serve() is True
    assert bound == [9555]
