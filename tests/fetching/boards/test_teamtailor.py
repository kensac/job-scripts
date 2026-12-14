"""Teamtailor board behavior over feeds served on 2026-11-01: RoadSync's
jobs.rss (one item, description shortened) and Noda's, which was empty."""

from __future__ import annotations

import datetime

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.teamtailor import teamtailor_board_on_page, teamtailor_board_page
from tests.fetching.boards.responses import BoardResponse

_URL = "https://roadsync.teamtailor.com/jobs.rss"

_HEAD = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:tt="https://teamtailor.com/locations">
  <channel>
    <title>RoadSync</title>
    <description/>
    <link>https://roadsync.teamtailor.com/jobs</link>
"""
_ITEM = b"""<item>
      <title>Account Executive</title>
      <description>&lt;h3&gt;&lt;strong&gt;About us and why we&#8217;re hiring...&lt;/strong&gt;&lt;/h3&gt;&lt;p&gt;RoadSync is revolutionizing the logistics industry.&lt;/p&gt;</description>
      <pubDate>Mon, 05 Oct 2026 10:01:27 -0400</pubDate>
      <link>https://roadsync.teamtailor.com/jobs/8500045-account-executive</link>
      <remoteStatus>hybrid</remoteStatus>
      <guid>9adc744f-6922-4194-b4af-c24fc36d1b02</guid>
      <tt:locations>
        <tt:location>
          <tt:name>Atlanta, GA</tt:name>
          <tt:address/>
          <tt:zip>30334</tt:zip>
          <tt:city>Atlanta</tt:city>
          <tt:country>United States</tt:country>
        </tt:location>
      </tt:locations>
      <tt:department>Sales</tt:department>
      <tt:role>Account Executive</tt:role>
    </item>
"""
_TAIL = b"  </channel>\n</rss>\n"


def _serve(monkeypatch, body: bytes):
    asked: list[str] = []
    monkeypatch.setattr(
        client.session, "get", lambda url, **kw: asked.append(url) or BoardResponse(body)
    )
    return asked


def test_teamtailor_reads_every_posting_with_its_text_in_one_call(monkeypatch):
    asked = _serve(monkeypatch, _HEAD + _ITEM + _TAIL)
    (p,) = formats.fetch_listings(_URL, "RoadSync")
    assert asked == [_URL]
    assert formats.kind(_URL) == "teamtailor"
    assert p.url == "https://roadsync.teamtailor.com/jobs/8500045-account-executive"
    assert p.locations == ["Atlanta, GA"]
    assert p.date_posted == int(
        datetime.datetime(2026, 10, 5, 14, 1, 27, tzinfo=datetime.UTC).timestamp()
    )
    assert p.description == (
        "Account Executive\n\nAtlanta, GA\n\nAbout us and why we're hiring...\n"
        "RoadSync is revolutionizing the logistics industry."
    )
    assert p.raw == {
        "guid": "9adc744f-6922-4194-b4af-c24fc36d1b02",
        "pubDate": "Mon, 05 Oct 2026 10:01:27 -0400",
        "remoteStatus": "hybrid",
        "department": "Sales",
        "locations": ["Atlanta, GA"],
    }


def test_teamtailor_board_with_no_openings_is_empty(monkeypatch):
    _serve(
        monkeypatch,
        b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:tt="https://teamtailor.com/locations">
  <channel>
    <title>Noda</title>
    <description>Open positions at Noda</description>
    <link>https://noda-1720000970.teamtailor.com/jobs</link>
  </channel>
</rss>
""",
    )
    assert formats.fetch_listings("https://noda-1720000970.teamtailor.com/jobs.rss", "Noda") == []


def test_teamtailor_page_that_is_not_the_feed_fails_the_pull(monkeypatch):
    _serve(monkeypatch, b"<html><head><title>Teamtailor - 404</title></head></html>")
    with pytest.raises(ValueError):
        formats.fetch_listings(_URL, "RoadSync")


def test_teamtailor_careers_page_is_not_the_feed():
    assert formats.kind("https://roadsync.teamtailor.com/jobs") == "sheet_era"


def test_a_career_site_on_the_employers_domain_serves_the_same_feed(monkeypatch):
    url = "https://careers.wearegap.com/jobs.rss"
    asked = _serve(monkeypatch, _HEAD + _ITEM + _TAIL)
    assert formats.kind(url) == "teamtailor"
    (p,) = formats.fetch_listings(url, "Growth Acceleration Partners")
    assert asked == [url]
    assert p.title == "Account Executive"


