"""handle_ingest_source: what reaches the catalog from a source row."""

from __future__ import annotations

import asyncio
import dataclasses

from prometheus_client import REGISTRY

from api import db, fetching, page_refresh, verdicts
from core import catalog
from core.fetching.ats import resolvers
from core.fetching.ats.common import UNSUPPORTED
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from core.fetching.posting import JobPosting
from core.reach import AI_ELIGIBLE_JOB
from tasks import ingest
from tests.config_support import write_config
from tests.factories.jobs import upload
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_user, subscribe


def _posting(title: str, date_posted: int = 0) -> JobPosting:
    return JobPosting(
        company="",
        locations=["Long Beach, CA"],
        title=title,
        url=f"https://job-boards.greenhouse.io/rocketlab/jobs/{abs(hash(title)) % 10**8}",
        terms=[],
        active=True,
        date_posted=date_posted,
        raw_url="",
    )


def test_title_pattern_keeps_the_rest_of_the_board_out_of_the_catalog(monkeypatch):
    """A company board lists every opening. The source's pattern is applied
    before the upsert, so the senior roles never become rows, never get their
    pages cached, and never reach verify_new."""
    make_source("rocketlab")
    db.execute(
        "UPDATE sources SET company = 'Rocket Lab', title_pattern = %s WHERE name = 'rocketlab'",
        (r"engineer i\b|intern|new grad",),
    )
    calls = []

    def fetch_listings(url, company=None, **_):
        calls.append((url, company))
        return [
            _posting("Avionics Design Engineer I"),
            _posting("Senior Avionics Design Engineer"),
            _posting("Avionics Development Intern - Electron"),
        ]

    async def no_fetch(*a, **kw):
        return None, None

    monkeypatch.setattr(formats, "fetch_listings", fetch_listings)
    monkeypatch.setattr(page_refresh, "refresh_content", no_fetch)
    task_id = make_task("ingest_source", {"source": "rocketlab"})

    asyncio.run(ingest.handle_ingest_source(task_id, {"source": "rocketlab"}))

    titles = {r["title"] for r in db.query("SELECT title FROM jobs WHERE source = 'rocketlab'")}
    assert titles == {"Avionics Design Engineer I", "Avionics Development Intern - Electron"}
    # The company on the source row is what the fetcher was handed.
    assert calls == [("https://rocketlab.test/jobs.json", "Rocket Lab")]


def test_title_pattern_bypass_admits_every_posting_but_preserves_pattern_evidence(monkeypatch):
    """Bypass widens the catalog without erasing what the stored pattern would
    have done, so the experiment remains measurable and reversible."""
    make_source("rocketlab")
    db.execute(
        "UPDATE sources SET company = 'Rocket Lab', title_pattern = %s WHERE name = 'rocketlab'",
        (r"engineer i\b|intern|new grad",),
    )
    write_config("source_title_patterns_enabled", False)
    postings = [
        _posting("Avionics Design Engineer I"),
        _posting("Senior Avionics Design Engineer"),
        _posting("Avionics Development Intern - Electron"),
    ]
    monkeypatch.setattr(formats, "fetch_listings", lambda url, company=None, **_: postings)

    async def no_fetch(*a, **kw):
        return None, None

    monkeypatch.setattr(page_refresh, "refresh_content", no_fetch)
    task_id = make_task("ingest_source", {"source": "rocketlab"})

    asyncio.run(ingest.handle_ingest_source(task_id, {"source": "rocketlab"}))

    titles = {r["title"] for r in db.query("SELECT title FROM jobs WHERE source = 'rocketlab'")}
    assert titles == {posting.title for posting in postings}
    evidence = {
        row["title"]: row["kept"]
        for row in db.query("SELECT title, kept FROM listings WHERE source = 'rocketlab'")
    }
    assert evidence == {
        "Avionics Design Engineer I": True,
        "Senior Avionics Design Engineer": False,
        "Avionics Development Intern - Electron": True,
    }
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]
    assert progress["kept"] == 2
    assert progress["admitted"] == 3
    assert progress["pattern_enforced"] is False


