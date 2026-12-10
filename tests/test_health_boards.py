"""api.health.boards, and the resolver checks beside it in api.health.sources:
the ways a board stops delivering with no error.

Every detector gets one case that must fire and one that must not, and the
must-not cases are the shapes that produce alert fatigue if they fire: a board
that never produced, a transient failure, a worker with too few fetches.
"""

from __future__ import annotations

import math

from api import db
from api.health import detectors, subjects
from api.health.boards import _detect_boards
from api.health.fleet import _detect_fleet
from api.health.sources import _detect_sources
from tests.factories import f as f


def _ingest(source, status, *, worker="host-a", age_hours=1, error=None, **counts):
    db.execute(
        """
        INSERT INTO tasks (kind, payload, status, worker, error, progress, created_at, finished_at)
        VALUES ('ingest_source', %s, %s, %s, %s, %s,
                now() - make_interval(hours => %s), now() - make_interval(hours => %s))
        """,
        (
            db.jsonb({"source": source}),
            status,
            worker,
            error,
            db.jsonb({"done": 0, "total": 0, "label": source, **counts}) if counts else None,
            age_hours,
            age_hours,
        ),
    )


def _content(url, reason, age_hours):
    db.execute(
        """
        INSERT INTO page_fetches (url, status, method, content, created_at)
        VALUES (%s, 'passed', %s, 'x', now() - make_interval(hours => %s))
        """,
        (url, reason, age_hours),
    )


def _kinds():
    return {(a["kind"], a["subject"]) for a in _detect_boards()}


def _resolvers():
    return {
        (a["kind"], a["subject"]) for a in _detect_sources() if a["kind"] == "resolver_bypassed"
    }


def test_three_failed_ingests_in_a_row_fire_and_a_transient_one_does_not(f):
    f.make_source("broken")
    f.make_source("blip")
    f.make_source("retired", active=False)
    for h in (1, 2, 3):
        _ingest("broken", "failed", age_hours=h, error="404 from boards-api")
        _ingest("retired", "failed", age_hours=h, error="404")
    _ingest("blip", "failed", age_hours=1, error="connection reset")
    _ingest("blip", "done", age_hours=2, fetched=40, kept=40)
    _ingest("blip", "failed", age_hours=3, error="connection reset")

    alerts = [a for a in _detect_boards() if a["kind"] == "ingest_failing"]
    assert [(a["subject"], a["severity"]) for a in alerts] == [("broken", "warning")]


def test_a_feed_that_returned_nothing_fires_only_if_it_ever_returned_anything(f):
    f.make_source("moved")
    f.make_source("never")
    f.make_source("healthy_mirror")
    _ingest("moved", "done", age_hours=1, fetched=0, kept=0)
    _ingest("moved", "done", age_hours=30, fetched=454, kept=161)
    # Never produced: the admin list says so, an alert would say it forever.
    _ingest("never", "done", age_hours=1, fetched=0, kept=0)
    _ingest("never", "done", age_hours=30, fetched=0, kept=0)
    # A mirror whose every posting is already catalogued still fetches plenty.
    _ingest("healthy_mirror", "done", age_hours=1, fetched=2900, kept=2900)
    _ingest("healthy_mirror", "done", age_hours=30, fetched=2900, kept=2900)

    assert _kinds() == {("source_feed_empty", "moved")}


def test_an_empty_feed_says_something_only_about_a_board_that_listed_enough(f):
    """124 of 173 empty-feed alerts in the 30 days to 2026-12-01 were boards
    of five postings or fewer going to none: companies with no open roles."""
    from api.health.evidence import MIN_CONTENT_SAMPLES

    f.make_source("small")
    f.make_source("clear_break")
    for source, prior in (("small", MIN_CONTENT_SAMPLES - 1), ("clear_break", MIN_CONTENT_SAMPLES)):
        _ingest(source, "done", age_hours=1, fetched=0, kept=0)
        _ingest(source, "done", age_hours=30, fetched=prior, kept=prior)

    alerts = {a["subject"]: a for a in _detect_boards() if a["kind"] == "source_feed_empty"}
    assert set(alerts) == {"clear_break"}
    assert alerts["clear_break"]["severity"] == "warning"
    assert "cannot distinguish" in alerts["clear_break"]["message"]