def test_an_rss_feed_that_is_not_teamtailors_fails_the_pull(monkeypatch):
    # Some other site's /jobs.rss: an RSS document without Teamtailor's
    # locations namespace.
    _serve(
        monkeypatch,
        b'<?xml version="1.0"?>\n<rss version="2.0"><channel><title>Blog</title>'
        b"<item><title>We are hiring</title><link>https://acme.com/blog/1</link></item>"
        b"</channel></rss>",
    )
    with pytest.raises(ValueError, match="not a Teamtailor feed"):
        formats.fetch_listings("https://acme.com/jobs.rss", "Acme")


# The head of careers.wearegap.com, 2026-11-28, trimmed to the feed link and
# one asset.
_CUSTOM_DOMAIN_PAGE = """<html><head>
<link rel="alternate" type="application/rss+xml" title="Jobs"
 href="https://careers.wearegap.com/jobs.rss" />
<link rel="stylesheet" href="https://assets-aws.teamtailor-cdn.com/assets/packs/css/careersite.css">
</head><body></body></html>"""


def test_a_career_site_on_the_employers_domain_names_its_feed_in_its_head():
    (board,) = teamtailor_board_on_page("https://careers.wearegap.com/", _CUSTOM_DOMAIN_PAGE)
    assert board.listings_url == "https://careers.wearegap.com/jobs.rss"
    assert board.slug == "careers.wearegap.com"
    assert formats.kind(board.listings_url) == "teamtailor"


def test_a_feed_link_without_teamtailors_assets_is_some_other_sites():
    page = _CUSTOM_DOMAIN_PAGE.replace("teamtailor-cdn.com", "example-cdn.com")
    assert teamtailor_board_on_page("https://careers.wearegap.com/", page) == ()
    # A Teamtailor page whose feed link is not the jobs feed names no board.
    other = _CUSTOM_DOMAIN_PAGE.replace("/jobs.rss", "/blog.rss")
    assert teamtailor_board_on_page("https://careers.wearegap.com/", other) == ()


# careers.humand.co's head, 2026-12-14: a site in several languages links
# the feed under the page's language. /jobs.rss lists the same 24 postings.
_LANGUAGE_PAGE = """<html><head>
<link rel="alternate" type="application/rss+xml" title="Jobs"
 href="https://careers.humand.co/en/jobs.rss" />
<link rel="preload" href="https://assets-aws.teamtailor-cdn.com/assets/careersite/Roboto-latin-basic-739f7cad.woff2">
</head><body></body></html>"""


def test_a_feed_under_the_pages_language_is_the_hosts_feed():
    (board,) = teamtailor_board_on_page("https://careers.humand.co/en/", _LANGUAGE_PAGE)
    assert board.listings_url == "https://careers.humand.co/jobs.rss"
    assert formats.kind(board.listings_url) == "teamtailor"


# Linaro's careers page as rendered, 2026-12-14: Teamtailor's jobs widget
# renders the postings of the career site it reads, careers.linaro.org.
_WIDGET_PAGE = """<script src="https://scripts.teamtailor-cdn.com/widgets/eu-pink/jobs.js"
 async charset="utf-8"></script><div class="teamtailor-jobs-widget" data-teamtailor-limit="20">
<ul><li><a href="https://careers.linaro.org/jobs/6900428-senior-software-engineer">
Senior Software Engineer</a></li></ul></div>"""


def test_a_jobs_widget_names_the_career_site_its_postings_are_on():
    (board,) = teamtailor_board_on_page("https://www.linaro.org/careers", _WIDGET_PAGE)
    assert board.listings_url == "https://careers.linaro.org/jobs.rss"


# A NewStore posting page, 2026-12-14: its own server renders Teamtailor's
# postings at its own addresses, with Teamtailor's images and no career site.
_SERVER_RENDERED_PAGE = """<a href="/careers/8438745-vp-engineering">VP Engineering</a>
<img class="role-contact-photo" src="https://images.teamtailor-cdn.com/images/s3/teamtailor-production/square_226-v4/image_uploads/951db4c9/original.jpeg">"""


def test_a_page_with_only_teamtailors_images_names_no_career_site():
    assert (
        teamtailor_board_on_page("https://www.newstore.com/careers/", _SERVER_RENDERED_PAGE) == ()
    )


def test_a_powered_by_link_names_the_career_site_that_carried_it():
    stored = "https://www.teamtailor.com/?utm_campaign=poweredby&utm_content=careers.humand.co"
    assert teamtailor_board_page(stored) == "https://careers.humand.co/"
    assert teamtailor_board_page("https://www.teamtailor.com/en/pricing") is None
    assert teamtailor_board_page("https://careers.humand.co/?utm_content=x") is None
