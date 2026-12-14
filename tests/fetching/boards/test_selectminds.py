"""SelectMinds board behavior over search pages shaped like Targa Resources'
on 2026-12-13: the results area, its count and page count, and rows copied
from the live page, trimmed to the parts the reader reads."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_HOST = "https://targaresources.referrals.selectminds.com"
_URL = f"{_HOST}/jobs/search"

# A row with one place.
ROW = (
    '<div id="job_list_{n}" class="job_list_row jlr_Odd "><div class="jlr_right_hldr ">'
    '<div class="jlr_title"><div class="flg_hldr"><span class="job_flg font_header_bold new_flg">'
    "New</span></div>"
    f'<p><a href="{_HOST}/jobs/general-maintenance-technician-{{n}}" class="job_link font_bold">'
    "Role {n}</a></p>"
    '<p class="jlr_cat_loc"><span class="font_bold">Location:</span><span class="location">'
    "\n\t\t\t\t\t\t\tMidkiff, Texas\n\t\t\t\t\t\t</span></p>"
    '<p class="jlr_cat_loc"><span class="font_bold">Category:</span>'
    '<span class="category">Field Operations</span></p></div>'
    '<div class="jlr_content"><div class="jlr_content_full"><p class="jlr_description">'
    "POSITION SUMMARY:The Maintenance Technician is responsible for operation...</p>"
    "</div></div></div></div>"
)
# A row with more places names the first and how many more.
MULTI_ROW = ROW.replace("Midkiff, Texas", "Jal, New Mexico and 5 additional locations").replace(
    "general-maintenance-technician", "construction-safety-specialist"
)


def _page(rows: str, *, total: int, pages: int, jsid: str = "1710986", current: int = 1) -> str:
    """A search page: the results area names its search, its count and its
    page count, which the page writes as a decimal."""
    return (
        '<html><body><div id="jResultsArea" aria-live="assertive" role="alert">'
        f'<div class="results_content jResultsContent" data-jsid="{jsid}" data-keywords=""'
        ' data-keyword-string="All jobs" data-location-string="All locations">'
        '<div id="job_results_list_hldr" class="info_listings jJobResultsListHldr">'
        '<div id="jobs_filters_title"><div class="number_of_results">'
        f'<span class="total_results">{total}</span> results</div></div>'
        f"{rows}"
        '<div id="jPaginationHldr" class="pagination_holder"><div class="pagination jPagination">'
        "</div></div>"
        f'<div id="jPaginateNumPages" class="ghost">{pages}.0</div>'
        f'<div id="jPaginateCurrPage" class="pagination_current_page_index ghost">{current}</div>'
        "</div></div></div></body></html>"
    )


def _rows(template: str, numbers) -> str:
    return "".join(template.format(n=n) for n in numbers)


def _serve(monkeypatch, pages: dict[str, str]):
    """GET answered from `pages` by URL, every URL asked recorded."""
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(pages[url])

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_selectminds_walks_its_own_search_to_the_stated_page_count(monkeypatch):
    asked = _serve(
        monkeypatch,
        {
            _URL: _page(_rows(ROW, (1, 2)), total=5, pages=3),
            f"{_URL}/1710986/page2": _page(_rows(ROW, (3, 4)), total=5, pages=3, current=2),
            f"{_URL}/1710986/page3": _page(_rows(MULTI_ROW, (5,)), total=5, pages=3, current=3),
        },
    )
    out = formats.fetch_listings(_URL, "Targa Resources")
    assert [p.title for p in out] == [f"Role {n}" for n in range(1, 6)]
    assert out[0].url == f"{_HOST}/jobs/general-maintenance-technician-1"
    assert out[0].locations == ["Midkiff, Texas"]
    # Only the posting page names the other places.
    assert out[4].locations == ["Jal, New Mexico"]
    assert {p.company for p in out} == {"Targa Resources"}
    # The row's summary is cut short and is not the posting's text.
    assert {p.description for p in out} == {""}
    assert asked == [_URL, f"{_URL}/1710986/page2", f"{_URL}/1710986/page3"]


def test_selectminds_short_of_its_count_is_partial(monkeypatch):
    """A posting closed mid-walk shifts the later pages by one row."""
    _serve(
        monkeypatch,
        {
            _URL: _page(_rows(ROW, (1, 2)), total=4, pages=2),
            f"{_URL}/1710986/page2": _page(_rows(ROW, (2,)), total=3, pages=2, current=2),
        },
    )
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(_URL, "Targa Resources")
    assert len(raised.value.postings) == 2


def test_an_empty_selectminds_board_is_an_empty_pull(monkeypatch):
    """A search with no rows states 0 results and "0.0" pages (Targa's search
    for a word no posting has, 2026-12-13)."""
    asked = _serve(monkeypatch, {_URL: _page("", total=0, pages=0)})
    assert formats.fetch_listings(_URL, "Targa Resources") == []
    assert asked == [_URL]


def test_a_page_that_is_not_a_selectminds_search_fails_the_pull(monkeypatch):
    _serve(monkeypatch, {_URL: "<html><body><h1>Site maintenance</h1></body></html>"})
    with pytest.raises(ValueError, match="no SelectMinds search results"):
        formats.fetch_listings(_URL, "Targa Resources")
    _serve(
        monkeypatch,
        {
            _URL: _page(_rows(ROW, (1, 2)), total=3, pages=2),
            f"{_URL}/1710986/page2": "<html><body>Session expired</body></html>",
        },
    )
    with pytest.raises(ValueError, match="no SelectMinds search results"):
        formats.fetch_listings(_URL, "Targa Resources")
