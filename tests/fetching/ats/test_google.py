"""core.fetching.ats: Google's careers site, read from the posting data its
page embeds, over a row copied from a live page on 2026-12-01 with each
section cut short."""

from __future__ import annotations

import json

import pytest

from api import db
from api.ai import verdicts
from core.fetching.ats import resolvers
from core.fetching.ats.common import Status
from core.fetching.ats.google import GOOGLE
from core.fetching.ats.mail_domains import is_ats_email_domain
from tests.factories import f as f
from tests.fetching.ats.responses import AtsResponse

JOB_ID = "81598080377332422"
PAGE = f"https://www.google.com/about/careers/applications/jobs/results/{JOB_ID}"

ROW = [
    JOB_ID,
    "Software Engineer III, AI Agent Architecture",
    "https://www.google.com/about/careers/applications/signin?jobId=x",
    [None, "<ul>\n<li>Build solutions primarily using the GCP AI Stack.</li>\n</ul>"],
    [
        None,
        "<h3>Minimum qualifications:</h3><ul>\n"
        "<li>Bachelor's degree or equivalent practical experience.<br></li>\n</ul>",
    ],
    "projects/gweb-careers-proto/tenants/t/companies/c",
    None,
    "Google",
    "en-US",
    [
        ["Sunnyvale, CA, USA", ["Sunnyvale, CA, USA"], "Sunnyvale", None, "CA", "US"],
        ["Irvine, CA, USA", ["Irvine, CA, USA"], "Irvine", None, "CA", "US"],
    ],
    [None, "<p>Google Cloud's software engineers develop the next-generation technologies.</p>"],
    [2, 4, 3],
    [1794951615, 981000000],
    [1794951615, 981000000],
    [1794951616, 102000000],
    [None, "In most instances, this position requires in-person interviews."],
    None,
    None,
    [None, "Note: you will have an opportunity to share your preferred working location."],
    [None, "<ul>\n<li>Bachelor's degree or equivalent practical experience.</li>\n</ul>"],
    2,
]


def _page(data) -> str:
    """A careers page around its first data block, as the site writes it."""
    return (
        "<html><body><nav>How we hire</nav><div>3,017 jobs matched</div>"
        "<script nonce=\"n\">AF_initDataCallback({key: 'ds:0', hash: '1', data:"
        f"{json.dumps(data)}, sideChannel: {{}}}});</script>"
        "<script nonce=\"n\">AF_initDataCallback({key: 'ds:1', hash: '2', data:[[]], "
        "sideChannel: {}});</script></body></html>"
    )


def _serve(monkeypatch, text, status_code=200):
    asked: list[str] = []
    monkeypatch.setattr(
        GOOGLE,
        "get",
        lambda url: asked.append(url) or AtsResponse(status_code=status_code, text=text),
    )
    return asked


@pytest.mark.parametrize(
    "url",
    [
        PAGE,
        f"https://careers.google.com/jobs/results/{JOB_ID}-software-engineer-iii/",
        f"https://www.google.com/about/careers/applications/jobs/results/{JOB_ID}-software?hl=en",
    ],
)
def test_the_posting_is_read_from_its_page_data_not_the_site(monkeypatch, url):
    asked = _serve(monkeypatch, _page([ROW]))
    result = resolvers.resolve(url)
    assert asked == [PAGE]
    assert result.ok and result.source == "google"
    assert result.text == (
        "Software Engineer III, AI Agent Architecture\n\n"
        "Sunnyvale, CA, USA; Irvine, CA, USA\n\n"
        "In most instances, this position requires in-person interviews.\n\n"
        "Note: you will have an opportunity to share your preferred working location.\n\n"
        "Minimum qualifications:\n\nBachelor's degree or equivalent practical experience.\n\n"
        "About the job\n\n"
        "Google Cloud's software engineers develop the next-generation technologies.\n\n"
        "Responsibilities\n\nBuild solutions primarily using the GCP AI Stack."
    )
    assert "jobs matched" not in result.text


def test_a_posting_no_longer_open_is_gone(monkeypatch):
    _serve(monkeypatch, _page([]))
    assert resolvers.resolve(PAGE).status is Status.GONE


@pytest.mark.parametrize(
    "text",
    [
        # A page without the block: the site changed shape.
        "<html><body>How we hire</body></html>",
        # A row for another posting.
        _page([["1", *ROW[1:]]]),
        # A row shorter than the fields read.
        _page([ROW[:5]]),
    ],
)
def test_a_page_of_another_shape_is_no_closure(monkeypatch, text):
    _serve(monkeypatch, text)
    assert resolvers.resolve(PAGE).status is Status.ERROR


def test_only_a_posting_on_googles_careers_site_matches():
    assert not GOOGLE.matches("https://www.google.com/about/careers/applications/jobs/results")
    elsewhere = f"https://evil.example/about/careers/applications/jobs/results/{JOB_ID}"
    assert not GOOGLE.matches(elsewhere)
    assert resolvers.canonicalize(f"https://careers.google.com/jobs/results/{JOB_ID}-x/") == PAGE


def test_google_adds_no_mail_domain():
    assert not is_ats_email_domain("google.com")
    assert not is_ats_email_domain("careers.google.com")


def _no_page(monkeypatch):
    async def page(url, *args):
        raise AssertionError("the careers page is the site, not the posting")

    monkeypatch.setattr("api.fetching.fetch_static", page)
    monkeypatch.setattr("api.fetching.fetch_page", page)


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ["static_first", "chromium"])
@pytest.mark.parametrize(
    "text",
    ["<html><body>How we hire</body></html>", _page([["1", *ROW[1:]]])],
)
async def test_a_posting_the_resolver_cannot_read_never_stores_the_site(
    f, monkeypatch, engine, text
):
    db.execute("UPDATE app_config SET value = %s WHERE key = 'fetch_engine'", (db.jsonb(engine),))
    f.make_job(url=PAGE)
    _serve(monkeypatch, text)
    _no_page(monkeypatch)
    assert await verdicts.refresh_content(PAGE) == (None, None)
    rows = db.query("SELECT status, method, content FROM page_fetches WHERE url = %s", (PAGE,))
    assert rows == [{"status": "failed", "method": verdicts.GOOGLE_UNREAD, "content": None}]


@pytest.mark.asyncio
async def test_a_posting_the_resolver_reads_is_stored_as_its_own_text(f, monkeypatch):
    f.make_job(url=PAGE)
    _serve(monkeypatch, _page([ROW]))
    _no_page(monkeypatch)
    text, closure = await verdicts.refresh_content(PAGE)
    assert closure is None and text and text.startswith("Software Engineer III")
