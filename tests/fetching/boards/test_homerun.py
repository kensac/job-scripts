"""Homerun board behavior over feeds served on 2026-12-14: one entry of
Gradium's (its description shortened), and Ghost's, which was empty."""

from __future__ import annotations

import datetime

import pytest
import requests

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound
from tests.fetching.boards.responses import BoardResponse

_URL = "https://feed.homerun.co/gradium"


def _feed(name: str, entries: bytes = b"") -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8" ?>\n\n'
        b'<feed xmlns="http://www.w3.org/2005/Atom">\n'
        b'  <title type="text">' + name.encode() + b"</title>\n"
        b'  <link href="https://feed.homerun.co/'
        + name.lower().encode()
        + b'_atom_1a7e.xml"></link>\n'
        b"  <id>https://" + name.lower().encode() + b".homerun.co/</id>\n"
        b"      <updated>2026-11-27T16:00:31+00:00</updated>\n" + entries + b"  </feed>\n"
    )


_ENTRY = b"""      <entry>
      <author>
        <name>Gradium</name>
      </author>
      <title type="text">Account Executive</title>
      <link rel="alternate" type="text/html" href="https://gradium.homerun.co/account-executive"></link>
      <id>job_QPvrPn9HwArSfV7MG0vK</id>
      <summary type="html"><![CDATA[We&#039;re looking for a Account Executive at Gradium. Hiring with Homerun.]]></summary>
      <content type="html"><![CDATA[We&#039;re looking for a Account Executive at Gradium. Hiring with Homerun.]]></content>
      <description type="html"><![CDATA[<br/><h2>About Gradium</h2><p>Gradium is a <strong>frontier voice AI company</strong>.</p>]]></description>
      <department>
        <name>Sales</name>
      </department>
      <location>
        <name>Paris</name>
      </location>
      <type>
        <name>Full-time</name>
      </type>
      <salary_indication>&#8364; per year</salary_indication>
      <updated>2026-07-16 12:37:26</updated>
    </entry>
"""


def _serve(monkeypatch, body: bytes):
    asked: list[str] = []
    monkeypatch.setattr(
        client.session, "get", lambda url, **kw: asked.append(url) or BoardResponse(body)
    )
    return asked


def test_homerun_reads_every_vacancy_with_its_own_text_in_one_call(monkeypatch):
    asked = _serve(monkeypatch, _feed("Gradium", _ENTRY))
    (p,) = formats.fetch_listings(_URL, "Gradium")
    assert asked == [_URL]
    assert formats.kind(_URL) == "homerun"
    assert p.title == "Account Executive"
    assert p.url == "https://gradium.homerun.co/account-executive"
    assert p.locations == ["Paris"]
    # The entry's time is UTC, and is the page's datePosted.
    assert p.date_posted == int(
        datetime.datetime(2026, 7, 16, 12, 37, 26, tzinfo=datetime.UTC).timestamp()
    )
    # The description, not the sentence Homerun writes into summary and content.
    assert p.description == (
        "Account Executive\n\nParis\n\nAbout Gradium\nGradium is a \nfrontier voice AI company\n."
    )
    assert "Hiring with Homerun" not in p.description
    assert p.raw == {
        "id": "job_QPvrPn9HwArSfV7MG0vK",
        "author": "Gradium",
        "department": "Sales",
        "type": "Full-time",
        "salary_indication": "€ per year",
        "updated": "2026-07-16 12:37:26",
        "locations": ["Paris"],
    }


def test_a_vacancy_without_a_description_carries_no_text(monkeypatch):
    entry = _ENTRY.replace(
        _ENTRY[_ENTRY.index(b"      <description") : _ENTRY.index(b"      <department>")], b""
    )
    assert b"<description" not in entry
    _serve(monkeypatch, _feed("Gradium", entry))
    (p,) = formats.fetch_listings(_URL, "Gradium")
    assert p.description == ""


def test_a_homerun_board_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, _feed("Ghost"))
    assert formats.fetch_listings("https://feed.homerun.co/ghost", "Ghost") == []


def test_a_slug_homerun_does_not_have_is_not_found(monkeypatch):
    # feed.homerun.co redirects it to 404.homerun.co/feeds/<slug>, a 404.
    def missing(url, **kw):
        resp = requests.Response()
        resp.status_code, resp.url = 404, "https://404.homerun.co/feeds/quaderno"
        resp._content = b"{}"
        return resp

    monkeypatch.setattr(client.session, "get", missing)
    with pytest.raises(BoardNotFound):
        formats.fetch_listings("https://feed.homerun.co/quaderno", "Quaderno")


def test_a_page_that_is_not_the_feed_fails_the_pull(monkeypatch):
    _serve(monkeypatch, b"<html><head><title>Gradium</title></head><body></body></html>")
    with pytest.raises(ValueError, match="not an Atom feed"):
        formats.fetch_listings(_URL, "Gradium")


@pytest.mark.parametrize(
    "url",
    [
        "https://gradium.homerun.co/",
        "https://gradium.homerun.co/account-executive",
        # The copy of the feed it links to itself is not the board's address.
        "https://feed.homerun.co/gradium_atom_1a7e.xml",
    ],
)
def test_a_homerun_page_is_not_the_feed(url):
    assert formats.kind(url) == "sheet_era"
