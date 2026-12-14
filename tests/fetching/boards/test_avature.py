"""Avature board behavior over producer-shaped feed excerpts."""

from __future__ import annotations

import pytest
import requests

from core.fetching import client
from core.fetching.boards import avature as board_avature
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull

# Search-result markup copied from each tenant's live page on 2026-10-05, the
# share popups trimmed and the job's slug, id and title made parameters. Each
# tenant designs its own template, so the fetcher is tested against every one
# it was measured on.

AV_BLOOMBERG = (
    '<article class="article article--result" id="article--1"><div class="article__header">'
    '<div class="article__header__text"><h3 class="article__header__text__title title title--04">'
    '<a class="link" href="https://bloomberg.avature.net/careers/JobDetail/{slug}/{id}"> {title} </a>'
    '</h3><div class="article__header__text__subtitle"><span class="list-item-location">'
    'Hong Kong, Hong Kong</span></div></div></div><div class="article__footer">'
    '<a class="button button--primary" href="https://bloomberg.avature.net/careers/JobDetail/'
    '{slug}/{id}" tabindex="0"> Apply </a><a class="button button--secondary" '
    'href="https://bloomberg.avature.net/careers/SaveJob?jobId={id}" tabindex="0"> Save </a>'
    "</div></article>"
)
AV_TWO_SIGMA = (
    '<article class="article article--result" id="article--1"><div class="article__header">'
    '<div class="article__header__text"><h3 class="article__header__text__title title title--065">'
    '<a class="link" href="https://careers.twosigma.com/careers/JobDetail/{slug}/{id}"> {title} </a>'
    '</h3><div class="article__header__content"><div class="article__header__content__text">'
    '<span class="paragraph_inner-span">United States - NY New York</span>'
    '<div class="article__header__content__sub-text"><span class="paragraph_inner-span">'
    'Engineering</span><span class="paragraph_inner-span">Experienced</span></div></div>'
    '<div class="article__footer"><a class="button button--primary button--list-results--mobile" '
    'href="https://careers.twosigma.com/careers/JobDetail/{slug}/{id}" tabindex="0"> View role </a>'
    "</div></div></div></div></article>"
)
AV_SIEMENS = (
    '<article class="article article--result 1" id="article--1"><div class="article__header">'
    '<div class="article__header__text"><h3 class="article__header__text__title title title--h3 '
    'title--white" data-au="ag-h3-6"><a class="link" data-au="ag-a-10" '
    'href="https://jobs.siemens.com/en_US/externaljobs/JobDetail/{id}"> {title} </a></h3>'
    '<div class="article__header__text__subtitle"><span class="list-item-location">'
    '<span class="list-item-jobCity">Bangalore</span><span aria-hidden="true" class="separator">'
    ', </span><span class="list-item-jobState">Karnataka</span><span aria-hidden="true" '
    'class="separator">, </span><span class="list-item-jobCountry">India</span></span>'
    '<span aria-hidden="true" class="separator"> • </span><span class="list-item-jobId">'
    'Job ID: {id}</span></div></div></div><div class="article__footer">'
    '<a aria-label="Learn more" class="button button--primary" data-au="ag-a-12" '
    'href="https://jobs.siemens.com/en_US/externaljobs/JobDetail/{id}" tabindex="0"> Learn more </a>'
    "</div></article>"
)
AV_KOCH = (
    '<article class="article article--result"><div class="article__header">'
    '<div class="article__header__text"><h5 class="article__header__text__subtitle"> Molex </h5>'
    '<div class="article__header__actions"></div><h3 class="article__header__text__title '
    'article__header__text__title--7"><a href="https://koch.avature.net/en_US/careers/JobDetail/'
    '{slug}/{id}"> {title} </a></h3></div></div><div class="article__content">'
    '<div class="article__content__field m--t--s"><div class="article__content__field__label"> '
    'Location: </div><div class="article__content__field__value"> Hanoi, Hanoi </div></div>'
    '<div class="article__content__field m--t--s"><div class="article__content__field__label"> '
    'Job Number: </div><div class="article__content__field__value"> {id} </div></div></div>'
    "</article>"
)
AV_HARMAN = (
    '<article class="article article--result" id="article--1"><div class="article__header">'
    '<div class="article__header__text"><h3 class="article__header__text__title title title--04">'
    '<a class="link" href="https://jobsearch.harman.com/en_US/careers/JobDetail/{slug}/{id}"> '
    '{title} </a></h3><div class="article__header__text__subtitle"><span class="list-item-location">'
    '<strong> Location:</strong> Aarhus - Central Jutland, Denmark</span><span aria-hidden="true" '
    'class="separator"> • </span><span class="list-item-ref"><strong> Ref #</strong> '
    "R-55686-2026</span></div></div></div></article>"
)
AV_CDCN = (
    '<article class="article article--result"><div class="article__header">'
    '<div class="article__header__text"><h3 class="article__header__text__title '
    'article__header__text__title--4"><a href="https://cdcn.avature.net/careers/JobDetail/{slug}/'
    '{id}"> {title} </a></h3><div class="article__header__text__subtitle"><span> MT - Missoula '
    '</span> · <span> Posted 14-Jul-2026 </span></div></div><div class="article__header__actions">'
    '<a class="button button--secondary" href="https://cdcn.avature.net/careers/ApplicationMethods?'
    'jobId={id}" tabindex="0"> Apply </a></div></div></article>'
)
AV_POMERLEAU = (
    '<article class="article article--result"><div class="article__header">'
    '<div class="article__header__text"><h3 class="article__header__text__title '
    'article__header__text__title--4"><a href="https://pomerleau.avature.net/en_US/careers/'
    'JobDetail/{slug}/{id}"> {title} </a></h3><div class="article__header__text__subtitle">'
    '<span class="list-item-ref">Ref #7144</span><span aria-hidden="true" class="separator"> • '
    '</span><span class="list-item-posted">Posted 02-Oct-2026</span></div></div></div></article>'
)
# Copied from the live pages on 2026-11-01. Macquarie links its detail page
# by query (JobDetail?jobId=) and labels the place with an icon; National Bank
# lists results as rows of a table under a header row.
AV_MACQUARIE = (
    '<article class="article article--result clearfix"><div class="article__container">'
    '<div class="article__header"><h3 class="article__header__text__title title title--02">'
    '<a class="link" href="https://recruitment.macquarie.com/en_US/careers/JobDetail?jobId={id}">'
    ' {title} </a></h3></div><div class="article__content"><div class="article__content__details">'
    '<div class="article__details__data"><p class="icon">ID</p><p> {id} </p></div>'
    '<div class="article__details__data"><img alt="Office Location:" aria-hidden="true" '
    'src="https://recruitment.macquarie.com/portal/46/images/icon-location.svg"/><p> London Office '
    '</p></div><div class="article__details__data"><img alt="Posted Date:" aria-hidden="true" '
    'src="https://recruitment.macquarie.com/portal/46/images/icon--date.svg"/><p> 30 Oct 2026 '
    "</p></div></div></div></div></article>"
)
AV_BNC_ROW = (
    '<tr><th scope="row"><a class="link fw--500" data-map="job-detail-link" '
    'href="https://emplois.bnc.ca/en_CA/careers/JobDetail/{slug}/{id}" title="{title}"> {title} '
    '</a><a class="visibility--only-mobile table__row__toggle"></a></th>'
    "<td> Surrey, British Columbia </td><td> On-Site </td></tr>"
)