def _failed_fetch(url: str, hours_ago: int) -> None:
    db.execute(
        "INSERT INTO page_fetches (url, status, method, created_at) "
        "VALUES (%s, 'failed', 'fetch returned nothing', now() - make_interval(hours => %s))",
        (url, hours_ago),
    )


def test_a_posting_whose_fetch_failed_today_is_not_fetched_again_this_hour(monkeypatch):
    """A failed fetch leaves a row and the row is the memory. Inside the retry
    window the posting is skipped; past it, tried again. The window comes from
    the persisted config, so an admin can shorten it without a deploy."""
    make_source("acme")
    # date_posted inside the cutoff window, or ingest never considers the page.
    today = 2_000_000_000
    fresh, stale, new = (
        _posting("Engineer I, fresh failure", today),
        _posting("Engineer I, stale failure", today),
        _posting("Engineer I, never tried", today),
    )
    _failed_fetch(fresh.url, 1)
    _failed_fetch(stale.url, 30)
    write_config("fetch_retry_after_hours", 12)

    fetched = []

    async def no_page(url):
        fetched.append(url)
        return None, False

    monkeypatch.setattr(
        formats, "fetch_listings", lambda url, company=None, **_: [fresh, stale, new]
    )
    monkeypatch.setattr(resolvers, "resolve", lambda url: UNSUPPORTED)
    monkeypatch.setattr(fetching, "fetch_page", no_page)
    task_id = make_task("ingest_source", {"source": "acme"}, status="running")

    asyncio.run(ingest.handle_ingest_source(task_id, {"source": "acme"}))

    assert sorted(fetched) == sorted([stale.url, new.url])
    # Both attempts that ran and found nothing left a row, so the next hour
    # skips them too.
    rows = db.query(
        "SELECT url FROM page_fetches WHERE status = 'failed' "
        "AND created_at > now() - interval '1 minute'"
    )
    assert sorted(r["url"] for r in rows) == sorted([stale.url, new.url])
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))
    assert progress is not None
    assert progress["progress"]["skipped_recent_failure"] == 1
    assert progress["progress"]["fetch_failed"] == 2
    assert progress["progress"]["cached"] == 0


def test_a_posting_the_feed_puts_back_is_stamped_and_reaches_the_recheck():
    """A closed verdict used to be permanent: demote_closed takes the board
    row away, and every reverify candidate is either a board row or a posting
    whose verdict PASSED, so nothing ever read the page again. The feed
    putting the posting back is the one event that says otherwise."""
    # A switched-on source someone follows: what makes it available and worth
    # a check.
    subscribe(make_user(), make_source("rocketlab"))
    post = _posting("Software Engineer")
    catalog.upsert_postings([post], "rocketlab")
    verdicts.record_manual(
        url=post.url,
        check_type="closed",
        rejected=True,
        reason="posting gone",
        company="",
        job_title=post.title,
        context="test",
    )
    kept = {post.url}
    assert catalog.observe("rocketlab", None, [post], kept, "unlisted") == {"appeared": 1}

    # The board drops it from a complete pull, then lists it again.
    assert catalog.observe("rocketlab", None, [], set(), "unlisted") == {"unlisted": 1}
    assert catalog.observe("rocketlab", None, [post], kept, "unlisted") == {"reappeared": 1}

    # Which is what puts it in front of the sweep that re-fetches the page.
    assert post.url in _relisted_candidates()

    # A fresh verdict settles it: the stamp is older than the answer now.
    verdicts.record_manual(
        url=post.url,
        check_type="closed",
        rejected=False,
        reason="posting is live",
        company="",
        job_title=post.title,
        context="test",
    )
    assert post.url not in _relisted_candidates()


def _relisted_candidates() -> set[str]:
    """The re-listed branch of the reverify candidate query, on its own."""
    rows = db.query(
        f"""
        SELECT j.url FROM jobs j
        WHERE j.available AND {AI_ELIGIBLE_JOB.format(job="j")}
          AND (SELECT MAX(o.at) FROM source_observations o
               WHERE o.job_id = j.id AND o.kind = 'reappeared') >
              (SELECT MAX(q.created_at) FROM ai_queries q
               WHERE q.url = j.url AND q.check_type = 'closed')
        """
    )
    return {r["url"] for r in rows}


