"""Find the board a source's stored URL points at, as a URL a reader pulls.

A source whose listings URL no reader matches (`format_for_url` answers
sheet_era) pulls nothing, and most such rows name a board in some other
shape: a careers page on the platform's own host, a posting, an embed
script, or the employer's own careers page with the board linked or framed
inside it. `resolve_board` tries, in order, and stops at the first answer:

0. A URL some reader already matches is verified as it stands, unless its
   format reduces it to another listings URL (a filtered Avature search, a
   portal's sign-in page), which goes to step 1.
1. A URL on a reader's own host is reduced by that format's `board_of`
   (formats.py), whatever page of the platform it is. A URL that names no
   board but whose format names the page that does (`board_page`: an
   Oracle tenant's bare host, a platform's "powered by" link) goes to step
   2 with that page. A host that cannot carry an employer's board (social
   media, a job aggregator, a shared document, an ATS with no reader, a
   platform's own site, a platform that serves career sites only on
   employers' own domains) is answered with its `Reason` without a fetch.
2. Any other URL is fetched as the employer's page. Every URL in its HTML
   (links, frames, scripts, bare tenant hosts) goes through step 1, and a
   format whose tenant id only the page carries reads it (`board_on_page`).
   A page that names no board has one level of its own careers links
   followed.
3. A page whose static HTML names no board is rendered in the browser
   (`rendered.render`), and step 2's detection runs over its DOM and every
   request it made: a script that loads the board names it only there. The
   page is rendered once, and its best careers link once more when the page
   itself names nothing.

A page that names no board after steps 2 and 3 is classified by what it
showed: a link to an ATS with no reader, a login page, or a platform page
with no tenant.

A board that is a listing site's page for one company (a YC company's jobs
page) is a fallback: the company's own website, as that page names it, is
resolved first, and the listing site's board is taken only where the site
names no board of its own.

A candidate is a board only once its reader has pulled it: a parse, of zero
postings or more, is a board, and a failure is not, nor is a partial pull
that read no posting (rows the reader could not read are not a board's).
Nothing is invented: a candidate's tenant is always one a URL or a page
named.

Nothing is written. `main` runs the resolver over a CSV of (name, url) rows
and writes a JSON report for an administrator to apply:

    python -m core.fetching.boards.resolve --csv sources.csv --out resolved.json
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import logging
import re
import sys
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from core.fetching import client
from core.fetching.boards import rendered
from core.fetching.boards.common import Board, PartialPull, paced_get, url_segments
from core.fetching.boards.formats import FORMATS, SHEET_ERA, BoardFormat, format_for_url
from core.fetching.posting import JobPosting

logger = logging.getLogger(__name__)


class Reason:
    """Why a URL resolved to no board. The categories a report counts."""

    NOT_A_URL = "not a URL"
    SOCIAL = "social media page"
    AGGREGATOR = "job aggregator, not an employer board"
    DOCUMENT = "shared document"
    LOGIN = "login page"
    UNSUPPORTED = "ATS with no reader"
    PLATFORM_NO_TENANT = "platform page that names no board"
    FETCH_FAILED = "page fetch failed"
    NO_ATS = "no ATS board found"
    NOT_VERIFIED = "board did not verify"
    SEVERAL = "page names several boards"


@dataclass(frozen=True, slots=True)
class Resolution:
    """What one URL resolved to: a verified board, or the reason there is none."""

    url: str
    listings_url: str | None = None
    format: str | None = None
    slug: str | None = None
    postings: int | None = None
    partial: bool = False
    titles: tuple[str, ...] = ()
    # Where the board was found: "reader" (the URL already was one), "url"
    # (step 1), "page" or "linked page" (step 2), "rendered page" or
    # "rendered linked page" (step 3), or "company site" (a listing site's
    # company page that named the company's own board).
    via: str | None = None
    reason: str | None = None
    detail: str | None = None
    # Candidates whose pull failed, with the failure.
    rejected: tuple[str, ...] = field(default=())


# Hosts whose pages are a person's or company's social profile, never a board.
_SOCIAL = ("instagram.com", "facebook.com", "linkedin.com", "twitter.com", "x.com", "youtube.com")
# Sites that list other employers' postings. raw.githubusercontent.com is the
# community lists, which the sheet-era reader already pulls as aggregators.
_AGGREGATORS = (
    "ycombinator.com",
    "workatastartup.com",
    "indeed.com",
    "angel.co",
    "wellfound.com",
    "glassdoor.com",
    "jobright.ai",
    "ziprecruiter.com",
    "builtin.com",
    "sorce.jobs",
    "raw.githubusercontent.com",
)
_DOCUMENTS = ("docs.google.com", "airtable.com", "notion.site", "notion.so")
# Applicant tracking systems with no reader here, by the domain their boards
# are served on: the ones the switched-off sources named on 2026-11-28, so a
# report counts what a new reader would reach.
_UNSUPPORTED_ATS = {
    # JobDiva's portal API asks a Cloudflare Turnstile token of every call
    # and answered 403 "Captcha verification failed" without one (2026-11-28).
    "jobdiva.com": "JobDiva",
    "paycor.com": "Paycor",
    "factorialhr.com": "Factorial",
    # A Teamtailor career site on the employer's own domain loads its assets
    # from here; one whose head links no feed names no board the format
    # could read.
    "teamtailor-cdn.com": "Teamtailor (on the employer's domain)",
}
# The domains of the platforms that do have a reader. A URL on one that no
# reader reduced is either a page whose board only its HTML names (an
# Eightfold or ApplicantPro careers page, an older Dayforce link that
# redirects to its board) or the platform's own site, which names no tenant.
_PLATFORM_DOMAINS = (
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workable.com",
    "smartrecruiters.com",
    "myworkdayjobs.com",
    "myworkdaysite.com",
    "gem.com",
    "pinpointhq.com",
    "rippling.com",
    "adp.com",
    "ultipro.com",
    "ukg.net",
    "paylocity.com",
    "jazz.co",
    "jazzhr.com",
    "applytojob.com",
    "jobvite.com",
    "bamboohr.com",
    "breezy.hr",
    "teamtailor.com",
    "recruiterflow.com",
    "kula.ai",
    "careers.hibob.com",
    "keka.com",
    "careers-page.com",
    "manatal.com",
    "recruitee.com",
    "personio.com",
    "personio.de",
    "homerun.co",
    "icims.com",
    "successfactors.com",
    "eightfold.ai",
    "paycomonline.net",
    "applicantpro.com",
    "isolvedhire.com",
    "dayforcehcm.com",
    "hirebridge.com",
    "dover.com",
    "gusto.com",
    "trinethire.com",
    "jobscore.com",
    "comeet.com",
    "comeet.co",
    "careerplug.com",
    "apscareerportal.com",
    "clearcompany.com",
    "hrmdirect.com",
    "harri.com",
    "zohorecruit.com",
    "zohorecruit.eu",
    "zohorecruit.in",
    "zohorecruit.com.au",
    "zohorecruit.jp",
    "zohorecruit.ca",
    "recruitcrm.io",
    "freshteam.com",
    "recruitingbypaycor.com",
    "newtonsoftware.com",
    "talentlyft.com",
    "join.com",
    "curately.ai",
)
# Platforms that serve career sites only on employers' own domains, so no
# page on their own hosts names one: Paradox's <tenant>.paradox.ai is its
# recruiters' sign-in (darden.paradox.ai, and olivia.paradox.ai, the host of
# Paradox's own assistant that employers' pages embed: Hubbell's), and
# cdn.sites.<tenant>.paradox.ai serves assets and refuses anything else
# (2026-12-14). The career site is found from the employer's page.
_EMPLOYER_HOSTED = {"paradox.ai": "Paradox serves its career sites on employers' own domains"}
# A platform's own site, by the first label of the host: its marketing site,
# its app, its marketing pages. A URL there is not a customer's board.
_PLATFORM_SITES = frozenset({"www", "app", "info"})
# A path that asks for credentials. A password field on the page is not
# one: 240 of the 250 careers pages it flagged on 2026-11-28 were plain
# careers pages carrying a site login or form widget.
_LOGIN_PATH = re.compile(r"log-?in|sign-?in|sign_in|/auth\b|/sso\b|dashboard", re.IGNORECASE)
# Every absolute or protocol-relative URL in a page, after entity and JSON
# unescaping. Hosts need a dot, so a `// comment` is not a URL.
_PAGE_URL = re.compile(
    r"""(?:https?:)?//[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?::\d+)?[^\s"'<>()\\`]*"""
)
# A host written without a scheme, as an embed's `data-domain="acme.bamboohr.com"`.
_BARE_HOST = re.compile(
    r"""(?<![\w./-])((?:[a-z0-9-]+\.)+[a-z]{2,})(?=[/"'\s<]|$)""", re.IGNORECASE
)
# A link to an employer's own jobs page, by its words or its path.
_CAREERS_LINK = re.compile(
    r"career|\bjobs?\b|openings|open-positions|positions|join|work-with-us|work with us|"
    r"hiring|vacanc|opportunit|employment",
    re.IGNORECASE,
)
# A careers link to a page of its own is one or two path segments deep; a
# deeper one is a posting, an article or a page of the site's blog.
_CAREERS_DEPTH = 2
# How many of a page's careers links are followed: a site's own navigation
# names its careers page, a jobs page and an open-positions page at most.
_LINKED_PAGES = 3
# More distinct candidate boards than this on one page is a list of several
# employers, not one employer's careers page, and none is pulled. Over the
# 4,186 switched-off sources on 2026-11-28, 299 pages resolved to a board and
# two named more than three: a blog post linking other companies' boards, and
# setnaio.com, which links one Paylocity board per subsidiary and is left for
# an administrator to pick.
_BOARDS_PER_PAGE = 3
# How many titles a report carries per board, as a reader's sample.
_SAMPLE_TITLES = 5
# A verification pull stops after this many distinct requests. Each one
# before it was answered and parsed, since a failure raises, which proves the
# board; the rest of a large tenant proves nothing more at a request a second
# (Starbucks' Eightfold board is 21,774 postings, 2,178 pages: 2026-10-05).
# It reads whole every one-call feed, and paged boards up to 24 pages: 480
# ADP postings, or 575 Dayforce postings after its token request.
_VERIFY_REQUESTS = 24
# The longest failure text a report keeps per candidate.
_DETAIL_CHARS = 200
# Survey defaults: one request a second to any one host, which the four new
# platforms were studied at (2026-11-28) without a refusal.
_SURVEY_PACE = 1.0
_SURVEY_WORKERS = 24
_HTML_ACCEPT = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