# Copied from Lululemon's live page on 2026-12-13, served on its own domain
# with no avature.net host. The place is padded with runs of spaces around
# its separators, and the legend carries no `__text` level.
AV_LULULEMON = (
    '<article class="article article--result"><div class="article__header">'
    '<div class="article__header__text"><h3 class="article__header__text__title '
    'article__header__text__title--5"><a href="https://careers.lululemon.com/en_US/careers/'
    'JobDetail/{slug}/{id}"> {title} </a></h3><div class="article__header__text__subtitle">'
    "<span> United States of America                    \u00b7                    Texas"
    "                    \u00b7                    Dallas </span></div></div>"
    '<div class="article__header__actions custom--button item--detail--link only--desktop">'
    '<a class="apply" href="https://careers.lululemon.com/en_US/careers/ApplicationMethods?'
    'jobId={id}" tabindex="0"> Apply </a></div></div><div class="article__content"> Who We Are'
    " lululemon is an innovative performance apparel company...</div></article>"
)
LULULEMON = "https://careers.lululemon.com/en_US/careers/SearchJobs"

# Mettler Toledo: items of a list, the places between a category and a
# date, a share link per item that carries the posting's address.
AV_METTLER = (
    '<li class="list__item list__item--boxed clearfix"><div class="list__item__text">'
    '<div class="list__item__text__title"><a href="https://careers.mt.com/en_US/careers/'
    'JobDetail/{slug}/{id}">{title}</a></div><div class="list__item__text__subtitle">'
    "<span>Finance &amp; Legal.</span> <span>Maharashtra.</span> <span>Mumbai.</span>"
    " <span>India.</span> <span>12-Dec-2026.</span> </div></div>"
    '<div class="list__item__actions"><div class="social-share"><a class="social-share__popup'
    '__icon" href="https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fcareers.mt.com'
    '%2Fen_US%2Fcareers%2FJobDetail%2F{slug}%2F{id}&amp;display=popup">Share</a></div></div>'
    "</li>"
)
METTLER = "https://careers.mt.com/en_US/careers/SearchJobs"
# Smurfit Westrock: an article whose posting is a FolderDetail page.
AV_SMURFIT = (
    '<article class="article article--result"><div class="article__header">'
    '<div class="article__header__text"><h2 class="article__header__text__title">'
    '<a class="link" href="https://smurfitwestrockta.avature.net/en_US/careers/FolderDetail/'
    '{slug}/{id}"> {title} </a></h2><div class="article__header__text__subtitle">'
    '<span class="list-item-ref">Job ID: ATR70507</span> <span class="list-item-location">'
    'MS Tupelo</span> <span class="list-item-posted">Date Posted 11-Dec-2026</span></div></div>'
    '<div class="article__header__actions"><a class="button button--primary" href="https://'
    'smurfitwestrockta.avature.net/en_US/careers/Login?folderId={id}">Apply</a>'
    '<a class="shareButton" href="mailto:?subject=&amp;body=https%3A%2F%2Fsmurfitwestrockta'
    '.avature.net%2Fen_US%2Fcareers%2FFolderDetail%2F{slug}%2F{id}">Email</a></div></div>'
    "</article>"
)
SMURFIT = "https://smurfitwestrockta.avature.net/en_US/careers/SearchJobs"


