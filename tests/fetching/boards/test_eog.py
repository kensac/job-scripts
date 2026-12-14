"""EOG Resources board behavior over its portal's search page, shaped like the
live page on 2026-12-13: the results section and two rows verbatim (but for
their indentation), and the section an empty search leaves."""

from __future__ import annotations

import datetime

import pytest

from core.fetching import client
from core.fetching.boards import formats
from tests.fetching.boards.responses import BoardResponse

URL = "https://careers.eogresources.com/process_jobsearch.asp"

ROW = """<div class="list-group-item" style="background-color:#F0F2F4">
    <a href="jobdetails.asp?jo_num={n}&apply=yes&" class="btn btn-default btn-jobdetails">Job Details</a>
    <div class="row" >
        <a class="coloredlink bold"  href="jobdetails.asp?jo_num={n}&apply=yes&">Accountant III</a>
            <div class="col-md-12 thinrow " >
                Houston, TX
            </div>
            <div class="col-md-12 thinrow">
                Posted&nbsp;{posted}
            </div>
    </div>
</div>"""

RESULTS = """<div class="featured-jobs row">
    <h2 class="smaller featuredjobs">Search Results</h2>
    <div class="col-xs-12" ><div class="col-xs-12 "><div class="list-group">{rows}</div></div></div>
</div>"""

# What the portal answers a search that finds nothing: the section, no rows.
EMPTY = """<div class="featured-jobs row">
    <div class="col-xs-12 "><div style="min-height:70%"><h2 class="smaller"></h2></div></div>
</div>"""


def _page(section: str) -> str:
    return f'<html><body><div class="container maincandidatebody">{section}</div></body></html>'


def _serve(monkeypatch, page: str):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(page)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_eog_reads_every_opening_from_its_one_page(monkeypatch):
    rows = ROW.format(n=11412, posted="9/23/2026") + ROW.format(n=11433, posted="10/1/2026")
    asked = _serve(monkeypatch, _page(RESULTS.format(rows=rows)))
    first, second = formats.fetch_listings(URL, "EOG Resources")
    assert asked == [URL]
    # The posting is the details page without the apply flag.
    assert first.url == "https://careers.eogresources.com/jobdetails.asp?jo_num=11412"
    assert (first.title, first.locations, first.company) == (
        "Accountant III",
        ["Houston, TX"],
        "EOG Resources",
    )
    # The posted date is month first, and is not a place.
    assert first.date_posted == int(datetime.datetime(2026, 9, 23, tzinfo=datetime.UTC).timestamp())
    assert second.date_posted == int(
        datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC).timestamp()
    )
    assert first.raw == {"jo_num": "11412", "posted": "9/23/2026"}
    assert first.description == ""


def test_an_empty_eog_search_is_an_empty_board(monkeypatch):
    _serve(monkeypatch, _page(EMPTY))
    assert formats.fetch_listings(URL, "EOG Resources") == []


def test_a_page_that_is_not_eogs_search_fails_the_pull(monkeypatch):
    """The page states no count, so only its results section tells the
    portal's answer from some other page; that is never read as no openings."""
    _serve(monkeypatch, _page("<h1>Service unavailable</h1>"))
    with pytest.raises(ValueError, match="no EOG search results"):
        formats.fetch_listings(URL, "EOG Resources")
