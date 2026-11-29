"""The worker's adaptive concurrency limit (tasks.runtime.AdaptiveLimiter):
it grows a step for each window of sustained throughput and halves on a rate
limit, never below its minimum."""

from __future__ import annotations

from api import worker
from tasks import runtime as tasks_runtime


def test_adaptive_limiter_starts_at_min_when_max_is_low():
    limiter = tasks_runtime.AdaptiveLimiter(min_c=1, max_c=1)
    assert limiter.limit == 1


def test_adaptive_limiter_grows_on_sustained_throughput():
    limiter = tasks_runtime.AdaptiveLimiter(min_c=1, max_c=10, window=4)
    start = limiter.limit
    for _ in range(4):
        limiter.record()
    assert limiter.limit == start + 1


def test_adaptive_limiter_grows_across_two_windows(monkeypatch):
    limiter = tasks_runtime.AdaptiveLimiter(min_c=1, max_c=10, window=4)
    start = limiter.limit
    clock = iter([0, 8, 8, 15, 15])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(clock))
    for _ in range(8):
        limiter.record()
    assert limiter.limit == start + 2


def test_adaptive_limiter_halves_on_rate_limit_signal():
    limiter = tasks_runtime.AdaptiveLimiter(min_c=1, max_c=10)
    limiter.limit = 8
    limiter.record(rate_limited=True)
    assert limiter.limit == 4


def test_adaptive_limiter_rate_limit_never_below_min():
    limiter = tasks_runtime.AdaptiveLimiter(min_c=2, max_c=10)
    limiter.limit = 2
    limiter.record(rate_limited=True)
    assert limiter.limit == 2