def _av_table(rows: str) -> str:
    return (
        '<table class="table table--default table--jobs"><thead><tr>'
        '<th class="sort__item" scope="col"> Name </th>'
        '<th class="sort__item" scope="col"> Location(s) </th>'
        '<th class="sort__item" scope="col"> Attendance </th></tr></thead>'
        f"<tbody>{rows}</tbody></table>"
    )


def _av_article(template: str, n: int) -> str:
    return template.format(slug=f"Role-{n}", id=n, title=f"Role {n}")


def _av_page(articles: str, next_link: str = "", legend: str = "") -> str:
    """A search page around its results, laid out as the live pages are."""
    return (
        '<html><head><meta name="avature.portal.id" content="4"/></head>'
        f'<body><div class="list-controls list-controls--top clearfix">{legend}'
        f'<nav aria-label="Pagination Navigation">{next_link}</nav></div>'
        f'<div class="results results--listed">{articles}</div></body></html>'
    )


class _AvResp:
    def __init__(self, url: str, text: str, status: int = 200):
        self.url, self.text, self.status_code = url, text, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _av_serve(monkeypatch, pages):
    """GET answered by `pages(url)`, every url asked recorded."""
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return pages(url)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_avature_follows_the_next_link_the_page_gives(monkeypatch):
    """Bloomberg on 2026-10-05: 12 rows a page whatever jobRecordsPerPage
    asks, "1-12 of 348 results", and a next link to jobOffset=12. Here the
    tenant pages by 2, so a loop that steps by the size it asked for skips
    rows, and one that stops on a short page stops after the first."""
    search = "https://bloomberg.avature.net/careers/SearchJobs"

    def pages(url):
        offset = int(url.split("jobOffset=")[1]) if "jobOffset=" in url else 0
        rows = [n for n in (1, 2, 3) if offset < n <= offset + 2]
        following = (
            '<a class="list-controls__pagination__item link paginationNextLink" '
            f'href="{search}/?jobRecordsPerPage=2&amp;jobOffset={offset + 2}"> Next &gt;&gt; </a>'
            if offset + 2 < 3
            else ""
        )
        legend = (
            '<div class="list-controls__text__legend" aria-label="3 results"> '
            f"{offset + 1}-{offset + len(rows)} of 3 results </div>"
        )
        body = "".join(_av_article(AV_BLOOMBERG, n) for n in rows)
        return _AvResp(url, _av_page(body, following, legend))

    asked = _av_serve(monkeypatch, pages)
    out = formats.fetch_listings(search, "Bloomberg")
    assert [p.title for p in out] == ["Role 1", "Role 2", "Role 3"]
    assert out[0].url == "https://bloomberg.avature.net/careers/JobDetail/Role-1/1"
    assert out[0].locations == ["Hong Kong, Hong Kong"]
    assert all(p.company == "Bloomberg" for p in out)
    assert asked == [search, f"{search}/?jobRecordsPerPage=2&jobOffset=2"]