def _domain(host: str) -> str:
    """The registrable domain of a host, by its last two labels, or three
    where the second-level label is a country's (example.co.uk)."""
    labels = host.lower().split(".")
    keep = 3 if len(labels) > 2 and len(labels[-1]) == 2 and len(labels[-2]) <= 3 else 2
    return ".".join(labels[-keep:])


def _listed_domain(host: str, domains: Iterable[str]) -> str | None:
    """The domain of `domains` the host is, or is a subdomain of."""
    host = host.lower()
    return next((d for d in domains if host == d or host.endswith(f".{d}")), None)


def boards_of(url: str) -> list[tuple[BoardFormat, Board]]:
    """Every board a URL names by itself, by each format's own canonicaliser."""
    return [
        (board_format, board)
        for board_format in FORMATS
        if board_format.board_of is not None
        for board in board_format.board_of(url)
    ]


def _boards_on_page(url: str, text: str) -> list[tuple[BoardFormat, Board]]:
    """Every board a page names, the most often named first."""
    page = html.unescape(text)
    found: list[tuple[BoardFormat, Board]] = []
    for board_format in FORMATS:
        if board_format.board_on_page is not None:
            found += [(board_format, b) for b in board_format.board_on_page(url, page)]
    for link in _page_links(text):
        found += boards_of(link)
    for match in _BARE_HOST.finditer(page):
        found += boards_of(f"https://{match.group(1)}/")
    counts = Counter(board.listings_url.lower() for _, board in found)
    first: dict[str, tuple[BoardFormat, Board]] = {}
    for item in found:
        first.setdefault(item[1].listings_url.lower(), item)
    return sorted(first.values(), key=lambda item: -counts[item[1].listings_url.lower()])