def _job_versions() -> dict[str, tuple[str, str]]:
    """Each jobs row's physical version. A new xmin means the row was
    rewritten, whatever the values in it say."""
    return {
        r["url"]: (r["xmin"], r["ctid"])
        for r in db.query("SELECT url, xmin::text AS xmin, ctid::text AS ctid FROM jobs")
    }


def _catalog_rows() -> dict[str, dict]:
    return {
        r["url"]: r
        for r in db.query(
            "SELECT url, raw_url, company, title, locations, terms, source, active, "
            "date_posted FROM jobs"
        )
    }


def _catalog_rows_ids() -> dict[str, int]:
    return {r["url"]: r["id"] for r in db.query("SELECT id, url FROM jobs")}


def test_a_repull_that_changes_nothing_leaves_every_catalog_row_untouched():
    """Rewriting every row a pull listed was 1.33M updates in 36 hours on a
    605k-row catalog and 5.7 GB of WAL (pg_stat_statements, 2026-10-03),
    against 5,336 returns in job_listing_events in the same window. The
    second pull carries only what the update would not apply: a later date
    (the first date seen is kept), a different company and title on a feed
    row (a feed row keeps the ones it was first stored with), and a raw_url
    (set on insert only)."""
    posts = [
        dataclasses.replace(p, company="Rocket Lab", date_posted=1_700_000_000)
        for p in (
            _posting("Software Engineer I"),
            dataclasses.replace(_posting("Software Engineer II"), terms=["Summer 2027"]),
            dataclasses.replace(_posting("Intern"), active=False),
        )
    ]
    catalog.upsert_postings(posts, "rocketlab")
    before, values = _job_versions(), _catalog_rows()
    assert len(before) == 3

    catalog.upsert_postings(
        [
            dataclasses.replace(
                p,
                date_posted=1_800_000_000,
                company="Rocket Lab USA",
                title=p.title + " (Remote)",
                raw_url="https://elsewhere.test/apply",
            )
            for p in posts
        ],
        "rocketlab",
    )

    assert _job_versions() == before
    assert _catalog_rows() == values


def test_a_changed_posting_rewrites_its_row_and_only_its_row():
    posts = [_posting(t) for t in ("A", "B", "C", "D", "E")]
    catalog.upsert_postings(posts, "rocketlab")
    db.execute("UPDATE jobs SET date_posted = NULL, company = '' WHERE url = %s", (posts[3].url,))
    before = _job_versions()

    moved = dataclasses.replace(posts[0], locations=["Remote"])
    retermed = dataclasses.replace(posts[1], terms=["Fall 2027"])
    # The feed's own inactive flag is an observation now, not a column.
    closed = dataclasses.replace(posts[2], active=False)
    dated = dataclasses.replace(posts[3], date_posted=1_700_000_000, company="Rocket Lab")
    catalog.upsert_postings([moved, retermed, closed, dated, posts[4]], "rocketlab")

    after = _job_versions()
    assert {u for u in before if after[u] != before[u]} == {
        moved.url,
        retermed.url,
        dated.url,
    }
    rows = _catalog_rows()
    assert rows[moved.url]["locations"] == ["Remote"]
    assert rows[retermed.url]["terms"] == ["Fall 2027"]
    assert rows[dated.url]["date_posted"] is not None
    assert rows[dated.url]["company"] == "Rocket Lab"


def test_a_feed_listing_an_uploaded_posting_takes_it_over_even_when_nothing_else_differs():
    post = _posting("Software Engineer")
    catalog.upsert_postings([post], "upload")
    job_id = _catalog_rows_ids()[post.url]
    upload(job_id, make_user(), status="pending")

    catalog.upsert_postings([post], "rocketlab")

    assert _catalog_rows()[post.url]["source"] == "rocketlab"
    status = db.query_one("SELECT status FROM posting_uploads WHERE job_id = %s", (job_id,))
    assert status == {"status": "done"}