def test_avature_pages_by_the_offset_the_template_names(monkeypatch):
    """Siemens pages by folderOffset, puts the next link's class on its <li>,
    and answers its first page to every jobOffset (2026-10-05), so a fetcher
    that builds jobOffset itself reads page one forever."""
    search = "https://siemens.avature.net/en_US/externaljobs/SearchJobs"
    final = "https://jobs.siemens.com/en_US/externaljobs/SearchJobs"

    def pages(url):
        second = "folderOffset=2" in url
        rows = (3,) if second else (1, 2)
        following = (
            ""
            if second
            else '<li class="list-controls__pagination__item paginationNextLink"> '
            f'<a href="{final}/?folderRecordsPerPage=2&amp;folderOffset=2"> Next </a> </li>'
        )
        legend = (
            '<div aria-label="999+ results" class="list-controls__text__legend"> '
            "1 - 2 of 999+ results </div>"
        )
        body = "".join(_av_article(AV_SIEMENS, n) for n in rows)
        return _AvResp(final if url == search else url, _av_page(body, following, legend))

    _av_serve(monkeypatch, pages)
    out = formats.fetch_listings(search, "Siemens")
    assert [p.title for p in out] == ["Role 1", "Role 2", "Role 3"]
    assert out[2].url == "https://jobs.siemens.com/en_US/externaljobs/JobDetail/3"
    assert out[0].locations == ["Bangalore, Karnataka, India"]


def test_an_avature_walk_short_of_its_stated_count_is_partial(monkeypatch):
    """The legend says four and the walk ends at three: one posting was not
    seen, which is not evidence it closed."""
    legend = '<div class="list-controls__text__legend"> 1-3 of 4 results </div>'
    body = "".join(_av_article(AV_BLOOMBERG, n) for n in (1, 2, 3))
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body, "", legend)))
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings("https://bloomberg.avature.net/careers/SearchJobs", "Bloomberg")
    assert len(raised.value.postings) == 3


def test_an_avature_next_link_back_to_a_page_already_read_is_partial(monkeypatch):
    """Two Sigma states no count. A next link that leads to rows already seen
    means the list moved or wrapped, so the walk proves nothing."""
    search = "https://twosigma.avature.net/careers/OpenRoles"
    following = f'<a class="paginationNextLink" href="{search}/?jobOffset=2"> Next </a>'
    body = "".join(_av_article(AV_TWO_SIGMA, n) for n in (1, 2))
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body, following)))
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(search, "Two Sigma")
    assert [p.title for p in raised.value.postings] == ["Role 1", "Role 2"]


