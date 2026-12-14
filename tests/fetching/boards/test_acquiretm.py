"""AcquireTM board behavior over home pages shaped like Amphenol Aerospace's
and Amphenol ICC's on 2026-12-13: the ASP.NET form, its positions grid, the
grid's status message and pager, trimmed to the parts the reader reads. The
`locationQuery` field is copied as the page wrote it."""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.acquiretm import _acquiretm_form, _form_fields, _next_page
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_HOST = "https://amphenol-aerospace.acquiretm.com"
_URL = f"{_HOST}/home.aspx"
_GRID = "ctl00$ContentPlaceHolder1$ctl00$GridView1"
_QUERY_FIELD = "ctl00$ContentPlaceHolder1$ctl00$locationQuery"
_FILTER_FIELD = "ctl00$ContentPlaceHolder1$ctl00$filter1Mobile"
# The query the page writes into a hidden field, as written (2026-12-13).
LOCATION_QUERY = (
    "SELECT title AS col1, loc_state + &#39;, &#39; + loc_city AS col2, CONVERT(varchar(10),"
    " post_date, 101) AS col3, job_id, title  FROM tbl_job with(nolock)  WHERE"
    " (isAnonymous = &#39;False&#39;) AND (post_date &lt;= GETDATE())  AND"
    " primary_company_name like &#39;%&#39; Order by post_date desc"
)

ROW = (
    '<tr><td><span class="glyphicon glyphicon-lock" style="display: none"></span>'
    f'<a target="_self" href="{_HOST}/job_details_clean.aspx?ID={{n}}">'
    '<span id="ctl00_ContentPlaceHolder1_ctl00_GridView1_ctl{n:02d}_lCol1">Role {n}</span></a>'
    '<input name="ctl00$ContentPlaceHolder1$ctl00$GridView1$ctl{n:02d}$hdnSelectedjobid"'
    ' type="hidden" value="{n}" /></td>'
    '<td><span id="ctl00_ContentPlaceHolder1_ctl00_GridView1_ctl{n:02d}_lCol2"'
    ' style="cursor: default">AZ, Mesa</span></td>'
    '<td><span id="ctl00_ContentPlaceHolder1_ctl00_GridView1_ctl{n:02d}_lCol3"'
    ' style="cursor: default">12/08/2026</span></td></tr>'
)


def _pager(current: int, links: dict[int, str]) -> str:
    """The grid's pager row: the current page as text, every other page a
    postback link; past ten pages the next ten are one "..." link."""
    cells = "".join(
        f"<td><span>{n}</span></td>"
        if n == current
        else (
            f'<td><a aria-label="Go to page {label} of job results"'
            f' href="javascript:__doPostBack(&#39;{_GRID}&#39;,&#39;Page${n}&#39;)">{label}</a></td>'
        )
        for n, label in sorted({current: str(current), **links}.items())
    )
    return (
        '<tr role="navigation" aria-label="Job results pages"><td colspan="3">'
        f'<table role="presentation" border="0"><tr>{cells}</tr></table></td></tr>'
    )


def _page(rows: str, *, total: int, pager: str = "", state: str = "page1") -> str:
    """A home page: the form, its grid and its status message."""
    return (
        '<html><body><form name="aspnetForm" method="post" action="./home.aspx" id="aspnetForm">'
        '<input type="hidden" name="__EVENTTARGET" id="__EVENTTARGET" value="" />'
        '<input type="hidden" name="__EVENTARGUMENT" id="__EVENTARGUMENT" value="" />'
        '<input type="hidden" name="__LASTFOCUS" id="__LASTFOCUS" value="" />'
        f'<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="{state}" />'
        '<input type="hidden" name="__EVENTVALIDATION" id="__EVENTVALIDATION" value="v" />'
        '<input type="hidden" name="ctl00$ScriptManager2" id="ctl00_ScriptManager2" />'
        f'<select name="{_FILTER_FIELD}" class="form-control">'
        '<option selected="selected" value="">All</option><option value="AZ">AZ</option>'
        "</select>"
        '<span id="ctl00_ContentPlaceHolder1_ctl00_lblProgressMsg" class="sr-only"'
        f' role="status">{total} positions found.</span>'
        '<table class="table table-hover" id="ctl00_ContentPlaceHolder1_ctl00_GridView1">'
        "<tr><th>Job Title</th><th>Location</th><th>Date Posted</th></tr>"
        f"{rows}{pager}</table>"
        f'<input name="{_QUERY_FIELD}" type="hidden"'
        f' id="ctl00_ContentPlaceHolder1_ctl00_locationQuery" value="{LOCATION_QUERY}" />'
        '<input name="ctl00$ContentPlaceHolder1$ctl00$sortOrder" type="hidden" />'
        "</form></body></html>"
    )


def _rows(numbers) -> str:
    return "".join(ROW.format(n=n) for n in numbers)


def _serve(monkeypatch, first: str, postbacks: dict[str, str]):
    """GET answers `first`; a POST answers the page its `__EVENTARGUMENT`
    names. Every request is recorded with its form fields in order."""
    asked: list[tuple[str, str, list[tuple[str, str]]]] = []

    def get(url, **kw):
        asked.append(("GET", url, []))
        return BoardResponse(first)

    def post(url, data=None, **kw):
        fields = list(data or [])
        asked.append(("POST", url, fields))
        return BoardResponse(postbacks[dict(fields)["__EVENTARGUMENT"]])

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(client.session, "post", post)
    return asked


