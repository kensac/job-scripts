"""Paycor Recruiting board behavior over the Atom feed Mobile Video Guard's
careers site served on 2026-11-28, trimmed to the elements read and
shortened text."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.paycor import paycor_board_of, read_paycor

_CLIENT = "8a7883c68657c6df0186611b1578081b"
_URL = f"https://recruitingbypaycor.com/career/CareerAtomFeed.action?clientId={_CLIENT}"

_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:newton="http://www.newtonsoftware.com" version="1.0">
  <title>Paycor Recruiting Feed</title>
  <generator>Mobile Video Guard</generator>
  <entry>
    <title>Sales Engineer</title>
    <link rel="alternate" href="https://recruitingbypaycor.com/career/JobIntroduction.action?id=8a7883aca0abfd0401a0b0a039182a2f" />
    <category term="Sales" />
    <author><name>United States Bowie MD 20715</name></author>
    <id>8a7883aca0abfd0401a0b0a039182a2f</id>
    <updated>2026-09-17T18:29:35Z</updated>
    <published>2026-09-17T18:28:05Z</published>
    <summary type="html">&lt;p&gt;&lt;b&gt;SALES ENGINEER (SE)&lt;/b&gt;&lt;/p&gt;&lt;p&gt;Supervisor: VP of Sales&lt;/p&gt;</summary>
    <newton:jobId>195-191</newton:jobId>
    <newton:department>Sales</newton:department>
    <newton:location>Bowie</newton:location>
    <newton:remotetype>Hybrid</newton:remotetype>
    <newton:country>United States</newton:country>
    <newton:state>MD</newton:state>
    <newton:salary>$60,000 - $70,000 per year</newton:salary>
  </entry>
  <entry>
    <title>Video Systems Technician I</title>
    <link rel="alternate" href="https://recruitingbypaycor.com/career/JobIntroduction.action?id=8a7885ac9157fe3601915d00bd7c54a5" />
    <id>8a7885ac9157fe3601915d00bd7c54a5</id>
    <published>2024-08-16T21:03:35Z</published>
    <summary type="html">&lt;p&gt;Install and service video systems.&lt;/p&gt;</summary>
    <newton:location>Bowie</newton:location>
    <newton:remotetype>Remote</newton:remotetype>
    <newton:country>United States</newton:country>
    <newton:state>MD</newton:state>
  </entry>
</feed>
"""


class _Reply:
    status_code = 200

    def __init__(self, content: bytes):
        self.content = content

    def raise_for_status(self):
        pass


def _serve(monkeypatch, content: bytes):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return _Reply(content)

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_paycor_reads_every_entry_of_the_feed(monkeypatch):
    asked = _serve(monkeypatch, _FEED)
    engineer, technician = read_paycor(_URL, "Mobile Video Guard")
    assert asked == [_URL]
    assert engineer.title == "Sales Engineer"
    assert engineer.url == (
        "https://recruitingbypaycor.com/career/JobIntroduction.action?id=8a7883aca0abfd0401a0b0a039182a2f"
    )
    assert engineer.locations == ["Bowie, MD, United States"]
    assert engineer.date_posted == 1789669685
    assert "Supervisor: VP of Sales" in engineer.description
    assert engineer.raw is not None and engineer.raw["salary"] == "$60,000 - $70,000 per year"
    assert technician.locations == ["Bowie, MD, United States", "Remote"]


def test_paycor_empty_feed_is_an_empty_board(monkeypatch):
    _serve(
        monkeypatch,
        b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>x</title></feed>',
    )
    assert read_paycor(_URL, "Mobile Video Guard") == []


def test_paycor_page_that_is_no_feed_fails_the_pull(monkeypatch):
    _serve(monkeypatch, b"<html><body>Page not found</body></html>")
    with pytest.raises(ValueError):
        read_paycor(_URL, "Mobile Video Guard")


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources carried, 2026-11-28, and the
        # site's own posting and older-host links.
        f"https://recruitingbypaycor.com/career/CareerHome.action?clientId={_CLIENT}",
        f"https://recruitingbypaycor.com/career/JobIntroduction.action?clientId={_CLIENT}"
        "&id=8a7883aca0abfd0401a0b0a039182a2f&source=&lang=en",
        f"https://newton.newtonsoftware.com/career/CareerHome.action?clientId={_CLIENT}",
        _URL,
    ],
)
def test_every_paycor_page_reduces_to_its_feed(url):
    (board,) = paycor_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == _CLIENT


@pytest.mark.parametrize(
    "url",
    [
        "https://recruitingbypaycor.com/career/JobIntroduction.action?id=8a7883aca0abfd0401a0b0a039182a2f",
        "https://www.paycor.com/careers/?clientId=8a7883c68657c6df0186611b1578081b",
        "https://recruitingbypaycor.com/career/CareerHome.action?clientId=notanid",
    ],
)
def test_a_paycor_page_without_a_client_names_no_board(url):
    assert paycor_board_of(url) == ()