def _distinct_boards(candidates: list[tuple[BoardFormat, Board]]) -> int:
    """How many tenants the candidates are: one Eightfold tenant is two
    listings URLs, and a board is named by every posting it links."""
    return len({(board_format.name, board.slug.lower()) for board_format, board in candidates})


def _parses_as_url(link: str) -> bool:
    try:
        urlparse(link)
    except ValueError:
        return False
    return True


def _page_links(text: str) -> list[str]:
    """Every URL a page carries, absolute, after entity and JSON unescaping.
    A string that only looks like a URL (an unbalanced `[` reads as a broken
    IPv6 host: careers.take2games.com, 2026-11-28) is not one."""
    page = html.unescape(text).replace("\\/", "/")
    links = (m.group(0) for m in _PAGE_URL.finditer(page))
    return [
        absolute
        for link in links
        if _parses_as_url(absolute := f"https:{link}" if link.startswith("//") else link)
    ]


def _unsupported_on_page(text: str) -> str | None:
    """The ATS with no reader a page links most, if any."""
    named = Counter(
        _UNSUPPORTED_ATS[d]
        for link in _page_links(text)
        if (d := _listed_domain(urlparse(link).netloc, _UNSUPPORTED_ATS)) is not None
    )
    return named.most_common(1)[0][0] if named else None