def test_acquiretm_pages_by_posting_its_own_form_back_unchanged(monkeypatch):
    first = _page(_rows((2, 3)), total=4, pager=_pager(1, {2: "2", 3: "3"}))
    second = _page(_rows((4,)), total=4, pager=_pager(2, {1: "1", 3: "3"}), state="page2")
    third = _page(_rows((5,)), total=4, pager=_pager(3, {1: "1", 2: "2"}), state="page3")
    asked = _serve(monkeypatch, first, {"Page$2": second, "Page$3": third})
    out = formats.fetch_listings(_URL, "Amphenol")
    assert [p.title for p in out] == ["Role 2", "Role 3", "Role 4", "Role 5"]
    assert [(method, url) for method, url, _ in asked] == [
        ("GET", _URL),
        ("POST", _URL),
        ("POST", _URL),
    ]
    # Each postback is the page it came from, field for field and in order,
    # with only the two fields __doPostBack fills set: the SQL the page wrote
    # goes back untouched, and the list's chosen option is sent.
    for (_, _, sent), state, rows, argument in (
        (asked[1], "page1", (2, 3), "Page$2"),
        (asked[2], "page2", (4,), "Page$3"),
    ):
        expected = [
            (name, {"__EVENTTARGET": _GRID, "__EVENTARGUMENT": argument}.get(name, value))
            for name, value in _browser_fields(state, rows)
        ]
        assert sent == expected
    assert dict(asked[2][2])["__VIEWSTATE"] == "page2"
    assert dict(asked[1][2])[_QUERY_FIELD] == (
        LOCATION_QUERY.replace("&#39;", "'").replace("&lt;", "<")
    )


def _browser_fields(state: str, rows) -> list[tuple[str, str]]:
    """The form data set a browser builds for a page with view state `state`
    and grid `rows`, written out by hand."""
    query = LOCATION_QUERY.replace("&#39;", "'").replace("&lt;", "<")
    return [
        ("__EVENTTARGET", ""),
        ("__EVENTARGUMENT", ""),
        ("__LASTFOCUS", ""),
        ("__VIEWSTATE", state),
        ("__EVENTVALIDATION", "v"),
        ("ctl00$ScriptManager2", ""),
        (_FILTER_FIELD, ""),
        *((f"{_GRID}$ctl{n:02d}$hdnSelectedjobid", str(n)) for n in rows),
        (_QUERY_FIELD, query),
        ("ctl00$ContentPlaceHolder1$ctl00$sortOrder", ""),
    ]


def test_acquiretm_rows_name_the_place_city_first_and_their_date(monkeypatch):
    _serve(monkeypatch, _page(_rows((2,)), total=1), {})
    [posting] = formats.fetch_listings(_URL, "Amphenol")
    assert posting.url == f"{_HOST}/job_details_clean.aspx?ID=2"
    assert posting.locations == ["Mesa, AZ"]
    assert posting.date_posted == 1796688000  # 2026-12-08
    assert posting.company == "Amphenol"


def test_acquiretm_follows_the_pager_past_ten_pages():
    """Amphenol ICC's 488 positions were 49 pages (2026-12-13); page 10's
    pager links page 11 as "...", and the walk follows the page number, not
    the label."""
    tenth = _page(_rows((9,)), total=2, pager=_pager(10, {1: "...", 9: "9", 11: "..."}))
    form, _ = _acquiretm_form(_URL, tenth)
    assert _next_page(form, 11) == _GRID
    assert _next_page(form, 12) is None


def test_acquiretm_short_of_its_count_is_partial(monkeypatch):
    _serve(monkeypatch, _page(_rows((2, 3)), total=3), {})
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(_URL, "Amphenol")
    assert len(raised.value.postings) == 2


def test_a_page_without_the_positions_grid_fails_the_pull(monkeypatch):
    """Amphenol's own tenant lists nothing in another template ("No Available
    Positions", a ListView and a DataPager, 2026-12-13); a pull of it is not
    an empty board."""
    other = (
        '<html><body><form id="aspnetForm" action="./home.aspx">'
        '<table id="ctl00_ContentPlaceHolder1_ctl00_ListView1_ctrl0_Table1"><tr><td>'
        "No Available Positions</td></tr></table>"
        '<input type="submit" name="ctl00$ContentPlaceHolder1$ctl00$DataPager1$ctl00$ctl00"'
        ' value="First" disabled="disabled" /></form></body></html>'
    )
    _serve(monkeypatch, other, {})
    with pytest.raises(ValueError, match="no AcquireTM positions grid"):
        formats.fetch_listings(_URL, "Amphenol")


def test_the_form_is_read_as_a_browser_submits_it():
    form = BeautifulSoup(
        "<form>"
        '<input type="hidden" name="a" value="1" />'
        '<input type="text" name="b" />'
        '<input type="checkbox" name="c" value="x" />'
        '<input type="checkbox" name="d" checked="checked" />'
        '<input type="radio" name="e" value="p" /><input type="radio" name="e" value="q" checked />'
        '<input type="submit" name="f" value="Search" />'
        '<input type="image" name="g" src="x.png" />'
        '<input type="hidden" name="h" value="2" disabled="disabled" />'
        '<select name="i"><option value="one">One</option><option value="two">Two</option></select>'
        '<select name="j"><option>Plain</option><option selected="selected">Chosen</option></select>'
        '<select name="k" multiple><option value="m">M</option></select>'
        '<textarea name="l">note</textarea>'
        "<input value='no name' />"
        "</form>",
        "html.parser",
    ).form
    assert form is not None
    assert _form_fields(form) == [
        ("a", "1"),
        ("b", ""),
        ("d", "on"),
        ("e", "q"),
        ("i", "one"),
        ("j", "Chosen"),
        ("l", "note"),
    ]