@pytest.mark.parametrize(
    "past_window",
    [
        # Koch from offset 2,000 (2026-10-05).
        (406, "<html>406 Not Acceptable</html>"),
        # Siemens at offset 2,004, the next link its page at 1,998 gave (2026-12-08).
        (500, "<html>Internal Server Error</html>"),
    ],
)
def test_an_avature_walk_into_the_window_is_partial(monkeypatch, past_window):
    """A tenant with no count to check against answers an error past the
    window. The walk stops at the window without asking for that page, and
    the rows past it are unseen, not closed."""
    monkeypatch.setattr(board_avature, "_AVATURE_WINDOW", 2)
    search = "https://koch.avature.net/en_US/careers/SearchJobs"
    status, text = past_window

    def koch(url):
        if "jobOffset=2" in url:
            return _AvResp(url, text, status)
        following = f'<a class="paginationNextLink" href="{search}/?jobOffset=2"> Next </a>'
        body = "".join(_av_article(AV_KOCH, n) for n in (1, 2))
        return _AvResp(url, _av_page(body, following))

    asked = _av_serve(monkeypatch, koch)
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(search, "Koch")
    assert [p.locations for p in raised.value.postings] == [["Hanoi, Hanoi"]] * 2
    assert asked == [search]

    # An empty page at the window ends the walk as the end of the list would.
    body = "".join(_av_article(AV_TWO_SIGMA, n) for n in (1, 2))
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body)))
    with pytest.raises(PartialPull):
        formats.fetch_listings("https://twosigma.avature.net/careers/OpenRoles", "Two Sigma")


def test_an_uncounted_avature_walk_under_the_window_is_complete(monkeypatch):
    body = "".join(_av_article(AV_TWO_SIGMA, n) for n in (1, 2))
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body)))
    out = formats.fetch_listings("https://twosigma.avature.net/careers/OpenRoles", "Two Sigma")
    assert [p.locations for p in out] == [["United States - NY New York"]] * 2


@pytest.mark.parametrize(
    "template, expected",
    [
        (AV_BLOOMBERG, ["Hong Kong, Hong Kong"]),
        (AV_TWO_SIGMA, ["United States - NY New York"]),
        (AV_SIEMENS, ["Bangalore, Karnataka, India"]),
        (AV_KOCH, ["Hanoi, Hanoi"]),
        # The label is a <strong> inside the location span.
        (AV_HARMAN, ["Aarhus - Central Jutland, Denmark"]),
        (AV_CDCN, ["MT - Missoula"]),
        (AV_MACQUARIE, ["London Office"]),
        # No place on the list page: nothing, not the reference number.
        (AV_POMERLEAU, []),
    ],
)
def test_avature_reads_the_place_from_each_template(monkeypatch, template, expected):
    body = _av_article(template, 1)
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body)))
    [posting] = formats.fetch_listings("https://x.avature.net/careers/SearchJobs", "X")
    assert posting.title == "Role 1"
    assert posting.locations == expected


def test_avature_reads_a_table_of_results(monkeypatch):
    """National Bank on 2026-11-01: results are table rows, the place is the
    column headed Location(s), and the legend counts "411 result(s)"."""
    rows = "".join(_av_article(AV_BNC_ROW, n) for n in (1, 2))
    legend = '<div aria-label="2 result(s)" class="list-controls__text__legend"> 1-2 of 2 </div>'
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(_av_table(rows), "", legend)))
    out = formats.fetch_listings(
        "https://bnc.avature.net/en_CA/careers/SearchJobs", "National Bank"
    )
    assert [p.title for p in out] == ["Role 1", "Role 2"]
    assert out[0].url == "https://emplois.bnc.ca/en_CA/careers/JobDetail/Role-1/1"
    assert out[0].locations == ["Surrey, British Columbia"]


def test_an_avature_row_without_a_title_is_partial(monkeypatch):
    """National Bank's English list left two of 411 titles blank on
    2026-11-01, posted only in French. The row exists, so the pull is short."""
    rows = _av_article(AV_BNC_ROW, 1) + AV_BNC_ROW.format(slug="Role-2", id=2, title="")
    legend = '<div aria-label="2 result(s)" class="list-controls__text__legend"> 1-2 of 2 </div>'
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(_av_table(rows), "", legend)))
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings("https://bnc.avature.net/en_CA/careers/SearchJobs", "National Bank")
    assert [p.title for p in raised.value.postings] == ["Role 1"]