def _is_platform_site(host: str) -> bool:
    """Whether a host is a reader platform's own site rather than a tenant's."""
    host = host.lower()
    platform = _listed_domain(host, _PLATFORM_DOMAINS)
    return bool(platform) and (host == platform or host.split(".")[0] in _PLATFORM_SITES)


def _tenant_links(text: str) -> list[str]:
    """The page's links to a reader's platform on a tenant's own host that
    name no board by themselves: a tenant whose id only its own page
    carries (a <tenant>.hrmdirect.com link, which redirects to the
    ClearCompany page naming its site id). The platform's own sites name
    no tenant and are skipped."""
    found: dict[str, None] = {}
    for link in _page_links(text):
        host = urlparse(link).netloc.lower()
        if not _listed_domain(host, _PLATFORM_DOMAINS) or _is_platform_site(host):
            continue
        if not boards_of(link):
            found.setdefault(link.split("#", 1)[0], None)
    return list(found)[:_LINKED_PAGES]


def _careers_links(url: str, text: str) -> list[str]:
    """The page's links to its own site's careers pages, best first."""
    site = _domain(urlparse(url).netloc)
    scored: dict[str, int] = {}
    for anchor in BeautifulSoup(text, "html.parser").find_all("a", href=True):
        try:
            href = urljoin(url, str(anchor["href"])).split("#", 1)[0]
            parsed = urlparse(href)
        except ValueError:
            continue
        if parsed.scheme not in ("http", "https") or _domain(parsed.netloc) != site:
            continue
        if href.rstrip("/") == url.split("#", 1)[0].rstrip("/"):
            continue
        if len(url_segments(parsed.path)) > _CAREERS_DEPTH:
            continue
        words = anchor.get_text(" ", strip=True)
        score = 2 * bool(_CAREERS_LINK.search(words)) + bool(_CAREERS_LINK.search(parsed.path))
        if score:
            scored[href] = max(scored.get(href, 0), score)
    return sorted(scored, key=lambda h: -scored[h])[:_LINKED_PAGES]


