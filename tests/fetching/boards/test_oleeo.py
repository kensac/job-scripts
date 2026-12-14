"""Oleeo board behavior over replies copied from Precision Castparts' board
on 2026-12-13 and trimmed: its Atom feed (three entries, one listed twice as
the feed lists four opportunities) and its search list's first page (the
count, the RSS link and one tile); Lazard's empty list the same day."""

from __future__ import annotations

import datetime

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_HOST = "https://pcctalentacquisitionportal.tal.net"
_FEED = f"{_HOST}/vx/mobile-0/appcentre-1/brand-7/candidate/jobboard/vacancy/3/feed"
_LIST = f"{_HOST}/vx/mobile-0/appcentre-1/brand-7/candidate/jobboard/vacancy/3/adv/"
_POSTING = f"{_HOST}/vx/mobile-0/appcentre-ext/brand-7/candidate/so/pm/1/pl/3/opp/"


def _entry(opp: str, title: str, city: str, state: str, published: str) -> str:
    url = f"{_POSTING}{opp}/en-GB"
    return f"""
  <entry xml:base="{url}">
    <id>{url}</id>
    <link rel="alternate" href="{url}?instant=apply" type="text/html"/>
    <title>{title}</title>
    <updated>{published}</updated>
    <published>{published}</published>
    <content type="xhtml">
      <div xmlns="http://www.w3.org/1999/xhtml">Title:{title}<br/>
City:{city}<br/>
State:{state}<br/>
</div>
    </content>
  </entry>"""


_MILLWRIGHT = _entry(
    "24138-Licensed-Journeyman-Millwright-LPC",
    "Licensed Journeyman Millwright LPC",
    "Portland",
    "Oregon",
    "2026-11-24T08:00:00Z",
)
_ENTRIES = (
    _entry(
        "25568-Quality-Director", "Quality Director", "Tulsa", "Oklahoma", "2026-12-13T20:00:00Z"
    )
    + _MILLWRIGHT
    + _MILLWRIGHT
)


def _feed(entries: str = _ENTRIES) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>{_FEED}</id>
  <link rel="self" href="{_FEED}" type="application/atom+xml"/>
  <title>JOB SEARCH</title>
  <updated>2026-12-14T02:15:44Z</updated>{entries}
</feed>""".encode()


def _list(result: str, feed: str = _FEED) -> str:
    return f"""<!DOCTYPE html><html lang="en-GB"><body>
<div id="advanced_search_rc"><h1 class="section job-board-title solr-search-view">JOB SEARCH</h1>
<div class="latest_opps_rss_holder"><a type="application/atom+xml" href="{feed}"
 title="Subscribe to our RSS feed" class="rss_link" id="latest_opportunities_rss">
 <span class="rss-icon"> </span> RSS feed </a></div>
<div class="search-results"><div id="jobsearch_instructions"></div>
<form method="GET" class="form-inline"><label for='fulltext_field_search'>Filter on keywords</label>
<input type="text" id="fulltext_field_search" name="ftq" value="" placeholder="Title" /></form>
{result}
</div></div></body></html>"""


def _matched(count: str) -> str:
    return f"""<div class="results_meta"><div></div><h2 role="alert">{count} results match!</h2></div>
<ul id="tile-results-list"><li class="col-md-6 opp-container" id="oppid-25568" data-oppid="25568">
<h3 class="candidate-opp-field-2"><a class="subject" href="{_POSTING}25568-Quality-Director/en-GB">
Quality Director </a></h3></li></ul>"""


_NONE = '<p id="no_results_message">Sorry, we currently have no active opportunities. </p>'


def _serve(monkeypatch, feed: bytes, page: str):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(feed if url == _FEED else page)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_oleeo_reads_the_feed_held_to_the_rows_its_list_counts(monkeypatch):
    """Three rows, one opportunity listed twice: the list's count is of rows."""
    asked = _serve(monkeypatch, _feed(), _list(_matched("3")))
    out = formats.fetch_listings(_FEED, "Precision Castparts")
    assert [p.title for p in out] == ["Quality Director", "Licensed Journeyman Millwright LPC"]
    assert out[0].url == f"{_POSTING}25568-Quality-Director/en-GB"
    assert out[0].locations == ["Tulsa, Oklahoma"]
    assert out[0].date_posted == int(
        datetime.datetime(2026, 12, 13, 20, tzinfo=datetime.UTC).timestamp()
    )
    assert out[0].description == ""
    assert {p.company for p in out} == {"Precision Castparts"}
    assert asked == [_FEED, _LIST]


def test_oleeo_short_of_its_count_is_partial(monkeypatch):
    """The distinct postings are not the count; only the rows are."""
    _serve(monkeypatch, _feed(), _list(_matched("858")))
    with pytest.raises(PartialPull) as caught:
        formats.fetch_listings(_FEED, "Precision Castparts")
    assert len(caught.value.postings) == 2
    _serve(monkeypatch, _feed(), _list(_matched("2")))
    with pytest.raises(PartialPull):
        formats.fetch_listings(_FEED, "Precision Castparts")


def test_an_empty_oleeo_board_is_an_empty_pull(monkeypatch):
    _serve(monkeypatch, _feed(""), _list(_NONE))
    assert formats.fetch_listings(_FEED, "Lazard") == []


def test_a_list_that_is_not_the_feeds_board_fails_the_pull(monkeypatch):
    other = _FEED.replace("vacancy/3", "vacancy/4")
    _serve(monkeypatch, _feed(), _list(_matched("3"), feed=other))
    with pytest.raises(ValueError, match="not the search list"):
        formats.fetch_listings(_FEED, "Precision Castparts")


def test_a_captcha_in_place_of_the_list_fails_the_pull(monkeypatch):
    captcha = "<html><head><title>Quick Check Needed</title></head><body></body></html>"
    _serve(monkeypatch, _feed(), captcha)
    with pytest.raises(ValueError, match="not the search list"):
        formats.fetch_listings(_FEED, "Precision Castparts")


def test_a_list_with_neither_a_count_nor_a_notice_fails_the_pull(monkeypatch):
    _serve(monkeypatch, _feed(), _list(""))
    with pytest.raises(ValueError, match="states no count"):
        formats.fetch_listings(_FEED, "Precision Castparts")


def test_a_reply_that_is_not_an_atom_feed_fails_the_pull(monkeypatch):
    _serve(monkeypatch, b"<html><body>Quick Check Needed</body></html>", _list(_matched("3")))
    with pytest.raises(ValueError, match="not an Atom feed"):
        formats.fetch_listings(_FEED, "Precision Castparts")