def test_a_pattern_that_admits_nothing_fires_only_when_a_pattern_is_set(f):
    f.make_source("tight")
    f.make_source("no_pattern")
    db.execute("UPDATE sources SET title_pattern = 'new grad' WHERE name = 'tight'")
    for name in ("tight", "no_pattern"):
        _ingest(name, "done", age_hours=1, fetched=300, kept=0)
        _ingest(name, "done", age_hours=30, fetched=300, kept=12)
    # Two roles admitted last week and none this week: filled, not broken.
    f.make_source("small")
    db.execute("UPDATE sources SET title_pattern = 'new grad' WHERE name = 'small'")
    _ingest("small", "done", age_hours=1, fetched=40, kept=0)
    _ingest("small", "done", age_hours=30, fetched=40, kept=2)

    assert _kinds() == {("source_pattern_excludes_all", "tight")}


def test_pattern_health_is_quiet_when_the_ingest_bypassed_patterns(f):
    f.make_source("observed")
    db.execute("UPDATE sources SET title_pattern = 'new grad' WHERE name = 'observed'")
    _ingest(
        "observed",
        "done",
        age_hours=1,
        fetched=300,
        kept=0,
        admitted=300,
        pattern_enforced=False,
    )
    _ingest(
        "observed",
        "done",
        age_hours=30,
        fetched=300,
        kept=12,
        admitted=300,
        pattern_enforced=False,
    )

    assert _kinds() == set()


def test_ingests_failing_against_one_host_fire_as_one_alert(f):
    """143 Workable boards failed on one per-address limit and each looked
    like its own transient failure; the host is the alert."""
    for i in range(12):
        f.make_source(f"workable_{i}")
        db.execute(
            "UPDATE sources SET listings_url = %s WHERE name = %s",
            (f"https://apply.workable.com/api/v3/accounts/acct{i}/jobs", f"workable_{i}"),
        )
    for i in range(10):
        _ingest(f"workable_{i}", "failed", age_hours=1, error="429 Client Error: Too Many Requests")
    _ingest("workable_10", "done", age_hours=1, fetched=30, kept=3)
    _ingest("workable_11", "done", age_hours=1, fetched=30, kept=3)
    # A host with a few failures among many pulls is weather, not an outage.
    for i in range(20):
        f.make_source(f"gh_{i}")
        db.execute(
            "UPDATE sources SET listings_url = %s WHERE name = %s",
            (f"https://boards-api.greenhouse.io/v1/boards/co{i}/jobs", f"gh_{i}"),
        )
        _ingest(f"gh_{i}", "failed" if i < 2 else "done", age_hours=1, fetched=10, kept=1)

    found = {(a["kind"], a["subject"]) for a in _detect_boards()}
    assert ("ingest_host_failing", "apply.workable.com") in found
    assert not any(k == "ingest_host_failing" and s != "apply.workable.com" for k, s in found)


def test_a_worker_whose_fetches_started_failing_fires_against_its_own_week(f, set_config):
    set_config("fleet_mode", "on")
    f.make_source("a")
    # host-a: fine all week, then most fetches failing today.
    _ingest(
        "a", "done", worker="host-a", age_hours=30, cached=95, fetch_failed=5, fetched=1, kept=1
    )
    _ingest(
        "a", "done", worker="host-a", age_hours=1, cached=10, fetch_failed=30, fetched=1, kept=1
    )
    # host-b: always this bad, which is a known cost, not news.
    _ingest(
        "a", "done", worker="host-b", age_hours=30, cached=40, fetch_failed=60, fetched=1, kept=1
    )
    _ingest(
        "a", "done", worker="host-b", age_hours=1, cached=15, fetch_failed=25, fetched=1, kept=1
    )
    # laptop: failing today but on too few fetches to say anything.
    _ingest(
        "a", "done", worker="laptop", age_hours=30, cached=50, fetch_failed=0, fetched=1, kept=1
    )
    _ingest("a", "done", worker="laptop", age_hours=1, cached=2, fetch_failed=10, fetched=1, kept=1)

    assert {
        (a["kind"], a["subject"]) for a in _detect_fleet() if a["kind"] == "worker_fetches_failing"
    } == {("worker_fetches_failing", "host-a")}
    assert not {k for k, _ in _kinds() if k == "worker_fetches_failing"}


def test_a_resolver_going_quiet_fires_per_ats_not_per_source():
    # Lever: nine in ten postings came from the API last week, none today.
    for i in range(20):
        _content(f"https://jobs.lever.co/acme/{i}", "ats text" if i < 18 else "scraped", 40)
    for i in range(12):
        _content(f"https://jobs.lever.co/acme/today{i}", "scraped", 2)
    # Greenhouse: never had an API share to lose.
    for i in range(20):
        _content(f"https://boards.greenhouse.io/x/jobs/{i}", "scraped", 40)
    for i in range(12):
        _content(f"https://boards.greenhouse.io/x/jobs/today{i}", "scraped", 2)
    # A custom host is nobody's resolver.
    for i in range(30):
        _content(f"https://careers.example.com/{i}", "scraped", 2)

    assert _resolvers() == {("resolver_bypassed", "lever")}


