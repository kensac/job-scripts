"""Fetch listings from the Paycor Recruiting (Newton) board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    paced_get,
    parse_board_xml,
    posting_from_listing,
    query_value,
)
from core.fetching.posting import JobPosting

PAYCOR_HOST = "recruitingbypaycor.com"
# The careers site's Atom feed of every open posting, keyed by the client id
# every page of the site names in `clientId`.
PAYCOR_FEED = "/career/CareerAtomFeed.action"
# Newton's older host redirects each career page to the same path here
# (2026-11-28).
_PAYCOR_HOSTS = (PAYCOR_HOST, "newton.newtonsoftware.com")
# A client id: 32 hex digits.
_PAYCOR_CLIENT = re.compile(r"[0-9a-f]{32}")
_ATOM = "{http://www.w3.org/2005/Atom}"
_NEWTON = "{http://www.newtonsoftware.com}"


def paycor_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the client any Paycor Recruiting page names in its
    `clientId`: the careers home, a posting, the apply form, an iframe."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in _PAYCOR_HOSTS:
        return ()
    client = query_value(parsed.query, "clientId").lower()
    if not _PAYCOR_CLIENT.fullmatch(client):
        return ()
    return (Board(f"https://{PAYCOR_HOST}{PAYCOR_FEED}?clientId={client}", client),)


def read_paycor(url: str, company: str) -> list[JobPosting]:
    """GET https://recruitingbypaycor.com/career/CareerAtomFeed.action?clientId={client}

    One Atom document of every posting the careers page lists, each with its
    whole text, place and dates, unpaged and with no count; it held Mobile
    Video Guard's careers page one for one (2) on 2026-11-28. A client id no
    client has answers 404. The feed's `generator` names the client, but as
    the client spells its account, so the source names the company.
    """
    resp = paced_get(url, headers={"Accept": "application/atom+xml"})
    resp.raise_for_status()
    root = parse_board_xml(resp.content)
    if root.tag != f"{_ATOM}feed":
        raise ValueError(f"not an Atom feed: {resp.content[:200]!r}")
    out: list[JobPosting] = []
    for entry in root.iterfind(f"{_ATOM}entry"):
        title = entry.findtext(f"{_ATOM}title")
        link = entry.find(f"{_ATOM}link")
        fields = {
            child.tag.removeprefix(_NEWTON): (child.text or "").strip()
            for child in entry
            if child.tag.startswith(_NEWTON)
        }
        place = ", ".join(fields[k] for k in ("location", "state", "country") if fields.get(k))
        remote = fields.get("remotetype", "")
        places = [place, *([remote] if remote.lower() == "remote" else [])]
        p = posting_from_listing(
            company,
            title,
            places,
            link.get("href") if link is not None else None,
            iso_posted_timestamp(entry.findtext(f"{_ATOM}published")),
            raw={
                "id": entry.findtext(f"{_ATOM}id"),
                "updated": entry.findtext(f"{_ATOM}updated"),
                "category": [c.get("term") for c in entry.iterfind(f"{_ATOM}category")],
                **fields,
            },
            description=join_posting_sections(
                title,
                "; ".join(x for x in places if x),
                clean_html(entry.findtext(f"{_ATOM}summary") or ""),
            ),
        )
        if p:
            out.append(p)
    return out
