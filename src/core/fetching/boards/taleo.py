"""Fetch listings from the Taleo board format."""

from __future__ import annotations

import datetime
import html
import json
import re
from urllib.parse import parse_qs, unquote, urlencode, urlparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    paced_post,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

TALEO_SECTION = re.compile(r"^/careersection/([^/]+)/jobsearch\.ftl$")
TALEO_DOMAIN = ".taleo.net"
# Any page of a careersection: its search, its job list, a posting, the
# candidate's own pages (mysubmissions.ftl at UnitedHealth Group, joblist.ftl
# at Weyerhaeuser, 2026-12-14). The REST and sitemap paths are no section's.
_TALEO_SECTION_PAGE = re.compile(r"/careersection/([^/]+)/[A-Za-z]+\.ftl")


def taleo_board_of(url: str) -> tuple[Board, ...]:
    """The search page of the careersection a page is in. A tenant runs
    several sections (UnitedHealth Group's sitemap names eight), and the one
    a URL names is the board it was given for: Weyerhaeuser's site links
    section 10000, whose list is the public one, while its section 100002
    counts 23 requisitions and renders none (2026-12-14). The language is
    kept, and the portal where the URL carries it, which saves the reader
    reading it off the page."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    section = _TALEO_SECTION_PAGE.fullmatch(parsed.path)
    if not host.endswith(TALEO_DOMAIN) or section is None:
        return ()
    query = parse_qs(parsed.query)
    params = {"lang": (query.get("lang") or ["en"])[0]}
    if portal := (query.get("portal") or [""])[0]:
        params["portal"] = portal
    search = f"https://{host}/careersection/{section.group(1)}/jobsearch.ftl?{urlencode(params)}"
    return (Board(search, f"{host.removesuffix(TALEO_DOMAIN)}/{section.group(1)}"),)


def _taleo_search_page(endpoint: str, lang: str, portal: str, page_no: int) -> dict:
    # No pageSize, and a `tz` header: `read_taleo`'s docstring has the measurements.
    resp = paced_post(
        f"{endpoint}?lang={lang}&portal={portal}",
        json={
            "multilineEnabled": False,
            "sortingSelection": {"sortBySelectionParam": "3", "ascendingSortingOrder": "false"},
            "fieldData": {
                "fields": {"KEYWORD": "", "LOCATION": "", "ORGANIZATION": ""},
                "valid": True,
            },
            "filterSelectionParam": {"searchFilterSelections": []},
            "advancedSearchFiltersSelectionParam": {"searchFilterSelections": []},
            "pageNo": page_no,
        },
        headers={"tz": "GMT+00:00"},
    )
    resp.raise_for_status()
    return resp.json()


def _taleo_requisition_posting(
    item: dict, company: str, detail: str, lang: str
) -> JobPosting | None:
    columns = item.get("column") or []
    linked = item.get("linkedColumn", 0)
    located = item.get("locationsColumns") or []
    places = [p for i in located if i < len(columns) for p in _taleo_places(columns[i])]
    dates = [
        _taleo_date(c, lang) for i, c in enumerate(columns) if i != linked and i not in located
    ]
    return posting_from_listing(
        company,
        columns[linked] if linked < len(columns) else None,
        places,
        detail + item["contestNo"] if item.get("contestNo") else None,
        next((d for d in dates if d), 0),
        raw=item,
    )


def read_taleo(url: str, company: str) -> list[JobPosting]:
    """POST https://{tenant}.taleo.net/careersection/rest/jobboard/searchjobs?lang=en&portal={portal}

    The listings URL is the careersection's own search page,
    /careersection/{section}/jobsearch.ftl?lang=en&portal={portal}: the
    section names the public posting URL and the portal is what the search
    endpoint takes. A URL without the portal costs one GET of that page to
    read it (`portalNo`); a page without one is a server-rendered list, read
    by `_taleo_list`. No cookie, session or CSRF token is needed; the
    endpoint answers 500 unless a `tz` or `tzname` header is present, and its
    value changed nothing on Bell's board (2026-10-05).

    Pages are 25 rows. The body takes a pageSize and echoes it back, but the
    server caches a page by its query and number and not by its size, for
    some minutes and across requests that share no cookie: Textron listed
    691 postings at 25, 477 at 50, 496 at 100 and 250 at 200, and a pull at
    25 straight after saw 100-row pages and 616 postings (2026-10-05). So
    no size is sent, the page count comes from the reply, and postings are
    keyed by url so a repeated row counts once. Every page repeats the same
    totalCount, and a page past the last returns the last page again
    (Kautex, 2026-10-05: pages 5, 10, 50 and 500 all held one posting), so
    the loop is bounded by the count and never by an empty page.

    Pages come back short: the count includes requisitions the list never
    renders. On Bell they were the same 22 under twelve sort orders and every
    job-type slice. Measured on 2026-10-05: Textron 691 of 751, Bell 111 of
    133, Kautex 96 of 104, Textron Aviation 97 of 106, AAR 187 of 193. A
    public posting can also be missing from the search altogether (Bell
    338801 had a live detail page and no keyword search found it). So a pull
    short of its count raises PartialPull and retires nothing.

    Rows carry no text and no company; which column is the title, the
    locations and the date is set per careersection (BAE's carries the title
    alone).
    """
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    lang = (query.get("lang") or ["en"])[0]
    section = TALEO_SECTION.match(parsed.path)
    if not section:
        raise ValueError(f"{url} is not a careersection search page")
    detail = f"https://{parsed.netloc}/careersection/{section.group(1)}/jobdetail.ftl?job="
    portal = (query.get("portal") or [""])[0]
    if not portal:
        page = paced_get(url)
        page.raise_for_status()
        match = re.search(r"portalNo: '(\d+)'", page.text)
        if not match:
            return _taleo_list(page, detail, lang, company)
        portal = match.group(1)
    endpoint = f"https://{parsed.netloc}/careersection/rest/jobboard/searchjobs"
    seen: dict[str, JobPosting] = {}
    page_no = total = last = 1
    while True:
        data = _taleo_search_page(endpoint, lang, portal, page_no)
        if page_no == 1:
            paging = data["pagingData"]
            total = int(paging["totalCount"])
            last = -(-total // int(paging["pageSize"]))
        for item in data.get("requisitionList") or []:
            posting = _taleo_requisition_posting(item, company, detail, lang)
            if posting:
                seen[posting.url] = posting
        if page_no >= last:
            break
        page_no += 1
    postings = list(seen.values())
    if len(postings) < total:
        raise PartialPull(postings)
    return postings


# The size and length of a server-rendered list, in its page's state.
_TALEO_LIST_SIZE = re.compile(
    r"listRequisition\.size!\|!(\d+)!\|!listRequisition\.nbElements!\|!(\d+)"
)
# The cell "Submission for the position: <title> - (Job Number: <code>)", its
# separators written "%5C:", ends on the code the posting URL takes.
_TALEO_CODE = re.compile(r"%5C: ([^()]+)\)$")


def _taleo_list_page(ajax: str, page_id: str, page_no: int, lang: str) -> list[list[str]]:
    resp = paced_post(
        ajax,
        data={
            "ftlpageid": page_id,
            "ftlinterfaceid": "requisitionListInterface",
            "ftlcompid": "rlPager",
            "jsfCmdId": "rlPager",
            "ftlcompclass": "PagerComponent",
            "ftlcallback": "ftlPager_processResponse",
            "ftlajaxid": "ftlx1",
            "rlPager.currentPage": str(page_no),
            "lang": lang,
        },
    )
    resp.raise_for_status()
    return _taleo_rows(html.unescape(resp.text).split("!|!"))


def _taleo_list(page, detail: str, lang: str, company: str) -> list[JobPosting]:
    """A careersection with no faceted search: its page is a server-rendered
    list, and the search endpoint answers careerSectionUnAvailable for it.

    Kearney's jobsearch.ftl redirects to joblist.ftl (all jobs) and the Port
    of Seattle's is a basic search. The page states the list's page size and
    length ("listRequisition.size!|!10!|!listRequisition.nbElements!|!48"),
    and the list's pager, a POST to the same page as .ajax with no session
    or token, answers each page as one "!|!"-separated string of cells. Every
    page is read from the pager, the first too: the page's own first page is
    sorted by date and the pager's by something else, so mixing the two read
    40 of Kearney's 48 postings, and the pager alone read 48 of 48 in two
    pulls (2026-11-01). The length covers the whole list: Kearney's 48 and
    the Port of Seattle's 10 equalled the postings in each section's
    /careersection/sitemap.jss.

    Cells are positional and the columns are per careersection, so a row is
    found by its shape: the requisition number, the title, then both again
    (Kearney and the Port of Seattle alike). The posting's code is the one
    its "Job Number" cell names; the date is the cell that reads as one. The
    location column cannot be told from the job type's, so rows carry no
    place, as BAE's faceted rows do not.
    """
    pager = _TALEO_LIST_SIZE.search(page.text)
    page_id = re.search(r'name="ftlpageid"[^>]*value="([^"]*)"', page.text)
    if not pager or not page_id:
        raise ValueError(f"{page.url} is neither a faceted search nor a job list")
    size, total = int(pager.group(1)), int(pager.group(2))
    ajax = page.url.split("?", 1)[0].rsplit(".ftl", 1)[0] + ".ajax"
    seen: dict[str, JobPosting] = {}
    for page_no in range(1, -(-total // size) + 1):
        for row in _taleo_list_page(ajax, page_id.group(1), page_no, lang):
            code = next((m.group(1) for c in row if (m := _TALEO_CODE.search(c))), None)
            posting = posting_from_listing(
                company,
                unquote(row[1]),
                [],
                detail + code if code else None,
                next((d for c in row if (d := _taleo_date(c, lang))), 0),
                raw={"requisitionNo": row[0], "cells": row},
            )
            if posting:
                seen[posting.url] = posting
    postings = list(seen.values())
    if len(postings) < total:
        raise PartialPull(postings)
    return postings


def _taleo_rows(cells: list[str]) -> list[list[str]]:
    """The list's rows, each from its leading number, title, number, title.
    The number repeats five times more after them, hence a title that is not
    the number."""
    starts = [
        i
        for i in range(len(cells) - 3)
        if cells[i].isdigit() and cells[i] == cells[i + 2] != cells[i + 1] == cells[i + 3]
    ]
    return [cells[a:b] for a, b in zip(starts, [*starts[1:], len(cells)], strict=True)]


def _taleo_places(cell: str) -> list[str]:
    """A locations cell is a JSON list in a string: '["US-Kansas-Wichita"]'."""
    try:
        places = json.loads(cell)
    except ValueError:
        return [cell]
    return [str(p) for p in places] if isinstance(places, list) else [str(places)]


def _taleo_date(cell: str, lang: str) -> int:
    """The posting date as the careersection's locale writes it: 10/02/2026
    on Textron and Oct 5, 2026 on AAR, both lang=en. Slashes are read
    month first only for en, the one locale measured."""
    text = cell.strip()
    if lang == "en" and re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", text):
        form = "%m/%d/%Y"
    elif re.fullmatch(r"[A-Za-z]{3} \d{1,2}, \d{4}", text):
        form = "%b %d, %Y"
    else:
        return 0
    try:
        return int(datetime.datetime.strptime(f"{text} +0000", f"{form} %z").timestamp())
    except ValueError:
        return 0
