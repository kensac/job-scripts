"""A host without the browser (JOBTRACKER_BROWSER_FETCH=0) never starts one.
Its page fetches stop at the cheaper tiers and record that the browser was
what they needed; that record waits like an empty fetch and never gives up on
the posting; and the boards only the browser reads say so on the source lists
and in health."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from api import db, fetching, worker
from api.ai import verdicts
from api.health.sources import _detect_sources
from api.posting_path.catalog import _content_step
from core import env, page_fetches
from core.fetching.ats import resolvers
from core.fetching.ats.common import UNSUPPORTED
from core.fetching.boards import formats, rendered
from core.fetching.posting import JobPosting
from core.fetching.scrape import BrowserOff, require_browser
from tasks import ingest
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.jobs import make_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task

PAGE = "<html><body><h1>Software Engineer</h1>" + "<p>We build things.</p>" * 200 + "</body></html>"
SHELL = "<html><body><div id='root'></div><script src='app.js'></script></body></html>"


@pytest.fixture
def browser_off(monkeypatch):
    monkeypatch.setattr(env, "BROWSER_FETCH", False)


@pytest.fixture
def static(monkeypatch):
    """The static tier answers `box["page"]`; the browser must never run."""
    import curl_cffi.requests as cffi_requests

    box: dict = {"calls": []}

    def get(url, **kw):
        box["calls"].append(url)
        return SimpleNamespace(
            text=box["page"],
            status_code=200,
            headers={"content-type": "text/html; charset=utf-8"},
            url=None,
        )

    async def browser(url):
        raise AssertionError(f"started a browser for {url}")

    monkeypatch.setattr(cffi_requests, "get", get)
    monkeypatch.setattr("api.ssrf.public_url_error", lambda url: None)
    monkeypatch.setattr(fetching, "fetch_page", browser)
    monkeypatch.setattr(resolvers, "resolve", lambda url: UNSUPPORTED)
    return box


def _latest(url: str) -> dict:
    row = db.query_one(
        "SELECT status, method FROM page_fetches WHERE url = %s ORDER BY id DESC LIMIT 1", (url,)
    )
    assert row is not None
    return row


@pytest.mark.asyncio
async def test_without_the_browser_a_shell_is_recorded_as_needing_it(browser_off, static):
    # The engine says chromium; a host without the browser tries the static
    # tier anyway, since it is the only page tier it has.
    db.execute("UPDATE app_config SET value = '\"chromium\"' WHERE key = 'fetch_engine'")
    static["page"] = PAGE
    content, _ = await verdicts.refresh_content("https://jobs.example.com/whole")
    assert content and content.startswith("Software Engineer")
    assert _latest("https://jobs.example.com/whole") == {"status": "passed", "method": "static"}

    static["page"] = SHELL
    content, closure = await verdicts.refresh_content("https://jobs.example.com/shell")
    assert content is None and closure is None
    assert _latest("https://jobs.example.com/shell") == {
        "status": "failed",
        "method": page_fetches.NEEDS_BROWSER,
    }
    assert page_fetches.needs_browser("https://jobs.example.com/shell")
    assert not page_fetches.needs_browser("https://jobs.example.com/whole")


@pytest.mark.asyncio
async def test_a_page_the_static_tier_reads_as_a_shell_is_not_fetched_without_the_browser(
    browser_off, static
):
    # An Eightfold posting page clears the static gate with the site's theme,
    # so with no browser it is recorded as needing one, not read as a shell.
    static["page"] = PAGE
    url = "https://acme.eightfold.ai/careers/job/123"
    content, _ = await verdicts.refresh_content(url)
    assert content is None and static["calls"] == []
    assert _latest(url)["method"] == page_fetches.NEEDS_BROWSER


def test_no_browser_is_started_on_a_host_without_one(browser_off, monkeypatch):
    def chrome(**kwargs):
        raise AssertionError("started Chrome")

    monkeypatch.setattr(rendered.webdriver, "Chrome", chrome)
    reason = rendered.render("https://careers.example.com/")
    assert isinstance(reason, str) and "JOBTRACKER_BROWSER_FETCH=0" in reason
    with pytest.raises(BrowserOff):
        require_browser()


def _config(**values: int) -> None:
    for key, value in values.items():
        db.execute("UPDATE app_config SET value = %s WHERE key = %s", (db.jsonb(value), key))


def _fetches(url: str, method: str, *hours_ago: int) -> None:
    for h in hours_ago:
        db.execute(
            "INSERT INTO page_fetches (url, status, method, created_at) "
            "VALUES (%s, 'failed', %s, now() - make_interval(hours => %s))",
            (url, method, h),
        )


def test_needing_the_browser_waits_like_a_failure_and_never_gives_up(browser_off):
    _config(fetch_retry_after_hours=24, fetch_retry_max_hours=1000, fetch_give_up_after_failures=3)
    waiting = "https://b.test/needs-browser-recent"
    long_ago = "https://b.test/needs-browser-long-ago"
    failed = "https://b.test/failed-long-ago"
    _fetches(waiting, page_fetches.NEEDS_BROWSER, 3)
    _fetches(long_ago, page_fetches.NEEDS_BROWSER, 10_000, 10_001, 10_002)
    _fetches(failed, "fetch returned nothing", 10_000, 10_001, 10_002)

    # The same three rows give up on a failed page and only wait on one the
    # browser was never asked for.
    assert verdicts.fetch_parked_urls([waiting, long_ago, failed]) == {waiting, failed}
    assert verdicts.fetch_failure_streaks([waiting, long_ago, failed]) == {failed: 3}


def test_needing_the_browser_holds_off_only_the_hosts_without_it(monkeypatch):
    _config(fetch_retry_after_hours=24, fetch_retry_max_hours=1000, fetch_give_up_after_failures=50)
    url = "https://b.test/needs-browser-run"
    # Three in the run: a 96 h wait, so 50 h ago is still waiting for a host
    # without the browser. A host with it reads the page now.
    _fetches(url, page_fetches.NEEDS_BROWSER, 50, 200, 300)
    monkeypatch.setattr(env, "BROWSER_FETCH", False)
    assert verdicts.fetch_parked_urls([url]) == {url}
    monkeypatch.setattr(env, "BROWSER_FETCH", True)
    assert verdicts.fetch_parked_urls([url]) == set()
    # A real failure among them still parks every host, on its own run.
    _fetches(url, "fetch returned nothing", 2)
    assert verdicts.fetch_parked_urls([url]) == {url}


def test_needing_the_browser_spends_none_of_the_hosts_allowance():
    db.execute(
        "UPDATE app_config SET value = %s WHERE key = 'fetch_host_limits'",
        (db.jsonb({"paced.test": 2}),),
    )
    _fetches("https://paced.test/a", page_fetches.NEEDS_BROWSER, 0)
    _fetches("https://paced.test/b", page_fetches.NEEDS_BROWSER, 0)
    assert not verdicts.host_paced("https://paced.test/c")
    _fetches("https://paced.test/d", "fetch returned nothing", 0)
    _fetches("https://paced.test/e", "fetch returned nothing", 0)
    assert verdicts.host_paced("https://paced.test/c")


def test_the_posting_path_says_it_waits_for_the_browser():
    url = "https://b.test/path-needs-browser"
    _fetches(url, page_fetches.NEEDS_BROWSER, 1)
    step = _content_step({"url": url})
    assert step.outcome == "pending" and "browser" in step.label


def test_ingest_counts_a_page_left_for_the_browser_apart_from_a_failure(
    browser_off, static, monkeypatch
):
    make_source("acme")
    posting = JobPosting(
        company="Acme",
        locations=[],
        title="Engineer I",
        url="https://b.test/ingest-needs-browser",
        terms=[],
        active=True,
        date_posted=2_000_000_000,
        raw_url="",
    )
    static["page"] = SHELL
    monkeypatch.setattr(formats, "fetch_listings", lambda url, company=None, **_: [posting])
    task_id = make_task("ingest_source", {"source": "acme"}, status="running")

    asyncio.run(ingest.handle_ingest_source(task_id, {"source": "acme"}))

    row = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))
    assert row is not None
    assert row["progress"]["needs_browser"] == 1
    assert row["progress"]["fetch_failed"] == 0


def test_health_names_the_boards_left_unread_and_not_as_a_blocked_host():
    source = make_source("bamboo")
    for i in range(25):
        url = f"https://unread.test/job/{i}"
        make_job(url=url, source=source)
        _fetches(url, page_fetches.NEEDS_BROWSER, 1)
    db.execute(
        "INSERT INTO page_fetches (url, status, method, created_at) "
        "SELECT 'https://unread.test/old/' || i, 'passed', 'scraped', now() - interval '48 hours' "
        "FROM generate_series(1, 25) i"
    )

    # A host with the browser has since read one of them.
    db.execute(
        "INSERT INTO page_fetches (url, status, method, content) "
        "VALUES ('https://unread.test/job/0', 'passed', 'scraped', %s)",
        ("page text " * 40,),
    )

    found = _detect_sources()
    unread = [x for x in found if x["kind"] == "postings_need_browser"]
    assert len(unread) == 1 and unread[0]["detail"]["postings"] == {source: 24}
    assert not [x for x in found if x["kind"] == "extraction_failing"]


def _worker(
    name: str, browser: bool | None, fresh: bool = True, said_by: str = "r2", runs: str = "r2"
) -> None:
    db.execute(
        "INSERT INTO worker_status (name, last_seen, browser, browser_release, release) "
        "VALUES (%s, now() - %s::interval, %s, %s, %s)",
        (name, "10 seconds" if fresh else "1 hour", browser, said_by, runs),
    )


def test_the_fleet_has_the_browser_while_a_live_worker_runs_it():
    _worker("small", False)
    _worker("gone", True, fresh=False)
    assert not fetching.browser_available()
    # Rolled back to an image that never reports, and always ran it.
    _worker("rolled-back", False, said_by="r2", runs="r1")
    assert fetching.browser_available()


def test_an_older_image_runs_the_browser():
    _worker("old-image", None, said_by=None, runs="r1")
    assert fetching.browser_available()


def test_both_source_lists_say_which_boards_only_the_browser_reads(
    client, admin_headers, user_headers
):
    db.execute(
        "INSERT INTO sources (name, listings_url, active, company) VALUES "
        "('acme-bamboo', 'https://acme.bamboohr.com/careers/list', true, 'Acme'), "
        "('acme-greenhouse', 'https://boards-api.greenhouse.io/v1/boards/acme/jobs', true, NULL)"
    )
    _worker("small", False)

    mine = client.get("/v1/sources", headers=user_headers).json()
    admin = client.get("/v1/admin/sources", headers=admin_headers).json()
    for listing in (mine, admin):
        assert listing["browser"] is False
        flags = {s["name"]: s["text_needs_browser"] for s in listing["sources"]}
        assert flags == {"acme-bamboo": True, "acme-greenhouse": False}


def test_a_worker_reports_whether_it_runs_the_browser(browser_off):
    worker._report_worker_status()
    row = db.query_one(
        "SELECT browser, browser_release, release FROM worker_status WHERE name = %s",
        (env.WORKER_NAME,),
    )
    assert row is not None and row["browser"] is False
    assert row["browser_release"] == row["release"]
