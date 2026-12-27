from __future__ import annotations

from api import db
from core.verdicts.ledger import add_ai_result
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.answers import paid_answer
from tests.factories.jobs import make_fetch


def test_admin_failures_breakdown_grouped_by_worker_and_host(client, admin_headers):
    add_ai_result("https://hosta.example.com/1", "failed", check_type="closed", error="boom")
    add_ai_result("https://hosta.example.com/2", "failed", check_type="closed", error="boom")
    add_ai_result("https://hostb.example.com/1", "failed", check_type="clearance", error="boom2")

    resp = client.get("/v1/admin/failures", headers=admin_headers)
    assert resp.status_code == 200
    rows = resp.json()["rows"]
    by_host = {(r["host"], r["check_type"]): r["failures"] for r in rows}
    assert by_host[("hosta.example.com", "closed")] == 2
    assert by_host[("hostb.example.com", "clearance")] == 1
    assert all(r["worker"] for r in rows)


def test_failure_items_are_newest_first_across_calls_and_fetches(client, admin_headers):
    url = "https://hostc.example.com/1"
    add_ai_result(url, "failed", check_type="closed", error="boom")
    call = db.query_one("SELECT id FROM ai_queries WHERE url = %s", (url,))["id"]
    fetch = make_fetch(url, status="failed")
    if fetch == call:
        fetch = make_fetch(url, status="failed")
    # Whichever table holds the higher id holds the older failure.
    older, newest = ("page_fetches", "closed") if fetch > call else ("ai_queries", "content")
    db.execute(f"UPDATE {older} SET created_at = now() - interval '1 hour' WHERE url = %s", (url,))

    items = client.get(
        "/v1/admin/failures", params={"host": "hostc.example.com"}, headers=admin_headers
    ).json()["items"]
    assert items[0]["check_type"] == newest


def test_query_options_serves_live_vocabularies(client, admin_headers):
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES ('src-a', 'https://x') ON CONFLICT DO NOTHING"
    )
    add_ai_result("https://o.test/1", "passed", "r", "closed", config_name="verify-batch")
    resp = client.get("/v1/admin/queries/options", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "src-a" in body["sources"]
    assert "closed" in body["check_types"]
    assert "verify-batch" in body["contexts"]


def test_queries_filter_by_source(client, admin_headers):
    db.execute(
        "INSERT INTO jobs (url, source, company, title) VALUES "
        "('https://s.test/a', 'src-x', 'A', 'T'), ('https://s.test/b', 'src-y', 'B', 'T')"
    )
    add_ai_result("https://s.test/a", "passed", "r", "closed")
    add_ai_result("https://s.test/b", "passed", "r", "closed")
    resp = client.get("/v1/admin/queries?sources=src-x", headers=admin_headers)
    urls = [r["url"] for r in resp.json()["rows"]]
    assert "https://s.test/a" in urls and "https://s.test/b" not in urls


def test_batch_jobs_drilldown_reports_per_job_cost(client, admin_headers):

    db.execute(
        "INSERT INTO ai_batches (provider_batch_id, purpose, model, requests, status) "
        "VALUES ('batch_x1', 'verify', 'gpt-5-nano', 1, 'completed')"
    )
    db.execute(
        "INSERT INTO jobs (url, source, company, title) VALUES ('https://b.test/1','s','Acme','SWE')"
    )
    paid_answer(
        "https://b.test/1",
        "passed",
        check_type="closed",
        model=None,
        usage={"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100},
        batch_id="batch_x1",
    )
    resp = client.get("/v1/admin/batches/batch_x1/jobs", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["batch"]["provider_batch_id"] == "batch_x1"
    row = body["rows"][0]
    assert row["url"] == "https://b.test/1" and row["prompt_tokens"] == 1000
    assert row["est_cost_usd"] is not None and row["est_cost_usd"] > 0
    assert client.get("/v1/admin/batches/nope/jobs", headers=admin_headers).status_code == 404


def test_query_options_read_both_ledger_arms_like_the_view(client, admin_headers):
    """The vocabularies scan ai_queries and page_fetches separately; they must
    list what ledger_rows lists, verification copies excluded."""
    db.execute(
        "INSERT INTO ai_queries (url, check_type, status, config_name, worker, created_at) "
        "VALUES ('https://o.test/1', 'closed', 'passed', 'verify-batch', 'w-answer', now()), "
        "('https://o.test/2', 'custom', 'rejected', 'old-config', 'w-old', now() - interval '90 days')"
    )
    db.execute(
        "INSERT INTO page_fetches (url, status, method, worker, created_at) VALUES "
        "('https://o.test/1', 'failed', 'scraped', 'w-fetch', now()), "
        "('https://o.test/3', 'passed', 'verification', 'w-copy', now())"
    )
    got = client.get("/v1/admin/queries/options", headers=admin_headers).json()
    view = {
        col: [
            r["x"]
            for r in db.query(
                f"SELECT DISTINCT {col} AS x FROM ledger_rows WHERE {col} IS NOT NULL "
                + ("AND created_at > now() - interval '30 days' " if recent else "")
                + "ORDER BY 1"
            )
        ]
        for col, recent in (
            ("check_type", False),
            ("status", False),
            ("config_name", True),
            ("worker", True),
        )
    }
    assert got["check_types"] == view["check_type"] == ["closed", "content", "custom"]
    assert got["statuses"] == view["status"] == ["failed", "passed", "rejected"]
    assert got["contexts"] == view["config_name"] == ["content-cache", "verify-batch"]
    assert got["workers"] == view["worker"] == ["w-answer", "w-fetch"]


def test_newest_ledger_page_walks_each_arms_index():
    """A newest-first page of ledger_rows reads a page of each table. With a
    WHERE of its own the fetch arm was not flattened, and the page sorted every
    fetch (2.0 s on production, 2026-11-01)."""
    db.execute(
        "INSERT INTO page_fetches (url, status, method) "
        "SELECT 'https://walk.test/' || i, 'passed', "
        "CASE WHEN i % 10 = 0 THEN 'verification' ELSE 'scraped' END "
        "FROM generate_series(1, 5000) i"
    )
    db.execute("ANALYZE page_fetches")
    sql = "SELECT id, reason FROM ledger_rows ORDER BY id DESC LIMIT 5"
    explained = db.query_one("EXPLAIN (ANALYZE, TIMING OFF, FORMAT JSON) " + sql)
    plan = explained["QUERY PLAN"][0]["Plan"]

    def nodes(node):
        yield node
        for child in node.get("Plans", []):
            yield from nodes(child)

    examined = sum(
        (n["Actual Rows"] + n.get("Rows Removed by Filter", 0)) * n["Actual Loops"]
        for n in nodes(plan)
        if n.get("Relation Name") == "page_fetches"
    )
    assert examined < 100, plan
    # Still the view's rows: verification copies are not ledger rows.
    assert [r["reason"] for r in db.query(sql)] == ["scraped"] * 5