def test_a_quiet_day_of_one_companys_own_pages_is_not_a_broken_resolver():
    """2026-11-30: Greenhouse's own pages came through its API as always, but
    most of the day's postings were one company's careers pages, which never
    had."""
    for i in range(60):
        _content(f"https://job-boards.greenhouse.io/x/jobs/{i}", "ats text", 40)
    for i in range(20):
        _content(f"https://maker.example/careers?gh_jid={i}", "static", 40)
    for i in range(10):
        _content(f"https://job-boards.greenhouse.io/x/jobs/today{i}", "ats text", 2)
    for i in range(30):
        _content(f"https://maker.example/careers?gh_jid=today{i}", "static", 2)
    assert _resolvers() == set()

    # The same sites, the API gone quiet on its own pages: that is a break.
    for i in range(30):
        _content(f"https://job-boards.greenhouse.io/x/jobs/later{i}", "scraped", 1)
    assert _resolvers() == {("resolver_bypassed", "greenhouse")}


def test_a_break_shows_through_a_day_of_pages_the_api_never_served():
    for i in range(60):
        _content(f"https://job-boards.greenhouse.io/x/jobs/{i}", "ats text", 40)
    for i in range(20):
        _content(f"https://maker.example/careers?gh_jid={i}", "static", 40)
    for i in range(40):
        _content(f"https://job-boards.greenhouse.io/x/jobs/today{i}", "scraped", 2)
    for i in range(60):
        _content(f"https://maker.example/careers?gh_jid=today{i}", "static", 2)
    assert _resolvers() == {("resolver_bypassed", "greenhouse")}


def test_workday_tenants_are_one_site():
    """Each tenant is its own host, and none has a week of fetches alone."""
    for i in range(30):
        for n in range(4):
            _content(f"https://t{i}.wd5.myworkdayjobs.com/job/{n}", "ats text", 40)
        _content(f"https://T{i}.wd5.myworkdayjobs.com/job/today", "scraped", 2)
    assert _resolvers() == {("resolver_bypassed", "workday")}


def test_every_new_kind_says_what_its_subject_is():
    assert subjects.subject_kind_for("ingest_failing") == "source"
    assert subjects.subject_kind_for("source_feed_empty") == "source"
    assert subjects.subject_kind_for("source_pattern_excludes_all") == "source"
    assert subjects.subject_kind_for("worker_fetches_failing") == "worker"
    assert subjects.subject_kind_for("resolver_bypassed") == "ats"


def _job_content(source, url, reason, age_hours):
    db.execute(
        "INSERT INTO jobs (url, raw_url, company, title, source, active, created_at) "
        "VALUES (%s, %s, 'Acme', 'Engineer', %s, true, now() - make_interval(hours => %s)) "
        "ON CONFLICT (url) DO NOTHING",
        (url, url, source, age_hours),
    )
    _content(url, reason, age_hours)


def test_text_from_the_listing_call_is_ats_text_not_a_collapse(f):
    """gh_point72 read as a collapse from 98% to 47% on 2026-09-06 because 58
    of its 100 content rows said listing text, the path #331 added; only the
    resolver's ats text counted. A board whose text moved from the resolver to
    the listing call is fine; one whose text moved to the scraper is not."""
    f.make_source("moved_to_listing")
    f.make_source("moved_to_scraper")
    for i in range(20):
        _job_content("moved_to_listing", f"https://boards.greenhouse.io/a/jobs/{i}", "ats text", 40)
        _job_content("moved_to_scraper", f"https://boards.greenhouse.io/b/jobs/{i}", "ats text", 40)
    for i in range(12):
        _job_content(
            "moved_to_listing", f"https://boards.greenhouse.io/a/jobs/t{i}", "listing text", 2
        )
        _job_content("moved_to_scraper", f"https://boards.greenhouse.io/b/jobs/t{i}", "scraped", 2)
    # Greenhouse's resolver is serving everyone else, so the fall is the board's.
    for i in range(40):
        _content(f"https://boards.greenhouse.io/c/jobs/t{i}", "ats text", 2)
    found = {
        (a["kind"], a["subject"]) for a in detectors.detect() if a["kind"] == "ats_text_collapse"
    }
    assert found == {("ats_text_collapse", "moved_to_scraper")}