def _fetch_page(url: str) -> tuple[str, str] | str:
    """The page's final URL and its HTML, or why it could not be read."""
    try:
        resp = paced_get(url, headers=_HTML_ACCEPT)
    except requests.RequestException as exc:
        return f"{type(exc).__name__}"
    if resp.status_code >= 400:
        return f"HTTP {resp.status_code}"
    if "html" not in resp.headers.get("Content-Type", "html").lower():
        return resp.url, ""
    return resp.url, resp.text


def resolve_board(url: str, company: str = "") -> Resolution:
    """The board a stored URL points at, verified by its reader, or why none.

    `company` is handed to the reader for the one verification pull; a
    format that needs one gets the board's slug when it is empty."""
    url = url.strip()
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if parsed.scheme not in ("http", "https") or "." not in host:
        return Resolution(url, reason=Reason.NOT_A_URL)
    own = format_for_url(url)
    if own is not SHEET_ERA and not _reduced_elsewhere(url, own):
        return _verify_listings_url(url, own, company)
    candidates = boards_of(url)
    if candidates:
        return _first_board(url, candidates, "url", company)
    page = next((p for f in FORMATS if f.board_page is not None and (p := f.board_page(url))), None)
    if page is not None:
        # The answer is for the stored URL, which the report names as old_url.
        return replace(_from_page(page, company), url=url)
    no_board = _reason_from_host(url)
    if no_board is not None:
        return no_board
    return _from_page(url, company)


def _reduced_elsewhere(url: str, own: BoardFormat) -> bool:
    """Whether a URL a reader matches is, by its format's own reduction,
    another listings URL: a filtered search, or a page of the board that
    is not its listings page."""
    boards = own.board_of(url) if own.board_of is not None else ()
    return bool(boards) and all(board.listings_url != url for board in boards)


def _verify_listings_url(url: str, own: BoardFormat, company: str) -> Resolution:
    """Step 0: a URL a reader already matches, pulled as it stands."""
    if own.reader is None:
        return Resolution(url, reason=Reason.NOT_VERIFIED, detail=f"{own.name} has no reader")
    slug = next((b.slug for b in (own.board_of(url) if own.board_of else ())), "")
    return _first_board(url, [(own, Board(url, slug))], "reader", company)


