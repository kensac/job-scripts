from api import db
from api.routers.admin import posting_inspection
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client


def _nodes(plan):
    yield plan
    for child in plan.get("Plans", []):
        yield from _nodes(child)


def test_recent_postings_page_does_not_aggregate_unselected_history(monkeypatch):
    db.execute(
        "INSERT INTO ai_queries(url,created_at,status) "
        "SELECT 'https://history.test/'||i, "
        "'2026-01-01'::timestamptz + i * interval '1 minute', 'passed' "
        "FROM generate_series(1,10000) i"
    )
    db.execute("ANALYZE ai_queries")
    original = db.query
    reads = []

    def record(sql, params=None):
        if "ledger_rows" in sql:
            reads.append((sql, params))
        return original(sql, params)

    monkeypatch.setattr(db, "query", record)
    page = posting_inspection.list_jobs(first=5, user=None)
    assert page.total_count == 10000
    assert [row.url for row in page.nodes] == [
        f"https://history.test/{i}" for i in range(10000, 9995, -1)
    ]
    assert len(reads) == 1
    sql, params = reads[0]
    plan = db.query_one("EXPLAIN (ANALYZE, TIMING OFF, FORMAT JSON) " + sql, params)["QUERY PLAN"][
        0
    ]["Plan"]
    examined = sum(
        (node["Actual Rows"] + node.get("Rows Removed by Filter", 0)) * node["Actual Loops"]
        for node in _nodes(plan)
        if node.get("Relation Name") in ("ai_queries", "page_fetches")
    )
    # Exact totals may scan the URL index. Loading five rows must not also
    # aggregate the history of all ten thousand postings.
    assert examined < 10000, plan


def _seed_three_checked_postings() -> None:
    """Three urls, two of them checked twice (b's two checks tie on time),
    and an orphan check with no url that the page must leave out."""
    db.execute(
        "INSERT INTO ai_queries(url,created_at,status,company,config_name) VALUES "
        "('https://x.test/a','2026-01-03','passed','Alpha','recent'), "
        "('https://x.test/a','2026-01-01','rejected','Zeta','older'), "
        "('https://x.test/b','2026-01-03','failed','Beta','recent'), "
        "('https://x.test/b','2026-01-03','passed','Beta','recent'), "
        "('https://x.test/c','2026-01-02','passed',NULL,NULL), "
        "(NULL,'2026-01-04','passed','Excluded',NULL)"
    )
    # Each answer's tokens are its call's.
    db.execute(
        """
        WITH n AS (
            SELECT id, CASE WHEN url = 'https://x.test/a' AND status = 'passed' THEN 20
                            WHEN url = 'https://x.test/a' THEN 10
                            WHEN url = 'https://x.test/b' AND status = 'passed' THEN 5
                            WHEN url IS NULL THEN 100 END AS tokens
            FROM ai_queries
        ),
        calls AS (
            INSERT INTO model_calls (purpose, batched, prompt_tokens, completion_tokens,
                                     total_tokens, cached_tokens, source, source_id)
            SELECT 'verify', false, 0, 0, tokens, 0, 'verdict', id FROM n
            WHERE tokens IS NOT NULL
            RETURNING id, source_id
        )
        UPDATE ai_queries q SET model_call_id = calls.id FROM calls WHERE q.id = calls.source_id
        """
    )


def test_a_recent_postings_row_rolls_up_every_check_on_its_url(client, admin_headers):
    _seed_three_checked_postings()
    first = client.get("/v1/admin/jobs", params={"first": 1}, headers=admin_headers)
    assert first.status_code == 200
    body = first.json()
    assert body["total_count"] == 3
    assert body["page_info"]["has_next_page"] is True
    assert body["nodes"][0] | {"last_seen": None} == {
        "url": "https://x.test/a",
        "company": "Zeta",
        "job_title": None,
        "config_name": "recent",
        "checks": 2,
        "passed": 1,
        "rejected": 1,
        "failed": 0,
        "total_tokens": 30,
        "last_seen": None,
        "verdict": "rejected",
        "content_failures": 0,
        "unfetchable": False,
    }


def _walk(client, admin_headers, params: dict) -> list[dict]:
    """Every page of a read, one node at a time, followed by its cursor."""
    pages = []
    after = None
    while True:
        body = client.get(
            "/v1/admin/jobs",
            params={**params, "first": 1, **({"after": after} if after else {})},
            headers=admin_headers,
        ).json()
        pages.append(body)
        if not body["page_info"]["has_next_page"]:
            return pages
        after = body["page_info"]["end_cursor"]


def test_the_next_recent_postings_page_keeps_both_tied_checks(client, admin_headers):
    _seed_three_checked_postings()
    pages = _walk(client, admin_headers, {})
    second = pages[1]
    assert second["nodes"][0]["url"] == "https://x.test/b"
    assert second["nodes"][0]["checks"] == 2
    assert second["nodes"][0]["total_tokens"] == 5
    assert [p["nodes"][0]["url"] for p in pages] == [
        "https://x.test/a",
        "https://x.test/b",
        "https://x.test/c",
    ]
    assert {p["total_count"] for p in pages} == {3}
    assert pages[-1]["page_info"]["end_cursor"] is not None


def test_a_run_of_equal_times_longer_than_the_window_is_read_in_url_order():
    """Answers written in one transaction share a time. The page is the
    lowest urls of the whole run, not of the part a window happened to read."""
    db.execute(
        "INSERT INTO ai_queries(url,created_at,status) "
        "SELECT 'https://tie.test/'||lpad(i::text, 3, '0'), '2026-01-01', 'passed' "
        "FROM generate_series(1,300) i ORDER BY md5(i::text)"
    )
    page = posting_inspection.list_jobs(first=50, user=None)
    assert [row.url for row in page.nodes] == [f"https://tie.test/{i:03d}" for i in range(1, 51)]


