"""A live worker, as its heartbeat reports it in worker_status."""

from __future__ import annotations

from api import db


def make_worker(
    name: str = "w1",
    *,
    egress: str | None = None,
    task_limit: int | None = None,
    excluded: list[str] | None = None,
) -> None:
    """A worker that beat just now (again, when it already has a row): it claims every kind but `excluded`, on
    address `egress` (its name when None), running up to `task_limit` tasks
    at once (one at a time when None)."""
    db.execute(
        "INSERT INTO worker_status (name, last_seen, egress_group, task_limit, excluded_kinds) "
        "VALUES (%s, now(), %s, %s, %s) ON CONFLICT (name) DO UPDATE SET last_seen = now(), "
        "egress_group = EXCLUDED.egress_group, task_limit = EXCLUDED.task_limit, "
        "excluded_kinds = EXCLUDED.excluded_kinds",
        (name, egress, task_limit, excluded or []),
    )
