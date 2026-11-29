"""Fetch listings from the TalentLyft board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

TALENTLYFT_DOMAIN = "talentlyft.com"
# TalentLyft's own labels beside the common ones: its CDN and help centre.
_TALENTLYFT_OWN = PLATFORM_LABELS | {"cdn", "help"}
# The career site hands its script the layout of its jobs section in
# `window.initialData`, a script object literal, not JSON.
_TALENTLYFT_SETTING = r"\b{name}:\s*'([^']*)'"
# The list call the career site's script (dynamicLoader.js) makes; it
# answers an HTML fragment of posting cards.
_TALENTLYFT_LIST = "/JobList"
# The page asks 12 at a time; 100 answered both of Parcil Safety's postings
# in one fragment, and a page past the end answers "No open positions
# available" with no card (2026-11-28). The walk stops at a page with no
# card, so a server cap below the size cannot end it early.
_TALENTLYFT_PAGE = 100


def talentlyft_board_of(url: str) -> tuple[Board, ...]:
    """The career site of the TalentLyft tenant host a page is served from."""
    host = urlparse(url).netloc.lower()
    tenant = tenant_label(host, TALENTLYFT_DOMAIN, _TALENTLYFT_OWN)
    if tenant is None:
        return ()
    return (Board(f"https://{host}/", tenant),)


def _talentlyft_setting(page: str, name: str) -> str:
    found = re.search(_TALENTLYFT_SETTING.format(name=name), page)
    if not found:
        raise ValueError(f"no {name} on the TalentLyft career site")
    return found.group(1)


def read_talentlyft(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.talentlyft.com/JobList?layoutId=&themeId=&language=&subdomain=&page=&pageSize=

    The career site names its jobs section's layout and theme, and the list
    call answers that section's cards, a page at a time, with no count:
    each card is a link carrying `data-job-id`, its title in a heading and
    its place in a paragraph. A pull is complete when it reads to a page
    with no card, with no card seen twice. Cards carry no text or date; the
    posting page has them. A host no tenant has answers 404. Cards name no
    employer.
    """
    host = urlparse(url).netloc
    resp = paced_get(f"https://{host}/", headers={"Accept": "text/html"})
    resp.raise_for_status()
    page = resp.text
    params = {
        "layoutId": _talentlyft_setting(page, "layoutId"),
        "websiteUrl": f"https://{host}",
        "themeId": _talentlyft_setting(page, "themeId"),
        "language": _talentlyft_setting(page, "language"),
        "subdomain": _talentlyft_setting(page, "subdomain"),
        "pageSize": str(_TALENTLYFT_PAGE),
        "contains": "",
    }
    cards: dict[str, tuple[str, str, str]] = {}
    number = 1
    while True:
        resp = paced_get(
            f"https://{host}{_TALENTLYFT_LIST}",
            params={**params, "page": str(number)},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        resp.raise_for_status()
        found = _talentlyft_cards(resp.text)
        if not found:
            break
        if found.keys() & cards.keys():
            raise PartialPull(_postings(cards, company))
        cards.update(found)
        number += 1
    return _postings(cards, company)


def _talentlyft_cards(fragment: str) -> dict[str, tuple[str, str, str]]:
    """Each card's job id, link, title and place. A card without a title is
    a theme this reader cannot read, and fails the pull rather than drop the
    posting."""
    cards: dict[str, tuple[str, str, str]] = {}
    for card in BeautifulSoup(fragment, "html.parser").find_all("a", attrs={"data-job-id": True}):
        heading = card.find(re.compile(r"h[1-6]"))
        if heading is None or not card.get("href"):
            raise ValueError(f"a TalentLyft card this reader cannot read: {str(card)[:200]}")
        place = card.find("p")
        cards[str(card["data-job-id"])] = (
            str(card["href"]),
            heading.get_text(" ", strip=True),
            place.get_text(" ", strip=True) if place else "",
        )
    return cards


def _postings(cards: dict[str, tuple[str, str, str]], company: str) -> list[JobPosting]:
    out: list[JobPosting] = []
    for job_id, (link, title, place) in cards.items():
        p = posting_from_listing(company, title, [place], link, 0, raw={"id": job_id})
        if p:
            out.append(p)
    return out
