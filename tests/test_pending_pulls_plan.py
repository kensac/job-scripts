"""A posting read's check for a pull waiting on its host reads only that
host's pending pulls (idx_tasks_pending_ingest_host), not the whole queue."""

from __future__ import annotations

from api import db, hosts
from api.health.evidence import WORKER_FRESH


def test_the_pull_waiting_probe_reads_the_hosts_pending_pulls_by_index():
    """api.hosts.take_read asks this once per posting read. Without the
    partial index it walks every pending task through idx_tasks_status and
    reads each heap row: 517 buffers a read with 750 pending on the
    production copy, against 1 with it."""
    db.execute(
        "INSERT INTO tasks (kind, status, payload) "
        "SELECT 'ingest_source', CASE WHEN i % 10 = 0 THEN 'pending' ELSE 'done' END, "
        "jsonb_build_object('source', 'board-' || i, 'host', 'host-' || (i % 7) || '.example') "
        "FROM generate_series(1, 20000) i"
    )
    db.execute("VACUUM ANALYZE tasks")
    probe = f"EXPLAIN SELECT ({hosts._PULL_WAITING}) AS waiting"
    with db.pool.connection() as conn:
        plan = "\n".join(
            r["QUERY PLAN"]
            for r in conn.execute(
                db._as_query(probe),
                {"h": "greenhouse.io", "e": "egress-a", "fresh": WORKER_FRESH},
            ).fetchall()
        )
    assert "idx_tasks_pending_ingest_host" in plan, plan
    assert "idx_tasks_status" not in plan, plan