def test_a_partial_pull_admits_what_it_saw_and_retires_nothing(monkeypatch):
    """A Workday tenant capped at 2,000 results is read in facet slices, and
    nothing proves the slices saw every posting. Retiring what they missed
    would close live postings; the complete pull after it still retires."""
    make_source("capped")
    db.execute(
        "UPDATE sources SET company = 'Capped', listings_url = %s WHERE name = 'capped'",
        ("https://capped.wd5.myworkdayjobs.com/wday/cxs/capped/External/jobs",),
    )
    # Three pulls back to back; the Workday floor would defer the second.
    write_config("ingest_host_pace_seconds", {})
    seen, missed = _posting("Propulsion Engineer I"), _posting("Structures Engineer I")
    pulls = [[seen, missed], PartialPull([seen]), [seen]]

    def fetch_listings(url, company=None, **_):
        result = pulls.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def no_fetch(*a, **kw):
        return None, None

    monkeypatch.setattr(formats, "fetch_listings", fetch_listings)
    monkeypatch.setattr(page_refresh, "refresh_content", no_fetch)

    def active() -> set[str]:
        rows = db.query("SELECT title FROM jobs WHERE source = 'capped' AND available")
        return {r["title"] for r in rows}

    for expected in (
        {"Propulsion Engineer I", "Structures Engineer I"},
        {"Propulsion Engineer I", "Structures Engineer I"},
        {"Propulsion Engineer I"},
    ):
        task_id = make_task("ingest_source", {"source": "capped"})
        asyncio.run(ingest.handle_ingest_source(task_id, {"source": "capped"}))
        assert active() == expected


def test_a_name_lookup_failure_defers_only_a_board_that_pulled_recently():
    """One worker's resolver dropped out in bursts (12 boards in one minute,
    2026-11-21); each counted toward switching healthy boards off."""
    import socket
    import urllib.error

    import requests

    lookup = urllib.error.URLError(socket.gaierror(-5, "No address associated with hostname"))
    try:
        try:
            raise socket.gaierror(-3, "Temporary failure in name resolution")
        except socket.gaierror as inner:
            raise requests.exceptions.ConnectionError("pool exhausted") from inner
    except requests.exceptions.ConnectionError as wrapped:
        via_requests = wrapped
    db.execute(
        "INSERT INTO tasks (kind, payload, status, finished_at) "
        "VALUES ('ingest_source', '{\"source\": \"dns-fresh\"}', 'done', now() - interval '3 hours')"
    )
    assert ingest._worker_could_not_resolve("dns-fresh", lookup)
    assert ingest._worker_could_not_resolve("dns-fresh", via_requests)
    # Never pulled recently: the domain may be gone, so it fails as before.
    assert not ingest._worker_could_not_resolve("dns-stale", lookup)
    # Not a lookup failure at all.
    assert not ingest._worker_could_not_resolve("dns-fresh", ValueError("bad json"))


def test_ingest_counts_by_listing_format_never_by_source(monkeypatch):
    """The ingest counter carries the source's listing format, a fixed set,
    not its name. A label per source was one series per source and stage,
    33k of them at 6.6k sources, which made /metrics take 17 s to render and
    failed the worker's healthcheck through every big ingest."""
    make_source("rocketlab")
    url = db.query_one("SELECT listings_url FROM sources WHERE name = 'rocketlab'")["listings_url"]
    stage = {"format": formats.kind(url), "stage": "fetched"}
    before = REGISTRY.get_sample_value("jobtracker_ingest_jobs_total", stage) or 0.0

    async def no_fetch(*a, **kw):
        return None, None

    monkeypatch.setattr(
        formats, "fetch_listings", lambda *a, **kw: [_posting("Engineer I"), _posting("Intern")]
    )
    monkeypatch.setattr(page_refresh, "refresh_content", no_fetch)
    task_id = make_task("ingest_source", {"source": "rocketlab"})

    asyncio.run(ingest.handle_ingest_source(task_id, {"source": "rocketlab"}))

    assert REGISTRY.get_sample_value("jobtracker_ingest_jobs_total", stage) == before + 2
    labels = {
        name
        for metric in REGISTRY.collect()
        if metric.name == "jobtracker_ingest_jobs"
        for sample in metric.samples
        for name in sample.labels
    }
    assert labels == {"format", "stage"}