def test_an_aggregator_linking_a_site_with_no_resolver_is_not_a_collapse(f):
    """2026-12-06: the internships list added 61 postings on SuccessFactors
    career sites, which have no resolver and were read without the browser as
    always, and the pooled share fell from 83% to 3% while the two postings on
    sites with a resolver came through it. A list whose own ATS sites stop
    coming through still alerts, however its new sites are read."""
    f.make_source("new_site")
    f.make_source("broken_site")
    for name in ("new_site", "broken_site"):
        for i in range(20):
            _job_content(name, f"https://jobs.lever.co/{name}/{i}", "ats text", 40)
            _job_content(
                name, f"https://{name}.wd1.myworkdayjobs.com/en-US/x/job/{i}", "ats text", 40
            )
        for i in range(3):
            _job_content(name, f"https://careers.{name}.test/old/{i}", "static", 40)
        # Today's postings are mostly on a site this list never linked before.
        for i in range(30):
            _job_content(name, f"https://careers.sf-{name}.test/job/{i}", "static", 2)
    # A tenant first seen today is on Workday's domain, which has a share.
    for i in range(6):
        _job_content("new_site", f"https://fresh.wd5.myworkdayjobs.com/x/job/{i}", "ats text", 2)
        _job_content("new_site", f"https://jobs.lever.co/new_site/t{i}", "ats text", 2)
    for i in range(6):
        _job_content("broken_site", f"https://fresh.wd5.myworkdayjobs.com/b/job/{i}", "static", 2)
        _job_content("broken_site", f"https://jobs.lever.co/broken_site/t{i}", "static", 2)
    # Workday and Lever are serving everyone else, so neither resolver is bypassed.
    for i in range(40):
        _content(f"https://other.wd1.myworkdayjobs.com/x/job/t{i}", "ats text", 2)
        _content(f"https://jobs.lever.co/other/t{i}", "ats text", 2)

    found = {
        (a["kind"], a["subject"])
        for a in _detect_sources()
        if a["kind"] in ("ats_text_collapse", "resolver_bypassed")
    }
    assert found == {("ats_text_collapse", "broken_site")}


def test_boards_on_a_bypassed_resolver_are_its_alert_not_their_own(f):
    """Workday's resolver broke on 2026-11-16, and on 11-20 and 11-21 each of
    138 Workday boards opened its own critical collapse beside the one
    resolver_bypassed that named the cause. The resolver's alert is the one;
    a board on another system still alerts for itself."""
    for name in ("wd_a", "wd_b", "gh_c"):
        f.make_source(name)
    for i in range(20):
        _job_content("wd_a", f"https://a.wd5.myworkdayjobs.com/job/{i}", "ats text", 40)
        _job_content("wd_b", f"https://b.wd5.myworkdayjobs.com/job/{i}", "ats text", 40)
        _job_content("gh_c", f"https://boards.greenhouse.io/c/jobs/{i}", "ats text", 40)
    for i in range(12):
        _job_content("wd_a", f"https://a.wd5.myworkdayjobs.com/job/t{i}", "scraped", 2)
        _job_content("wd_b", f"https://b.wd5.myworkdayjobs.com/job/t{i}", "scraped", 2)
        _job_content("gh_c", f"https://boards.greenhouse.io/c/jobs/t{i}", "scraped", 2)
    for i in range(60):
        _content(f"https://boards.greenhouse.io/d/jobs/t{i}", "ats text", 2)

    found = {
        (a["kind"], a["subject"], a["severity"])
        for a in _detect_sources()
        if a["kind"] in ("ats_text_collapse", "resolver_bypassed")
    }
    assert found == {
        ("resolver_bypassed", "workday", "critical"),
        ("ats_text_collapse", "gh_c", "critical"),
    }


def _board(f, name, url):
    f.make_source(name)
    db.execute("UPDATE sources SET listings_url = %s WHERE name = %s", (url, name))


