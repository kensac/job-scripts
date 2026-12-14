"""Taleo Business Edition board behavior over NVR's career site feed as served
on 2026-12-13 (two items, descriptions shortened), and the error page a
tenant that left TBE redirects to."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_URL = "https://phg.tbe.taleo.net/phg01/ats/servlet/Rss?org=NVRINC&cws=52"

_HEAD = b"""<?xml version="1.0" encoding="UTF-8" ?>
<?xml-stylesheet type="text/xsl" href="https://phg.tbe.taleo.net/phg01/ats/rss/taleorssfeed.xsl" ?>
<?xml-stylesheet type="text/css" href="https://phg.tbe.taleo.net/phg01/ats/rss/taleorssfeed.css" ?>
<rss xmlns:taleo="urn:TBERss" version="2.0">
<channel>
<title>NVR Inc Job Feed</title>
<link>https://phg.tbe.taleo.net/dispatcher/servlet/DispatcherServlet?org=NVRINC&amp;act=redirectCws&amp;cws=52</link>
<language>en_US</language>
<pubDate>12/11/26 4:07 PM</pubDate>
<ttl>60</ttl>
"""
_ENGINEER = b"""<item>
<title>Lead Security Engineer</title>
<link>https://phg.tbe.taleo.net/phg01/ats/careers/requisition.jsp?org=NVRINC&amp;cws=52&amp;rid=38093</link>
<description> NVR, Inc. is seeking a Lead Security Engineer to work on site in Reston, VA. </description>
<pubDate>Fri, 11 Dec 2026 16:07:02 GMT</pubDate>
<taleo:reqId>38093</taleo:reqId>
<taleo:location>VA - Reston</taleo:location>
<taleo:locationState>VA</taleo:locationState>
<taleo:locationCity>Reston</taleo:locationCity>
<taleo:department>NVR Technology</taleo:department>
<taleo:html-description>&lt;p&gt;NVR, Inc. is seeking a &lt;strong&gt;Lead Security Engineer&lt;/strong&gt; to work on site in Reston, VA.&lt;/p&gt;</taleo:html-description>
</item>
"""
# The one posting of NVR's 69 that names no city: its place is the
# tenant's own label for it.
_INTERN = b"""<item>
<title>Campus - Mortgage Finance Summer Intern</title>
<link>https://phg.tbe.taleo.net/phg01/ats/careers/requisition.jsp?org=NVRINC&amp;cws=52&amp;rid=37825</link>
<description> Our internship program offers a real-world experience. </description>
<pubDate>Wed, 26 Aug 2026 13:53:37 GMT</pubDate>
<taleo:reqId>37825</taleo:reqId>
<taleo:location>SC - Myrtle Beach</taleo:location>
<taleo:locationCountry>US</taleo:locationCountry>
<taleo:department>257-Myrtle Beach</taleo:department>
<taleo:html-description>&lt;p&gt;Our internship program offers a real-world experience.&lt;/p&gt;</taleo:html-description>
</item>
"""
_TAIL = b"</channel>\n</rss>\n"
# What a tenant no longer on its instance redirects to (VPH, 2026-12-13).
_ERROR_PAGE = b"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">

<html>
<head>
<title>Come Back Soon | Taleo Business Edition</title>
</head>
<body></body>
</html>
"""


def _serve(monkeypatch, body: bytes):
    asked: list[str] = []
    monkeypatch.setattr(
        client.session, "get", lambda url, **kw: asked.append(url) or BoardResponse(body)
    )
    return asked


def test_a_tbe_feed_is_read_whole_in_one_call(monkeypatch):
    asked = _serve(monkeypatch, _HEAD + _ENGINEER + _INTERN + _TAIL)
    engineer, intern = formats.fetch_listings(_URL, "NVR")
    assert asked == [_URL]
    # The posting is the career site's v2 page, the spelling the catalog
    # already holds, not the older requisition.jsp the feed links.
    assert engineer.url == (
        "https://phg.tbe.taleo.net/phg01/ats/careers/v2/viewRequisition?org=NVRINC&cws=52&rid=38093"
    )
    assert (engineer.title, engineer.company, engineer.locations) == (
        "Lead Security Engineer",
        "NVR",
        ["Reston, VA"],
    )
    assert engineer.description == (
        "Lead Security Engineer\n\nReston, VA\n\nNVR, Inc. is seeking a \n"
        "Lead Security Engineer\n to work on site in Reston, VA."
    )
    # pubDate is later than the posting's own datePosted, so it is not read.
    assert engineer.date_posted == 0
    assert engineer.raw == {
        "reqId": "38093",
        "pubDate": "Fri, 11 Dec 2026 16:07:02 GMT",
        "location": "VA - Reston",
        "department": "NVR Technology",
    }
    assert intern.locations == ["SC - Myrtle Beach"]
    assert intern.url.endswith("?org=NVRINC&cws=52&rid=37825")