def test_avature_counts_a_french_legend(monkeypatch):
    """ "411 résultats": a count the walk must reach, so one row short is partial."""
    legend = '<div aria-label="3 résultats" class="list-controls__text__legend"> 1-2 de 3 </div>'
    body = "".join(_av_article(AV_BLOOMBERG, n) for n in (1, 2))
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body, "", legend)))
    with pytest.raises(PartialPull):
        formats.fetch_listings("https://bnc.avature.net/fr_CA/careers/SearchJobs", "National Bank")


def test_avature_reads_a_tenant_on_its_own_domain_to_its_legend(monkeypatch):
    """Lululemon on 2026-12-13: careers.lululemon.com serves the search with
    no avature.net host, its legend is `list-controls__legend` ("1-10 of 977
    results"), and its place is padded with spaces. Read as a template with
    no count, a walk one row short would have passed as complete."""
    legend = '<div class="list-controls__legend" tabindex="0"> 1-2 of 3 results </div>'
    body = "".join(_av_article(AV_LULULEMON, n) for n in (1, 2))
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body, "", legend)))
    assert formats.kind(LULULEMON) == "avature"
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(LULULEMON, "lululemon")
    [first, _] = raised.value.postings
    assert first.url == "https://careers.lululemon.com/en_US/careers/JobDetail/Role-1/1"
    assert first.locations == ["United States of America \u00b7 Texas \u00b7 Dallas"]

    legend = legend.replace("of 3", "of 2")
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body, "", legend)))
    assert len(formats.fetch_listings(LULULEMON, "lululemon")) == 2


def test_a_search_path_on_a_site_that_is_not_avatures_fails_the_pull(monkeypatch):
    """Off avature.net the format is known by its path alone, so a page that
    names no Avature portal is another site's, and reading it as an empty
    board would retire every posting the source had."""
    page = _av_page("").replace('<meta name="avature.portal.id" content="4"/>', "")
    _av_serve(monkeypatch, lambda url: _AvResp(url, page))
    with pytest.raises(ValueError, match="not an Avature portal page"):
        formats.fetch_listings("https://careers.example.com/en_US/careers/SearchJobs", "Example")


def test_avature_reads_a_list_of_results_counted_under_the_pagination(monkeypatch):
    """Mettler Toledo on 2026-12-13: results are items of ul.list--jobs and
    the count is the pagination's legend ("1-10 of 548 results"). Read
    before, the page parsed no rows and stated no count, so a pull of
    nothing passed as complete."""
    items = "".join(_av_article(AV_METTLER, n) for n in (1, 2))
    page = _av_page(f'<ul class="list list--jobs">{items}</ul>').replace(
        "</body>", '<span class="pagination__legend">1-2 of 3 results</span></body>'
    )
    _av_serve(monkeypatch, lambda url: _AvResp(url, page))
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(METTLER, "Mettler Toledo")
    [first, second] = raised.value.postings
    assert first.title == "Role 1"
    assert first.url == "https://careers.mt.com/en_US/careers/JobDetail/Role-1/1"
    assert first.locations == ["Maharashtra, Mumbai, India"]
    assert second.title == "Role 2"

    page = page.replace("of 3", "of 2")
    _av_serve(monkeypatch, lambda url: _AvResp(url, page))
    assert len(formats.fetch_listings(METTLER, "Mettler Toledo")) == 2


def test_avature_reads_a_posting_on_a_folder_detail_page(monkeypatch):
    """Smurfit Westrock on 2026-12-13 links its postings as FolderDetail
    pages, which serve JobPosting JSON-LD as JobDetail pages do; the share
    link's address in a query is not a second posting."""
    body = _av_article(AV_SMURFIT, 1)
    _av_serve(monkeypatch, lambda url: _AvResp(url, _av_page(body)))
    [posting] = formats.fetch_listings(SMURFIT, "Smurfit Westrock")
    assert posting.title == "Role 1"
    assert posting.url == (
        "https://smurfitwestrockta.avature.net/en_US/careers/FolderDetail/Role-1/1"
    )
    assert posting.locations == ["MS Tupelo"]