def _reason_from_host(url: str) -> Resolution | None:
    """Why a URL whose host cannot carry an employer's board names none,
    read off the host alone; None for a host worth fetching."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if _listed_domain(host, _SOCIAL):
        return Resolution(url, reason=Reason.SOCIAL)
    if _listed_domain(host, _AGGREGATORS):
        return Resolution(url, reason=Reason.AGGREGATOR, detail=_domain(host))
    if _listed_domain(host, _DOCUMENTS):
        return Resolution(url, reason=Reason.DOCUMENT, detail=_domain(host))
    hosted = _listed_domain(host, _EMPLOYER_HOSTED)
    if hosted:
        return Resolution(url, reason=Reason.PLATFORM_NO_TENANT, detail=_EMPLOYER_HOSTED[hosted])
    unsupported = _listed_domain(host, _UNSUPPORTED_ATS)
    if unsupported:
        return Resolution(url, reason=Reason.UNSUPPORTED, detail=_UNSUPPORTED_ATS[unsupported])
    if _is_platform_site(host):
        login = _LOGIN_PATH.search(f"{parsed.path}?{parsed.query}")
        return Resolution(url, reason=Reason.LOGIN if login else Reason.PLATFORM_NO_TENANT)
    return None


def _from_page(url: str, company: str, *, own_site: bool = True) -> Resolution:
    """Steps 2 and 3: the board an employer's page, or one of its careers
    pages, names, statically and then rendered; else why it names none."""
    fetched = _fetch_page(url)
    if isinstance(fetched, str):
        # A page that refused the plain request may still render.
        found, _ = _from_render(url, url, [], company, own_site)
        return found or Resolution(url, reason=Reason.FETCH_FAILED, detail=fetched)
    final, text = fetched
    found = _board_named_by_page(url, final, text, "page", company, own_site)
    if found is not None:
        return found
    careers = _careers_links(final, text)
    found, linked_texts = _from_linked_pages(url, _tenant_links(text) + careers, company, own_site)
    if found is not None:
        return found
    found, rendered_texts = _from_render(url, final, careers, company, own_site)
    if found is not None:
        return found
    return _reason_from_page(url, final, [text, *linked_texts, *rendered_texts])


def _from_linked_pages(
    url: str, links: list[str], company: str, own_site: bool
) -> tuple[Resolution | None, list[str]]:
    """Step 2's one level of links: the board the first linked page that
    names one names; and the texts of the pages read, for naming an ATS
    with no reader."""
    texts: list[str] = []
    for link in links:
        linked = _fetch_page(link)
        if isinstance(linked, str):
            continue
        landed, text = linked
        # A link that lands on a platform's own site (a bare ats.rippling.com
        # redirects to Rippling's marketing pages, which link Rippling's own
        # boards: citrine.io, 2026-11-28) names no board of this employer's.
        if _is_platform_site(urlparse(landed).netloc) and not boards_of(landed):
            continue
        texts.append(text)
        found = _board_named_by_page(url, landed, text, "linked page", company, own_site)
        if found is not None:
            return found, texts
    return None, texts


def _from_render(
    url: str, page: str, links: list[str], company: str, own_site: bool
) -> tuple[Resolution | None, list[str]]:
    """Step 3: the board the rendered page, or its best careers link
    rendered, names; and the rendered texts, for naming an ATS with no
    reader. A request the page made is read as one more URL in it."""
    found, text, shown_links = _render_and_find(url, page, "rendered page", company, own_site)
    texts = [text] if text is not None else []
    if found is not None:
        return found, texts
    linked = next(
        (link for link in shown_links + links if link.rstrip("/") != page.rstrip("/")), None
    )
    if linked:
        found, text, _ = _render_and_find(url, linked, "rendered linked page", company, own_site)
        texts += [text] if text is not None else []
    return found, texts


def _render_and_find(
    url: str, target: str, via: str, company: str, own_site: bool
) -> tuple[Resolution | None, str | None, list[str]]:
    """One render of `target`: the board it names, the rendered text (its
    DOM and every request it made), and its careers links. A render that
    failed has no text and no links."""
    shown = rendered.render(target)
    if isinstance(shown, str):
        logger.info(f"{target}: {shown}")
        return None, None, []
    text = "\n".join((shown.html, *shown.requests))
    found = _board_named_by_page(url, shown.url, text, via, company, own_site)
    return found, text, _careers_links(shown.url, shown.html)


def _reason_from_page(url: str, final: str, texts: list[str]) -> Resolution:
    """Why a page that names no board names none, from what it and the
    pages it led to showed, and where it landed."""
    unsupported = next((name for t in texts if (name := _unsupported_on_page(t))), None)
    if unsupported:
        return Resolution(url, reason=Reason.UNSUPPORTED, detail=unsupported)
    landed = urlparse(final)
    if _LOGIN_PATH.search(f"{landed.path}?{landed.query}"):
        return Resolution(url, reason=Reason.LOGIN, detail=final)
    if _listed_domain(landed.netloc, _PLATFORM_DOMAINS):
        return Resolution(url, reason=Reason.PLATFORM_NO_TENANT, detail=final)
    return Resolution(url, reason=Reason.NO_ATS, detail=final)


def _board_named_by_page(
    url: str, page_url: str, text: str, via: str, company: str, own_site: bool
) -> Resolution | None:
    """The board one fetched page names, or None when it names none. A page
    naming more than `_BOARDS_PER_PAGE` boards is a list of employers and
    resolves to `Reason.SEVERAL` without a pull."""
    candidates = boards_of(page_url) or _boards_on_page(page_url, text)
    if not own_site:
        candidates = [c for c in candidates if c[0].employer_site is None]
    if _distinct_boards(candidates) > _BOARDS_PER_PAGE:
        listed = ", ".join(board.listings_url for _, board in candidates)
        return Resolution(url, via=via, reason=Reason.SEVERAL, detail=listed[:_DETAIL_CHARS])
    if not candidates:
        return None
    return _first_board(url, candidates, via, company, own_site=own_site)


def _first_board(
    url: str,
    candidates: list[tuple[BoardFormat, Board]],
    via: str,
    company: str,
    *,
    own_site: bool = True,
) -> Resolution:
    """The first candidate whose reader pulls it. A listing site's company
    page defers to the company's own board when `own_site` holds; the
    company's site is resolved with it off, so a site linking back to its
    listing page does not loop."""
    rejected: list[str] = []
    for board_format, board in candidates:
        if own_site and board_format.employer_site is not None:
            found = _from_employer_site(url, board_format, board, company)
            if found is not None:
                return found
        verified = _verify(board_format, board, company)
        if isinstance(verified, Resolution):
            return replace(verified, url=url, via=via, rejected=tuple(rejected))
        rejected.append(verified)
    return Resolution(
        url, via=via, reason=Reason.NOT_VERIFIED, detail=rejected[0], rejected=tuple(rejected)
    )


def _from_employer_site(
    url: str, board_format: BoardFormat, board: Board, company: str
) -> Resolution | None:
    """The company's own board, found through the website its listing-site
    page names, or None when the page names no site or the site no board."""
    assert board_format.employer_site is not None
    fetched = _fetch_page(board.listings_url)
    if isinstance(fetched, str):
        return None
    site = board_format.employer_site(*fetched)
    if not site:
        return None
    found = _from_page(site, company, own_site=False)
    if found.listings_url is None:
        return None
    return replace(found, url=url, via="company site")


def _verify(board_format: BoardFormat, board: Board, company: str) -> Resolution | str:
    """The board's reader run once, to at most `_VERIFY_REQUESTS` requests:
    the board as it verified (its `url` and `via` left for the caller), or
    the failure."""
    assert board_format.reader is not None
    partial = False
    try:
        with client.on_request(_request_budget(_VERIFY_REQUESTS)):
            postings: list[JobPosting] = board_format.reader(
                board.listings_url, company or board.slug
            )
    except PartialPull as pulled:
        if not pulled.postings:
            return f"{board.listings_url}: a partial pull that read no posting"
        postings, partial = pulled.postings, True
    except _BudgetSpent:
        return Resolution(
            url="",
            listings_url=board.listings_url,
            format=board_format.name,
            slug=board.slug,
            partial=True,
            detail=f"verified by its first {_VERIFY_REQUESTS} requests; not read to the end",
        )
    except Exception as exc:
        return f"{board.listings_url}: {type(exc).__name__}: {exc}"[:_DETAIL_CHARS]
    return Resolution(
        url="",
        listings_url=board.listings_url,
        format=board_format.name,
        slug=board.slug,
        postings=len(postings),
        partial=partial,
        titles=tuple(p.title for p in postings[:_SAMPLE_TITLES]),
    )


class _BudgetSpent(Exception):
    """A verification pull made its `_VERIFY_REQUESTS` requests, all parsed."""


def _request_budget(limit: int) -> Callable[[str], None]:
    """A request watcher that raises `_BudgetSpent` on the first distinct
    request past `limit`."""
    asked: set[str] = set()

    def watch(request: str) -> None:
        asked.add(request)
        if len(asked) > limit:
            raise _BudgetSpent

    return watch


def resolve_many(
    rows: Iterable[tuple[str, str]],
    *,
    workers: int = _SURVEY_WORKERS,
    pace: float = _SURVEY_PACE,
    renders: int | None = None,
) -> list[tuple[str, Resolution]]:
    """Resolve (name, url) rows concurrently, one host's requests `pace`
    seconds apart.

    Rows are grouped by the registrable domain of their URL and each group
    runs in one thread, so the platform a hundred rows share (every BambooHR
    tenant) is read one row at a time. A floor of `pace` on every host
    (`client.set_pace`) spaces the requests the groups make to a reader's
    shared host. At most `renders` browsers run at once across the groups
    (`rendered.set_renders`). Results keep the input order.
    """
    rows = list(rows)
    client.set_pace({}, default=pace)
    if renders is not None:
        rendered.set_renders(renders)
    groups: dict[str, list[int]] = defaultdict(list)
    for i, (_, url) in enumerate(rows):
        groups[_domain(urlparse(url.strip()).netloc) or url].append(i)
    results: list[Resolution | None] = [None] * len(rows)
    done = Counter[str]()
    lock = threading.Lock()

    def run(indexes: list[int]) -> None:
        for i in indexes:
            name, url = rows[i]
            try:
                results[i] = resolve_board(url, name)
            except Exception as exc:
                logger.exception(f"resolving {url} failed")
                results[i] = Resolution(url, reason=Reason.FETCH_FAILED, detail=repr(exc))
            with lock:
                done["rows"] += 1
                if done["rows"] % 100 == 0:
                    logger.info(f"resolved {done['rows']} of {len(rows)} rows")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        # Largest groups first, so the longest sequence starts at once.
        list(pool.map(run, sorted(groups.values(), key=len, reverse=True)))
    return [(rows[i][0], r) for i, r in enumerate(results) if r is not None]


def report_row(name: str, label: str, resolution: Resolution) -> dict:
    """One row of the JSON report."""
    changed = resolution.listings_url is not None and resolution.listings_url != resolution.url
    status = "resolved" if changed else "unchanged" if resolution.listings_url else "unresolved"
    return {
        "name": name,
        "label": label,
        "old_url": resolution.url,
        "status": status,
        "new_url": resolution.listings_url,
        "format": resolution.format,
        "slug": resolution.slug,
        "postings": resolution.postings,
        "partial": resolution.partial,
        "sample_titles": list(resolution.titles),
        "via": resolution.via,
        "reason": resolution.reason,
        "detail": resolution.detail,
        "rejected": list(resolution.rejected),
    }


def _read_rows(path: str) -> list[tuple[str, str, str]]:
    with open(path, newline="") as handle:
        rows = [r for r in csv.reader(handle) if len(r) >= 2]
    if rows and not rows[0][1].strip().lower().startswith(("http", "unresolved")):
        rows = rows[1:]
    return [(r[0], r[1], r[2] if len(r) > 2 else "") for r in rows]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--csv", required=True, help="rows of name, url[, label]")
    parser.add_argument("--out", required=True, help="the JSON report to write")
    parser.add_argument("--workers", type=int, default=_SURVEY_WORKERS)
    parser.add_argument("--pace", type=float, default=_SURVEY_PACE, help="seconds per host")
    parser.add_argument("--renders", type=int, default=None, help="browsers at once")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    rows = _read_rows(args.csv)
    labels = {i: label for i, (_, _, label) in enumerate(rows)}
    resolved = resolve_many(
        [(n, u) for n, u, _ in rows], workers=args.workers, pace=args.pace, renders=args.renders
    )
    report = [report_row(name, labels[i], r) for i, (name, r) in enumerate(resolved)]
    with open(args.out, "w") as handle:
        json.dump(report, handle, indent=1)
    statuses = Counter(row["status"] for row in report)
    formats = Counter(row["format"] for row in report if row["status"] == "resolved")
    reasons = Counter(row["reason"] for row in report if row["status"] == "unresolved")
    print(json.dumps({"status": statuses, "resolved": formats, "unresolved": reasons}, indent=1))


if __name__ == "__main__":
    main()