def test_a_check_after_the_cursor_neither_repeats_nor_drops_a_posting(client, admin_headers):
    """A posting already shown that is checked again moves above the cursor,
    so the pages after it do not show it a second time."""
    _seed_three_checked_postings()
    first = client.get("/v1/admin/jobs", params={"first": 2}, headers=admin_headers).json()
    assert [n["url"] for n in first["nodes"]] == ["https://x.test/a", "https://x.test/b"]
    db.execute(
        "INSERT INTO ai_queries(url,created_at,status) VALUES ('https://x.test/b','2026-01-05','passed')"
    )
    rest = client.get(
        "/v1/admin/jobs",
        params={"first": 2, "after": first["page_info"]["end_cursor"]},
        headers=admin_headers,
    ).json()
    assert [n["url"] for n in rest["nodes"]] == ["https://x.test/c"]
    assert rest["page_info"]["has_next_page"] is False


def test_every_sort_walks_the_same_rows_as_one_read(client, admin_headers):
    """Page by page through cursors, each order returns exactly the rows a
    single read returns, with NULL company and tied counts among them."""
    _seed_three_checked_postings()
    for sort, dir in (
        ("company", "asc"),
        ("company", "desc"),
        ("checks,company", "desc,asc"),
        ("total_tokens", "asc"),
        ("url", "desc"),
        ("last_seen", "asc"),
    ):
        params = {"sort": sort, "dir": dir}
        whole = client.get(
            "/v1/admin/jobs", params={**params, "first": 50}, headers=admin_headers
        ).json()
        walked = [n for page in _walk(client, admin_headers, params) for n in page["nodes"]]
        assert walked == whole["nodes"], (sort, dir)
        assert len(walked) == 3


def test_a_cursor_from_another_query_is_refused(client, admin_headers):
    _seed_three_checked_postings()
    first = client.get("/v1/admin/jobs", params={"first": 1}, headers=admin_headers).json()
    refused = client.get(
        "/v1/admin/jobs",
        params={"first": 1, "after": first["page_info"]["end_cursor"], "sort": "company"},
        headers=admin_headers,
    )
    assert refused.status_code == 400


def test_a_config_filter_selects_urls_and_reports_every_check_on_them(client, admin_headers):
    _seed_three_checked_postings()
    unfiltered = client.get("/v1/admin/jobs", params={"first": 1}, headers=admin_headers).json()
    filtered = client.get(
        "/v1/admin/jobs", params={"config": "older", "first": 50}, headers=admin_headers
    ).json()
    assert filtered["nodes"] == unfiltered["nodes"]


def test_search_ignores_case_like_every_other_admin_search(client, admin_headers):
    _seed_three_checked_postings()
    found = client.get(
        "/v1/admin/jobs", params={"q": "alpha", "first": 50}, headers=admin_headers
    ).json()
    assert [n["url"] for n in found["nodes"]] == ["https://x.test/a"]


def test_verdict_tabs_walk_the_window_and_match_the_grouped_read():
    """Passed and Rejected read the newest-first window and check each url's
    whole history; the answer is the one the grouped HAVING read gives."""
    db.execute(
        "INSERT INTO ai_queries(url,created_at,status) VALUES "
        "('https://v.test/rejected-late','2026-01-09','rejected'), "
        "('https://v.test/rejected-early','2026-01-01','rejected'), "
        "('https://v.test/rejected-early','2026-01-08','passed'), "
        "('https://v.test/passed','2026-01-07','passed'), "
        "('https://v.test/failed','2026-01-06','failed'), "
        "('https://v.test/tie-b','2026-01-03','passed'), "
        "('https://v.test/tie-a','2026-01-03','passed'), "
        "('https://v.test/unstatused','2026-01-02',NULL)"
    )
    db.execute(
        "INSERT INTO page_fetches(url,status,method,created_at) VALUES "
        "('https://v.test/fetched','passed','scraped','2026-01-05'), "
        "('https://v.test/verification-only','passed','verification','2026-01-04'), "
        "('https://v.test/verification-only','failed','scraped','2026-01-04'), "
        "('https://v.test/failed','passed','scraped','2026-01-02')"
    )
    for verdict in ("rejected", "passed"):
        posting_inspection._verdict_totals.clear()
        pages = []
        after = None
        while True:
            page = posting_inspection.list_jobs(first=2, after=after, verdict=verdict, user=None)
            pages.append(page)
            if not page.page_info.has_next_page:
                break
            after = page.page_info.end_cursor
        # Two sort keys take the grouped read with the same order.
        grouped = posting_inspection.list_jobs(
            first=50, verdict=verdict, sort="last_seen,url", dir="desc,asc", user=None
        )
        assert [row for page in pages for row in page.nodes] == grouped.nodes
        assert {page.total_count for page in pages} == {grouped.total_count}
        assert grouped.total_count == len(grouped.nodes)
        if verdict == "rejected":
            assert [row.url for row in grouped.nodes] == [
                "https://v.test/rejected-late",
                "https://v.test/rejected-early",
            ]
    assert [row.url for row in grouped.nodes] == [
        "https://v.test/passed",
        "https://v.test/failed",
        "https://v.test/fetched",
        "https://v.test/tie-a",
        "https://v.test/tie-b",
    ]
