"""Cognizant board behavior over its careers feed and list page, shaped like
the live replies on 2026-12-13: two feed rows verbatim but for their
descriptions, trimmed, and the list page's results grid."""

from __future__ import annotations

import datetime
import xml.etree.ElementTree as ET

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

FEED_URL = "https://careers.cognizant.com/global-en/jobs/xml/"
LIST_URL = "https://careers.cognizant.com/global-en/jobs/"

_HEAD = b"""<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<source>
  <publisher>Cognizant</publisher>
  <publisherUrl>https://www.cognizant.com/</publisherUrl>
  <lastBuildDate>Sun, 13 Dec 2026 19:55:22 GMT</lastBuildDate>
  """
_JOBS = b"""<job>
    <title><![CDATA[Product Sales Consultant (Back-Up Exec)]]></title>
    <date><![CDATA[Sun, 13 Dec 2026 19:52:29 GMT]]></date>
    <requisitionid><![CDATA[00071297191]]></requisitionid>
    <referencenumber><![CDATA[00071297191]]></referencenumber>
    <apijobid><![CDATA[00071297191]]></apijobid>
    <url><![CDATA[https://careers.cognizant.com/global-en/jobs/00071297191/product-sales-consultant-back-up-exec/]]></url>
    <company><![CDATA[Cognizant]]></company>
    <city><![CDATA[Melbourne]]></city>
    <state><![CDATA[Victoria]]></state>
    <country><![CDATA[Australia]]></country>
    <postalcode><![CDATA[]]></postalcode>
    <description><![CDATA[<p><strong>About the role</strong></p><p>As a Product Sales Consultant, you will make an impact by driving predictable revenue growth.</p>]]></description>
    <jobtype><![CDATA[Full-time]]></jobtype>
    <category><![CDATA[Consulting]]></category>
    <sourcename><![CDATA[JB-17840]]></sourcename>
    <remotetype><![CDATA[Hybrid remote]]></remotetype>
    <lastactivitydate><![CDATA[Mon, 14 Dec 2026 01:50:10 GMT]]></lastactivitydate>
  </job>
<job>
    <title><![CDATA[Sailpoint architect]]></title>
    <date><![CDATA[Sun, 13 Dec 2026 18:30:00 GMT]]></date>
    <requisitionid><![CDATA[20000407883]]></requisitionid>
    <referencenumber><![CDATA[20000407883]]></referencenumber>
    <apijobid><![CDATA[20000407883]]></apijobid>
    <url><![CDATA[https://careers.cognizant.com/global-en/jobs/20000407883/sailpoint-architect/]]></url>
    <company><![CDATA[Cognizant]]></company>
    <city><![CDATA[BANGALORE]]></city>
    <state><![CDATA[Karnataka]]></state>
    <country><![CDATA[India]]></country>
    <postalcode><![CDATA[]]></postalcode>
    <description><![CDATA[As a SailPoint Architect at Cognizant, you will be a pivotal leader.]]></description>
    <jobtype><![CDATA[]]></jobtype>
    <category><![CDATA[]]></category>
    <sourcename><![CDATA[JB-17840]]></sourcename>
    <remotetype><![CDATA[Hybrid remote]]></remotetype>
    <lastactivitydate><![CDATA[Fri, 11 Dec 2026 19:50:11 GMT]]></lastactivitydate>
  </job>
"""
FEED = _HEAD + _JOBS + b"</source>"


def _list_page(count: int) -> str:
    return (
        '<html><body><section class="main-col" id="results">'
        f'<div class="grid job-listing" id="js-job-search-results" data-results="{count}">'
        '<div class="card card-job" data-id="00071297191"></div></div></section></body></html>'
    )


def _serve(monkeypatch, feed: bytes, page: str):
    """The feed and the list page at their URLs, every URL asked recorded."""
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(feed if url == FEED_URL else page)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_cognizant_reads_the_feed_and_holds_it_to_the_list_count(monkeypatch):
    asked = _serve(monkeypatch, FEED, _list_page(2))
    consultant, architect = formats.fetch_listings(FEED_URL, "Cognizant")
    assert asked == [FEED_URL, LIST_URL]
    assert consultant.title == "Product Sales Consultant (Back-Up Exec)"
    assert consultant.url == (
        "https://careers.cognizant.com/global-en/jobs/00071297191/product-sales-consultant-back-up-exec"
    )
    assert consultant.locations == ["Melbourne, Victoria, Australia"]
    assert consultant.date_posted == int(
        datetime.datetime(2026, 12, 13, 19, 52, 29, tzinfo=datetime.UTC).timestamp()
    )
    assert consultant.raw["requisitionid"] == "00071297191"
    assert consultant.raw["remotetype"] == "Hybrid remote"
    assert architect.locations == ["BANGALORE, Karnataka, India"]
    # The page adds the employment information the feed's text lacks, so
    # the posting page is read for the text.
    assert consultant.description == architect.description == ""
    assert {p.company for p in (consultant, architect)} == {"Cognizant"}


def test_cognizant_short_of_the_list_count_is_partial(monkeypatch):
    _serve(monkeypatch, FEED, _list_page(3))
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(FEED_URL, "Cognizant")
    assert len(raised.value.postings) == 2


def test_an_empty_cognizant_feed_is_an_empty_board_only_when_the_list_says_so(monkeypatch):
    empty = _HEAD + b"</source>"
    _serve(monkeypatch, empty, _list_page(0))
    assert formats.fetch_listings(FEED_URL, "Cognizant") == []
    _serve(monkeypatch, empty, _list_page(1840))
    with pytest.raises(PartialPull):
        formats.fetch_listings(FEED_URL, "Cognizant")


def test_a_cognizant_list_page_without_its_count_fails_the_pull(monkeypatch):
    _serve(monkeypatch, FEED, "<html><body><h1>Page not found</h1></body></html>")
    with pytest.raises(ValueError, match="states no count"):
        formats.fetch_listings(FEED_URL, "Cognizant")


def test_a_reply_that_is_not_the_feed_fails_the_pull(monkeypatch):
    _serve(monkeypatch, b"<html><body>Not found</body></html>", _list_page(0))
    with pytest.raises(ValueError, match="not a <source> document"):
        formats.fetch_listings(FEED_URL, "Cognizant")


def test_a_truncated_cognizant_feed_fails_the_pull(monkeypatch):
    """A download cut short never closes, and is not read as a short board."""
    _serve(monkeypatch, _HEAD + _JOBS[:-300], _list_page(1))
    with pytest.raises(ET.ParseError):
        formats.fetch_listings(FEED_URL, "Cognizant")


def test_a_cognizant_feed_declaring_a_doctype_is_refused(monkeypatch):
    feed = FEED.replace(b"<source>", b'<!DOCTYPE source [<!ENTITY a "a">]>\n<source>', 1)
    _serve(monkeypatch, feed, _list_page(2))
    with pytest.raises(ValueError, match="DOCTYPE"):
        formats.fetch_listings(FEED_URL, "Cognizant")
