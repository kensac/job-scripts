"""Radancy board behavior over search replies shaped like the live ones on
2026-12-13: the JSON envelope the results module calls, its `results` HTML
trimmed to the section and rows, each row template copied from its site."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import formats, radancy
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_URL = "https://jobs.intuit.com/search-jobs/results"

# Intuit: the title is a heading inside the row's link.
INTUIT_ROW = (
    '<li data-remote="2496{n}" data-count="0" data-intuit-jobid="2496{n}" data-category-id="68338"'
    ' data-category=\'Data\' data-orig-location=""><a href="/job/petah-tikva/staff-ai-scientist'
    '/27595/10351710116{n}" data-job-id="2496{n}" class="sr-item" data-title="Role {n}">'
    '<h2>Role {n}</h2> <span class="job-location">Petach Tikva, Israel</span></a>'
    ' <button type="button" class="js-save-job-btn" data-job-id="10351710116{n}"'
    ' data-org-id="27595"><span class="wai">Save </span></button></li>'
)
# Arm: the link's own text is the title, and the place is `location`.
ARM_ROW = (
    '<li class="job-card fs-start fs-middle fs-container custom-row-gap-1">'
    '<a class="job-card__title fs-11 fs-m-11" href="/job/lund/compiler-engineer/33099/9484732201{n}"'
    ' data-job-id="9484732201{n}">Role {n}</a><span class="job-card__intro">Develop the latest'
    ' embedded software.</span><span class="location">Multiple locations</span>'
    '<span class="category">Software Engineering</span><button type="button"'
    ' class="js-save-job-btn button" data-job-id="9484732201{n}" data-org-id="33099">'
    '<span class="sr-only">Save job</span></button></li>'
)
# Jack Henry: the link sits inside the heading, and the places are labelled,
# the additional ones joined by semicolons.
JACK_HENRY_ROW = (
    '<li><div class="search-results-list__content"><h2 class="headline__extra-small">'
    '<a href="/job/monett/it-risk-analyst/42859/10449351024{n}" data-job-id="10449351024{n}">'
    'Role {n}</a></h2> <span class="job-location"><b>Location:</b> Monett, MO</span>'
    ' <span class="job-location"><b>Additional Locations:</b> Allen, Texas; Monett, MO</span>'
    ' <span class="job-remote"><b>Workplace Type:</b> Hybrid</span> <span class="job-date-posted">'
    "<b>Date Posted:</b> 11/23/2026</span></div></li>"
)
# Coca-Cola Europacific Partners, under /en: the title is a `jobtitle` span.
CCEP_ROW = (
    '<li class="list__item"><div class="list__item--leftbar"><button type="button"'
    ' class="js-save-job-btn job-list--save-button" data-job-id="4769827321{n}" data-org-id="1299">'
    '<span class="vertical-text unsave-text">Save job </span></button></div>'
    '<a class="list__item--content" href="/en/job/halle/produktionsmitarbeiter/1299/4769827321{n}"'
    ' data-job-id="4769827321{n}"><span class="jobtitle">Role {n}</span> <br/><br/>'
    '<span class="job-location"> Halle, Germany </span>'
    '<span class="button-circle arrow--right"></span></a></li>'
)


def _results(rows: str, *, jobs: int, total: int | None = None, pages: int = 1) -> dict:
    """The reply: `data-total-results` counts the site's content pages too."""
    total = jobs if total is None else total
    return {
        "filters": "<section id='search-filters'></section>",
        "results": (
            f'<section id="search-results" data-total-results="{total}"'
            f' data-total-job-results="{jobs}" data-total-pages="{pages}" data-current-page="1"'
            f' data-records-per-page="1000" data-ajax-url="/search-jobs/results">'
            f'<h1>{jobs} jobs found</h1><section id="search-results-list">'
            f'<ul class="search-list">{rows}</ul></section>'
            '<nav class="pagination"><a class="next" href="/search-jobs?p=2">Next</a></nav>'
            "</section>"
        ),
        "hasJobs": bool(rows),
        "hasContent": total > jobs,
    }


def _rows(template: str, numbers) -> str:
    return "".join(template.format(n=n) for n in numbers)