def test_boards_of_one_format_failing_together_are_one_alert(f):
    """2026-11-14: thirteen Workday boards reached three failures within a
    day, each its own critical alert, where Workday sees about one a day."""
    for i in range(6):
        _board(f, f"wd_{i}", f"https://t{i}.wd5.myworkdayjobs.com/wday/cxs/t{i}/External/jobs")
        for h in (3, 2, 1):
            _ingest(f"wd_{i}", "failed", age_hours=h, error="422 Client Error")
    # A Greenhouse board failing on its own is its own warning.
    _board(f, "gh_gone", "https://boards-api.greenhouse.io/v1/boards/gone/jobs")
    for h in (3, 2, 1):
        _ingest("gh_gone", "failed", age_hours=h, error="404 Client Error")

    found = {(a["kind"], a["subject"], a["severity"]) for a in _detect_boards()}
    assert found == {
        ("ingest_format_failing", "workday", "critical"),
        ("ingest_failing", "gh_gone", "warning"),
    }
    (alert,) = [a for a in _detect_boards() if a["kind"] == "ingest_format_failing"]
    assert alert["detail"]["sources"] == [f"wd_{i}" for i in range(6)]


def test_a_format_that_often_loses_boards_takes_more_to_be_a_break(f):
    """Two boards of a format that loses about two a day is a day's churn."""
    for i in range(60):
        _board(f, f"old_{i}", f"https://boards-api.greenhouse.io/v1/boards/old{i}/jobs")
        age = 24 * (1 + i // 2)
        for h in (age + 2, age + 1, age):
            _ingest(f"old_{i}", "failed", age_hours=h, error="404")
        _ingest(f"old_{i}", "done", age_hours=age - 1, fetched=5, kept=5)
    for i in range(2):
        _board(f, f"new_{i}", f"https://boards-api.greenhouse.io/v1/boards/new{i}/jobs")
        for h in (3, 2, 1):
            _ingest(f"new_{i}", "failed", age_hours=h, error="404")

    assert _kinds() == {("ingest_failing", "new_0"), ("ingest_failing", "new_1")}


def _not_found(token):
    return f"board not found: https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true answered 404"


def test_boards_the_platform_no_longer_has_are_not_the_format_failing(f):
    """2026-12-06: eight Greenhouse boards answered 404 three pulls in a row
    within a day, and raised the format alert, while the format's other
    boards pulled fine. Each is its own board's warning."""
    gone = [f"gh_gone_{i}" for i in range(8)]
    for name in gone:
        _board(f, name, f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs")
        for h in (5, 4, 3):
            _ingest(name, "failed", age_hours=h, error=_not_found(name))
    # The rest of the format pulls fine, so its host is not failing either.
    for i in range(30):
        _board(f, f"gh_fine_{i}", f"https://boards-api.greenhouse.io/v1/boards/fine{i}/jobs")
        for h in (5, 3, 1):
            _ingest(f"gh_fine_{i}", "done", age_hours=h, fetched=5, kept=5)

    assert _kinds() == {("ingest_failing", name) for name in gone}


def test_every_board_not_found_with_nothing_answering_is_the_format_failing(f):
    """An API that moved answers 404 for every board: with no board of the
    format pulling fine since, the not-found answers are the break."""
    gone = [f"gh_gone_{i}" for i in range(8)]
    for name in gone:
        _board(f, name, f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs")
        _ingest(name, "done", age_hours=6, fetched=5, kept=5)
        for h in (5, 4, 3):
            _ingest(name, "failed", age_hours=h, error=_not_found(name))

    assert _kinds() == {
        ("ingest_format_failing", "greenhouse"),
        ("ingest_host_failing", "boards-api.greenhouse.io"),
    }


def test_boards_leaving_a_format_are_not_its_churn(f):
    """The rate a format is judged against is of the failures it counts, so
    boards that left it do not raise the bar for a real break."""
    for i in range(60):
        _board(f, f"old_{i}", f"https://boards-api.greenhouse.io/v1/boards/old{i}/jobs")
        age = 24 * (1 + i // 2)
        for h in (age + 2, age + 1, age):
            _ingest(f"old_{i}", "failed", age_hours=h, error=_not_found(f"old{i}"))
        _ingest(f"old_{i}", "done", age_hours=age - 1, fetched=5, kept=5)
    for i in range(3):
        _board(f, f"new_{i}", f"https://boards-api.greenhouse.io/v1/boards/new{i}/jobs")
        for h in (3, 2, 1):
            _ingest(f"new_{i}", "failed", age_hours=h, error="500 Server Error")

    assert _kinds() == {("ingest_format_failing", "greenhouse")}


def test_poisson_tail():
    from api.health.boards import _poisson_tail

    assert _poisson_tail(0, 3.0) == 1.0
    assert abs(_poisson_tail(1, 2.0) - (1 - math.exp(-2.0))) < 1e-12
    assert _poisson_tail(13, 0.9) < 1e-9