def test_a_requisition_listed_twice_is_one_posting(monkeypatch):
    _serve(monkeypatch, _HEAD + _ENGINEER + _ENGINEER + _TAIL)
    assert len(formats.fetch_listings(_URL, "NVR")) == 1


def test_a_tbe_site_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, _HEAD + _TAIL)
    assert formats.fetch_listings(_URL, "NVR") == []


def test_a_reply_that_is_not_a_tbe_feed_fails_the_pull(monkeypatch):
    _serve(monkeypatch, _ERROR_PAGE)
    with pytest.raises(ValueError):
        formats.fetch_listings(_URL, "NVR")
    # An RSS document without TBE's namespace is some other feed.
    _serve(monkeypatch, b'<?xml version="1.0"?>\n<rss version="2.0"><channel/></rss>')
    with pytest.raises(ValueError, match="not a Taleo Business Edition feed"):
        formats.fetch_listings(_URL, "NVR")


def test_a_feed_url_without_its_career_site_is_refused(monkeypatch):
    asked = _serve(monkeypatch, _HEAD + _TAIL)
    with pytest.raises(ValueError, match="names no Taleo Business Edition career site"):
        formats.fetch_listings("https://phg.tbe.taleo.net/phg01/ats/servlet/Rss?org=NVRINC", "NVR")
    assert asked == []


@pytest.mark.parametrize(
    "url, kind",
    [
        (_URL, "taleo_business"),
        ("https://tre.tbe.taleo.net/tre01/ats/servlet/Rss?org=SENECOLL4&cws=42", "taleo_business"),
        # The search page and a posting are not the feed.
        (
            "https://phg.tbe.taleo.net/phg01/ats/careers/v2/searchResults?org=NVRINC&cws=52",
            "sheet_era",
        ),
        (
            "https://phg.tbe.taleo.net/phg01/ats/careers/v2/viewRequisition"
            "?org=NVRINC&cws=52&rid=38093",
            "sheet_era",
        ),
        # The feed's path on a host that is not TBE's.
        ("https://example.com/phg01/ats/servlet/Rss?org=NVRINC&cws=52", "sheet_era"),
        # An enterprise careersection on taleo.net stays its own format.
        ("https://textron.taleo.net/careersection/bell/jobsearch.ftl?lang=en", "taleo"),
    ],
)
def test_only_the_feed_is_a_tbe_listings_url(url, kind):
    assert formats.kind(url) == kind


def test_a_posting_is_on_the_instance_its_feed_links(monkeypatch):
    """A feed asked on another instance redirects to the tenant's own
    (Alexandria's, asked on phf02, answered phe03's on 2026-12-13); the
    posting is where the link says."""
    _serve(monkeypatch, _HEAD + _ENGINEER + _TAIL)
    (p,) = formats.fetch_listings(
        "https://phf.tbe.taleo.net/phf02/ats/servlet/Rss?org=NVRINC&cws=52", "NVR"
    )
    assert p.url.startswith("https://phg.tbe.taleo.net/phg01/ats/careers/v2/viewRequisition?")


def test_a_row_the_pull_cannot_read_makes_it_partial(monkeypatch):
    """A row with no requisition link is still a listed posting: dropped, it
    would read as closed."""
    unlinked = _INTERN.replace(
        b"https://phg.tbe.taleo.net/phg01/ats/careers/requisition.jsp?org=NVRINC&amp;cws=52&amp;rid=37825",
        b"",
    )
    _serve(monkeypatch, _HEAD + _ENGINEER + unlinked + _TAIL)
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(_URL, "NVR")
    assert [p.title for p in raised.value.postings] == ["Lead Security Engineer"]