def _serve(monkeypatch, pages):
    """GET answered by `pages(params)`, every request's parameters recorded."""
    asked: list[dict] = []

    def get(url, params=None, **kw):
        asked.append({"url": url, **(params or {})})
        return BoardResponse(pages(params or {}))

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_radancy_reads_every_page_the_first_one_states(monkeypatch):
    monkeypatch.setattr(radancy, "_RADANCY_PAGE", 2)

    def pages(params):
        rows = {1: (1, 2), 2: (3,)}[params["CurrentPage"]]
        return _results(_rows(INTUIT_ROW, rows), jobs=3, pages=2)

    asked = _serve(monkeypatch, pages)
    out = formats.fetch_listings(_URL, "Intuit")
    assert [p.title for p in out] == ["Role 1", "Role 2", "Role 3"]
    assert out[0].url == (
        "https://jobs.intuit.com/job/petah-tikva/staff-ai-scientist/27595/103517101161"
    )
    assert out[0].locations == ["Petach Tikva, Israel"]
    assert {p.company for p in out} == {"Intuit"}
    assert [(a["url"], a["CurrentPage"], a["RecordsPerPage"]) for a in asked] == [
        (_URL, 1, 2),
        (_URL, 2, 2),
    ]
    # Without the module's name the search answers no section.
    assert {a["SearchResultsModuleName"] for a in asked} == {"Search Results"}


def test_radancy_counts_postings_not_the_sites_content_pages(monkeypatch):
    """Arm stated 513 results and 393 postings (2026-12-13): the other 120
    are the site's articles. Held to 513, every pull would be partial."""
    body = _results(_rows(ARM_ROW, (1, 2)), jobs=2, total=5)
    _serve(monkeypatch, lambda params: body)
    out = formats.fetch_listings("https://careers.arm.com/search-jobs/results", "Arm")
    assert [p.title for p in out] == ["Role 1", "Role 2"]
    assert out[0].locations == ["Multiple locations"]


def test_radancy_short_of_its_count_is_partial(monkeypatch):
    body = _results(_rows(INTUIT_ROW, (1, 2)), jobs=3)
    _serve(monkeypatch, lambda params: body)
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(_URL, "Intuit")
    assert len(raised.value.postings) == 2


@pytest.mark.parametrize(
    "template, url, title, places, link",
    [
        (
            JACK_HENRY_ROW,
            "https://careers.jackhenry.com/search-jobs/results",
            "Role 1",
            # The labels are not places, and a place named twice is one.
            ["Monett, MO", "Allen, Texas"],
            "https://careers.jackhenry.com/job/monett/it-risk-analyst/42859/104493510241",
        ),
        (
            CCEP_ROW,
            "https://www.ccep.jobs/en/search-jobs/results",
            "Role 1",
            ["Halle, Germany"],
            "https://www.ccep.jobs/en/job/halle/produktionsmitarbeiter/1299/47698273211",
        ),
    ],
)
def test_radancy_reads_each_template(monkeypatch, template, url, title, places, link):
    body = _results(_rows(template, (1,)), jobs=1)
    _serve(monkeypatch, lambda params: body)
    [posting] = formats.fetch_listings(url, "X")
    assert (posting.title, posting.locations, posting.url) == (title, places, link)
    # A row's date is in the site's locale and is not read.
    assert posting.date_posted == 0


def test_an_empty_radancy_board_is_an_empty_pull(monkeypatch):
    asked = _serve(monkeypatch, lambda params: _results("", jobs=0, pages=0))
    assert formats.fetch_listings(_URL, "Intuit") == []
    assert len(asked) == 1


def test_a_reply_that_is_not_a_radancy_search_fails_the_pull(monkeypatch):
    """The path is the format's only mark, so a site whose call answers
    something else is not read as an empty board."""
    _serve(monkeypatch, lambda params: {"results": "<p>Not found</p>", "hasJobs": False})
    with pytest.raises(ValueError, match="no Radancy search results"):
        formats.fetch_listings(_URL, "Intuit")
    _serve(monkeypatch, lambda params: {"error": "bad request"})
    with pytest.raises(KeyError):
        formats.fetch_listings(_URL, "Intuit")
