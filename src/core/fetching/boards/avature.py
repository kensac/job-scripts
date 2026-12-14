"""Fetch listings from the Avature board format."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

AVATURE_DOMAIN = "avature.net"
# A tenant's search page on its own domain, which the format reads there:
# careers.lululemon.com/en_US/careers/SearchJobs answers the search itself
# and has no avature.net host to redirect from (2026-12-13). The locale and
# portal are the tenant's, and the page name is SearchJobs or a variant of
# it (SearchJobsCorporate at Ralph Lauren), in Avature's own case.
AVATURE_SEARCH = re.compile(r"(?:/[a-z]{2}_[A-Z]{2})?/[A-Za-z0-9_-]+/SearchJobs[A-Za-z]*/?")
# Every Avature portal page names its portal in this meta tag (Bloomberg,
# Two Sigma, National Bank, Koch, Siemens, Macquarie and Lululemon,
# 2026-12-13). A page on another host without it is some other site's.
_AVATURE_PORTAL = 'meta[name="avature.portal.id"]'


def is_avature_listing(host: str, path: str) -> bool:
    """Whether a listings URL is an Avature search page: any page on a
    tenant's avature.net host, or the search page's own path on any other."""
    return host.endswith(f".{AVATURE_DOMAIN}") or bool(AVATURE_SEARCH.fullmatch(path))


# A portal page in a locale names it first: /en_US/careers/SearchJobs.
_AVATURE_LOCALE = re.compile(r"[a-z]{2}_[A-Z]{2}")
# The pages every portal serves under Avature's own names that are not its
# search: sign-in and registration, a posting, a saved job (Jack Henry,
# Delta, Bloomberg, Smurfit Westrock, 2026-12-14). A tenant may name its
# search page itself (Two Sigma's OpenRoles), so a page not listed here is
# taken as the search page it may be, and its reader decides.
_AVATURE_PORTAL_PAGES = frozenset({"Login", "Register", "JobDetail", "FolderDetail", "SaveJob"})
# The portal's search page under Avature's own name, which every portal read
# serves except where the tenant renamed it (Two Sigma's answers 404).
_AVATURE_DEFAULT_SEARCH = "SearchJobs"


def avature_board_of(url: str) -> tuple[Board, ...]:
    """The search page of the portal a URL is on. A search page is itself,
    its filters and paging dropped: a filtered search reads a slice of the
    board (Smurfit Westrock's 32 of 837). On a tenant's avature.net host,
    the portal's root, sign-in, registration or a posting reduces to the
    portal's SearchJobs page."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    if AVATURE_SEARCH.fullmatch(parsed.path):
        return (Board(f"https://{host}{path}", _avature_slug(host)),)
    if not host.endswith(f".{AVATURE_DOMAIN}"):
        return ()
    segments = url_segments(path)
    locale = segments[:1] if segments and _AVATURE_LOCALE.fullmatch(segments[0]) else []
    rest = segments[len(locale) :]
    if not rest or (len(rest) > 1 and rest[1] not in _AVATURE_PORTAL_PAGES):
        return ()
    search = "/".join([*locale, rest[0], _AVATURE_DEFAULT_SEARCH])
    return (Board(f"https://{host}/{search}", _avature_slug(host)),)


def _avature_slug(host: str) -> str:
    """The tenant: its avature.net label, or the employer's own host."""
    return host.removesuffix(f".{AVATURE_DOMAIN}")


def read_avature(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.avature.net/[{locale}/]{portal}/{search page}

    The listings URL is the tenant's own search page (SearchJobs at Bloomberg,
    OpenRoles at Two Sigma), on its avature.net host where it has one, which
    redirects to its own domain, or else on that domain. A page that does not
    name an Avature portal fails the pull: a URL on another domain is read as
    Avature's by its path alone.

    The paged search page is the only source complete on every tenant
    (measured 2026-10-05): the RSS feed returns the same 20 items whatever
    offset or size is asked, the sitemap lists no postings at Two Sigma, and
    there is no JSON. The walk follows the page's own next link rather than
    building one: the tenant fixes its page size (6 to 25) and ignores the
    size asked for, and the offset's name is the template's (jobOffset at
    Bloomberg, folderOffset at Siemens, which answers its first page to every
    jobOffset). Some templates state the count ("1-12 of 348 results") and
    some do not (Two Sigma, Koch); where there is one, it is what proves the
    walk complete. Most templates list each result as an article; National
    Bank's lists them as rows of a table and Mettler Toledo's as items of a
    list. The text is not on the list page.
    """
    seen: dict[str, JobPosting] = {}
    stated: int | None = None
    incomplete = False
    read = 0
    page_url: str | None = url
    while page_url:
        resp = paced_get(page_url)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        if read == 0:
            if soup.select_one(_AVATURE_PORTAL) is None:
                raise ValueError(f"{resp.url} is not an Avature portal page")
            stated = _avature_stated(soup)
        articles = soup.select(_AVATURE_RESULT)
        fresh = [
            p for p in (_avature_posting(a, company) for a in articles) if p and p.url not in seen
        ]
        # A posting already seen means the list moved under the walk, or the
        # next link led back to a page already read; an article without a
        # title is one this parser missed. Either way absence stops being
        # evidence of a closure.
        incomplete |= len(fresh) < len(articles)
        seen.update((p.url, p) for p in fresh)
        read += len(articles)
        # The class is on the anchor at most tenants and on its <li> at Siemens.
        following = soup.select_one("a.paginationNextLink[href], .paginationNextLink a[href]")
        # The page past the window is never asked for (below): the tenant's
        # own next link points there, and what it answers is not a page.
        within = read < _AVATURE_WINDOW
        page_url = (
            urljoin(resp.url, str(following["href"])) if fresh and following and within else None
        )
    postings = list(seen.values())
    if (
        incomplete
        or (stated is not None and len(postings) < stated)
        or (stated is None and len(postings) >= _AVATURE_WINDOW)
    ):
        raise PartialPull(postings)
    return postings


# A search serves no row past offset 2,000. Measured 2026-10-05: Koch answers
# 406 from offset 2,000 on, and Siemens, which states only "999+ results",
# answers an empty page from 2,001; on 2026-12-08 Siemens answered 500 at
# offset 2,004, the next link of its page at 1,998, and failed every pull.
# So the walk stops once it has read 2,000 rows rather than asking past
# them, and a walk that long with no count to check it against cannot tell
# the end of the list from the end of the window.
_AVATURE_WINDOW = 2000
_AVATURE_DETAIL = re.compile(r"/(?:Job|Folder)Detail(?:/|\?)")
_AVATURE_DATE = re.compile(r"\d{1,2}-[A-Za-z]{3}-\d{4}")

# Mettler Toledo's template lists items of ul.list--jobs (2026-12-13).
_AVATURE_RESULT = (
    "article.article--result, table.table--jobs tbody tr, ul.list--jobs > li.list__item"
)

# "999+ results" (Siemens) states no count, and the pattern does not match it.
# National Bank says "411 result(s)" in English and "411 résultats" in French.
_AVATURE_COUNT = re.compile(r"([\d,]+)\s+r[eé]sult", re.I)


def _avature_stated(soup: BeautifulSoup) -> int | None:
    """The count the search page states, or None where its template says none.
    MetLife hides the visible text and keeps the count in aria-label;
    Lululemon's template names the legend without the `__text` level
    ("1-10 of 977 results", 2026-12-13), and Mettler Toledo's states it only
    under the pagination ("1-10 of 548 results", 2026-12-13)."""
    legend = soup.select_one(
        ".list-controls__text__legend, .list-controls__legend, .pagination__legend"
    )
    if legend is None:
        return None
    m = _AVATURE_COUNT.search(f"{legend.get('aria-label') or ''} {legend.get_text(' ')}")
    return int(m.group(1).replace(",", "")) if m else None


def _avature_posting(article: Tag, company: str) -> JobPosting | None:
    # Macquarie links JobDetail?jobId=24902; the others JobDetail/{slug}/{id},
    # and Smurfit Westrock FolderDetail/{slug}/{id} (2026-12-13), a posting
    # page like the others. Share links carry the address in their query, so
    # only a link whose path names the posting counts.
    for link in article.select('a[href*="/JobDetail"], a[href*="/FolderDetail"]'):
        if not _AVATURE_DETAIL.search(urlparse(str(link["href"])).path + "?"):
            continue
        title = " ".join(link.get_text(" ").split())
        if title and "button" not in (link.get("class") or []):
            return posting_from_listing(
                company, title, _avature_locations(article), str(link["href"]), 0
            )
    return None


def _avature_locations(article: Tag) -> list[str]:
    """Where the posting is, from whichever field this tenant's template uses.

    Each tenant designs its own list markup. Measured 2026-10-05: a
    list-item-location span (Bloomberg, Harman and ManTech behind a
    "Location:" label, MetLife, Siemens as city, state and country spans
    inside it), a field labelled Location (Koch), or an unlabelled first span
    under the title (Two Sigma, CDCN). Measured 2026-11-01: a detail whose
    icon is labelled "Office Location:" (Macquarie), or the table column
    headed "Location(s)" (National Bank). Pomerleau lists no place at all,
    and returns nothing rather than a guess.
    """
    if article.name == "tr":
        table = article.find_parent("table")
        heads = (
            [th.get_text(" ", strip=True).lower() for th in table.select("thead th")]
            if table
            else []
        )
        cells = article.find_all(["th", "td"], recursive=False)
        return [
            cell.get_text(" ", strip=True)
            for head, cell in zip(heads, cells, strict=False)
            if head.startswith("location")
        ][:1]
    for icon in article.select(".article__details__data img[alt]"):
        value = icon.find_next_sibling("p")
        if "location" in str(icon["alt"]).lower() and value:
            return [value.get_text(" ", strip=True)]
    if article.name == "li":
        # Mettler Toledo: category, then the places, then the date, each a
        # span ending in a period ("Finance & Legal.", "Maharashtra.",
        # "Mumbai.", "India.", "12-Dec-2026.").
        spans = [
            span.get_text(" ", strip=True).rstrip(".")
            for span in article.select(".list__item__text__subtitle > span")
        ]
        places = [s for s in spans[1:] if s and not _AVATURE_DATE.fullmatch(s)]
        return [", ".join(places)] if places else []
    if el := article.select_one(".list-item-location"):
        return [re.sub(r"^location:\s*", "", " ".join(el.get_text().split()), flags=re.I)]
    for label in article.select(".article__content__field__label"):
        value = label.find_next_sibling(class_="article__content__field__value")
        if label.get_text(strip=True).rstrip(":").lower() == "location" and value:
            return [value.get_text(" ", strip=True)]
    # A classed subtitle span names its own field (Pomerleau's list-item-ref).
    if el := article.select_one(
        ".article__header__text__subtitle > span:not([class]), "
        ".article__header__content__text > span"
    ):
        # Lululemon pads its "country · state · city" with runs of spaces.
        return [" ".join(el.get_text(" ").split())]
    return []
