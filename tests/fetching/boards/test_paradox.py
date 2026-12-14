"""Paradox career site behavior over pages shaped like FedEx's and Darden's
on 2026-12-13: the server-rendered state, trimmed to the search's count,
the parameters the site applied and rows copied from FedEx's list."""

from __future__ import annotations

import json

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from core.fetching.boards.paradox import paradox_board_on_page
from tests.fetching.boards.responses import BoardResponse

_FEDEX = "https://careers.fedex.com/jobs/page/1"


def _row(n: int) -> dict:
    return {
        "uniqueID": f"PDX_FEC_{n}",
        "requisitionID": f"RC78856{n}",
        "title": f"Role {n}",
        "companyName": "Federal Express Corporation - PROD external",
        "locations": [
            {
                "city": "Alcaldía Gustavo A. Madero",
                "state": "Ciudad de Mexico",
                "stateAbbr": "CDMX",
                "country": "Mexico",
                "countryAbbr": "MX",
            }
        ],
        "isInternal": "false",
        "applyURL": "https://fedex.wd1.myworkdayjobs.com/FXE-LAC_External_Career_Site/job/x/apply",
        "originalURL": f"role-{n}/job/PDX_FEC_{n}",
    }


def _page(rows, *, total: int, size: int = 2) -> str:
    """A page as the site renders it: the state is a script's assignment."""
    state = {
        "jobSearch": {
            "params": {"page_size": size, "filter": {}, "sort_by": "title"},
            "totalJob": total,
            "jobs": [_row(n) for n in rows],
        },
        "company": {},
    }
    return (
        "<html><body><div id='root'></div><script>\n"
        f"        window.__PRELOAD_STATE__ = {json.dumps(state)};\n"
        "</script></body></html>"
    )


def _serve(monkeypatch, pages):
    """GET answered by `pages(url)`, every request recorded."""
    asked: list[dict] = []

    def get(url, params=None, **kw):
        asked.append({"url": url, **(params or {})})
        return BoardResponse(pages(url))

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_paradox_reads_every_page_the_count_and_the_sites_size_imply(monkeypatch):
    """The site caps the size asked for and echoes the one it used."""
    pages = {1: (1, 2), 2: (3, 4), 3: (5,)}
    asked = _serve(monkeypatch, lambda url: _page(pages[int(url.rsplit("/", 1)[1])], total=5))
    out = formats.fetch_listings(_FEDEX, "FedEx")
    assert [p.title for p in out] == ["Role 1", "Role 2", "Role 3", "Role 4", "Role 5"]
    assert out[0].url == "https://careers.fedex.com/role-1/job/PDX_FEC_1"
    assert out[0].locations == ["Alcaldía Gustavo A. Madero, CDMX, Mexico"]
    assert {p.company for p in out} == {"FedEx"}
    assert [a["url"] for a in asked] == [
        "https://careers.fedex.com/jobs/page/1",
        "https://careers.fedex.com/jobs/page/2",
        "https://careers.fedex.com/jobs/page/3",
    ]
    # Title order holds still while the walk reads it.
    assert {(a["sort_by"], a["sort_order"]) for a in asked} == {("title", "asc")}


def test_paradox_pages_short_of_the_count_are_the_sites_own(monkeypatch):
    """FedEx stated 3,015 and its pages served 2,985, each page a slice of
    the index less what the site does not show, and its sitemap agreed. A
    walk that read every page and found rows on each is complete."""
    pages = {1: (1,), 2: (3, 4), 3: (5,)}
    _serve(monkeypatch, lambda url: _page(pages[int(url.rsplit("/", 1)[1])], total=6))
    assert len(formats.fetch_listings(_FEDEX, "FedEx")) == 4


@pytest.mark.parametrize(
    "pages",
    [
        # A page inside the count answered no rows.
        {1: (1, 2), 2: (), 3: (5,)},
        # The list moved: a posting came back on a later page.
        {1: (1, 2), 2: (2, 3), 3: (5,)},
    ],
)
def test_a_paradox_walk_with_a_hole_or_a_repeat_is_partial(monkeypatch, pages):
    _serve(monkeypatch, lambda url: _page(pages[int(url.rsplit("/", 1)[1])], total=5))
    with pytest.raises(PartialPull):
        formats.fetch_listings(_FEDEX, "FedEx")


def test_an_empty_paradox_board_is_an_empty_pull(monkeypatch):
    asked = _serve(monkeypatch, lambda url: _page((), total=0))
    assert formats.fetch_listings(_FEDEX, "FedEx") == []
    assert len(asked) == 1


def test_a_page_that_renders_no_paradox_search_fails_the_pull(monkeypatch):
    """The path is the format's only mark, so another site's /jobs/page/1
    must not read as an empty board."""
    _serve(monkeypatch, lambda url: "<html><body>Jobs</body></html>")
    with pytest.raises(ValueError, match="renders no Paradox job search"):
        formats.fetch_listings("https://example.com/jobs/page/1", "Example")


# careers.fedex.com's head, 2026-12-14: the career site loads Paradox's
# bundle from the tenant's asset host.
_FEDEX_HEAD = (
    '<link rel="stylesheet" href="https://cdn.sites.fedex.paradox.ai/fedex-prod-careersites/'
    '63532af707/main.css">'
)


def test_a_page_that_loads_paradoxs_career_site_bundle_is_a_career_site():
    (board,) = paradox_board_on_page("https://careers.fedex.com/", _FEDEX_HEAD)
    assert (board.listings_url, board.slug) == (_FEDEX, "fedex")
    assert formats.kind(board.listings_url) == "paradox"


@pytest.mark.parametrize(
    "url, page",
    [
        # Darden's careers page links its recruiters' Paradox sign-in, and
        # a careers page can load Paradox's shared icons; neither is a list.
        ("https://www.darden.com/careers/", '<a href="https://darden.paradox.ai/">Apply</a>'),
        (
            "https://careers.acme.com/",
            '<link href="https://cdn.sites.paradox.ai/common-libraries/font-awesome/all.css">',
        ),
        # The asset host itself is not the career site.
        ("https://cdn.sites.fedex.paradox.ai/x.css", _FEDEX_HEAD),
    ],
)
def test_a_page_that_does_not_load_the_bundle_names_no_career_site(url, page):
    assert paradox_board_on_page(url, page) == ()
