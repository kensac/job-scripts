"""What every board reader shares: paced requests, posting construction,
the `Board` the resolver hooks return, and `PartialPull`.

A reader makes every request through `paced_get` / `paced_post` (or their
`_stdlib` twins, for a host whose Cloudflare refuses `requests`), so each one
waits out its host's pace, and builds each posting with
`posting_from_listing`, so every format's rows reach ingest in one shape.
"""

from __future__ import annotations

import datetime
import io
import json as _json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from typing import Any, NamedTuple
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import ftfy
import requests

from core.fetching.client import pace
from core.fetching.client import session as _session
from core.fetching.client import stdlib_session as _stdlib_session
from core.fetching.posting import JobPosting
from core.fetching.urls import normalize_url


def _request(url: str, kwargs: dict[str, Any]) -> str:
    """What makes this request this one: the url with its query parameters
    and body. A pager that asks the same page again names the same request,
    which is how a pull's progress tells advancing from looping."""
    parts = [url]
    for key in ("params", "json", "data"):
        if kwargs.get(key) is not None:
            parts.append(f"{key}={_json.dumps(kwargs[key], sort_keys=True, default=str)}")
    return " ".join(parts)


# Every request in a pull waits out its host floor, including paginated calls.
def paced_get(url: str, **kwargs: Any) -> requests.Response:
    """GET through the shared session after the host's pace."""
    pace(url, _request(url, kwargs))
    return _session.get(url, **kwargs)


def paced_post(url: str, **kwargs: Any) -> requests.Response:
    """POST through the shared session after the host's pace."""
    pace(url, _request(url, kwargs))
    return _session.post(url, **kwargs)


def paced_post_stdlib(url: str, **kwargs: Any) -> requests.Response:
    """POST through the urllib-backed session (`client.stdlib_session`)
    after the host's pace."""
    pace(url, _request(url, kwargs))
    return _stdlib_session.post(url, **kwargs)


def paced_get_stdlib(url: str, **kwargs: Any) -> requests.Response:
    """GET through the urllib-backed session (`client.stdlib_session`)
    after the host's pace."""
    pace(url, _request(url, kwargs))
    return _stdlib_session.get(url, **kwargs)


# The listing fields that are the posting's text, or bulk that duplicates it.
# They go into JobPosting.description (as text) rather than into raw.
_TEXT_FIELDS = frozenset(
    {
        "content",
        "content_plain",
        "description",
        "descriptionPlain",
        "descriptionHtml",
        "descriptionBody",
        "descriptionBodyPlain",
        "lists",
        "additional",
        "additionalPlain",
        "opening",
        "openingPlain",
    }
)


def posting_from_listing(
    company: str,
    title: str | None,
    locations: list,
    url: str | None,
    posted: int,
    raw: dict | None = None,
    description: str = "",
) -> JobPosting | None:
    """One listing row as a `JobPosting`, or None for a row with no title or
    no URL. Text is repaired (ftfy) and trimmed, the URL normalized, and the
    text fields kept out of `raw` (`_TEXT_FIELDS`)."""
    if not title or not url:
        return None
    return JobPosting(
        company=ftfy.fix_text(company).strip(),
        locations=[ftfy.fix_text(str(x)).strip() for x in locations if x and str(x).strip()],
        title=ftfy.fix_text(title).strip(),
        url=normalize_url(url),
        terms=[],
        active=True,
        date_posted=posted,
        raw_url=url,
        description=description.replace("\x00", ""),
        raw=_no_nul({k: v for k, v in (raw or {}).items() if k not in _TEXT_FIELDS}),
    )


def _no_nul(value: Any) -> Any:
    """jsonb refuses \u0000 anywhere in a document; an Oracle requisition
    carried one on 2026-09-05 and every pull of that board failed whole."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {k: _no_nul(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_no_nul(v) for v in value]
    return value


def with_query_parameters(url: str, **params: str) -> str:
    """The listings URL with these query parameters added, existing ones kept."""
    parsed = urlparse(url)
    query = {k: v[0] for k, v in parse_qs(parsed.query).items()} | params
    return urlunparse(parsed._replace(query=urlencode(query)))


class Board(NamedTuple):
    """A board a reader can pull: its listings URL and the tenant it names.

    Each format's canonicaliser returns these for a page on the format's own
    host (`BoardFormat.board_of`), so a careers page, a posting or an embed
    script reduces to the one URL the format's matcher accepts. The slug is
    the tenant as the URL spells it: a subdomain, a board token, a client key.
    """

    listings_url: str
    slug: str


def url_segments(path: str) -> list[str]:
    """The non-empty segments of a URL path."""
    return [segment for segment in path.split("/") if segment]


def query_value(query: str, name: str) -> str:
    """The first value of one query parameter, its name read without case.
    An embed copied out of HTML can carry its query joined by `&amp;`."""
    for key, values in parse_qs(query.replace("&amp;", "&")).items():
        if key.lower() == name.lower() and values:
            return values[0]
    return ""


def tenant_label(host: str, domain: str, reserved: frozenset[str]) -> str | None:
    """The tenant a platform host names, `acme` of acme.breezy.hr: the one
    label left of the platform's domain, unless the platform keeps it for
    itself (www, api, app)."""
    tenant = host.lower().removesuffix(f".{domain}")
    if tenant == host.lower() or "." in tenant or not tenant or tenant in reserved:
        return None
    return tenant


# The host labels every tenant-per-subdomain platform here keeps for its own
# site rather than a customer's: its marketing site, its API and its app.
PLATFORM_LABELS = frozenset({"www", "api", "app"})


class PartialPull(Exception):
    """A pull that could not prove it saw every open posting.

    Ingest admits what it holds and retires nothing by absence, because a
    posting outside what was seen is not evidence of a closure. Closures on
    such a board come from re-verification instead."""

    def __init__(self, postings: list[JobPosting]):
        super().__init__(f"{len(postings)} postings from an incomplete pull")
        self.postings = postings


# How a pull the platform answered "no such board" begins its error, which is
# all a failed task keeps of it (tasks.error).
BOARD_NOT_FOUND = "board not found"


class BoardNotFound(requests.HTTPError):
    """The platform answered that the board the listings URL names does not
    exist: the company unpublished it, renamed its token, or left.

    Still a failed pull, and one that counts toward switching the board off,
    because on Greenhouse the answer is often not final: cleargov answered
    404 on three daily pulls and has pulled fine since (2026-11-06 to 11-12),
    shein on four over six days and came back, and two boards switched off
    on it in September pulled fine when switched back on on 2026-11-29. What
    it is not is the format failing, and `api.health.boards` does not read it
    as one while the format still answers for other boards."""

    def __init__(self, response: requests.Response, answer: str | None = None):
        """`answer` says how the platform said so where the status does not
        (a redirect away from the board); by default, the URL and status."""
        super().__init__(
            f"{BOARD_NOT_FOUND}: {answer or f'{response.url} answered {response.status_code}'}",
            response=response,
        )


def raise_for_board(resp: requests.Response) -> None:
    """`raise_for_status` for a reader whose platform answers 404 for a board
    that does not exist and 200 for one with no openings, so its 404 is
    `BoardNotFound`."""
    if resp.status_code == 404:
        raise BoardNotFound(resp)
    resp.raise_for_status()


def iso_posted_timestamp(value: str | None) -> int:
    """An ISO 8601 posting time as epoch seconds; 0 when the row has none."""
    if not value:
        return 0
    return int(datetime.datetime.fromisoformat(value).timestamp())


def location_label(loc: dict) -> str:
    """City, region, country as the ATS spells them, skipping what is unset."""
    return ", ".join(str(loc[k]) for k in ("city", "region", "country") if loc.get(k))


_ROOT_TAG = re.compile(rb"<[A-Za-z]")


def parse_board_xml(raw: bytes) -> ET.Element:
    """Parse a document a board serves, refusing one that declares a DOCTYPE.

    ElementTree expands internal entities, so a DOCTYPE is how a billion-laughs
    document hangs a worker. Neither the sitemap nor the feed declares one (six
    boards, 2026-10-05). A DOCTYPE can only stand before the root element, so
    the prolog is all that needs reading; the same rule as the mail importer's.
    """
    _refuse_doctype(raw)
    return ET.fromstring(_drop_unusable_references(raw))  # noqa: S314 - DOCTYPE refused above


def iter_board_xml(raw: bytes, root: str, item: str) -> Iterator[ET.Element]:
    """Each `item` element directly under a document root named `root`, by
    the same rules as `parse_board_xml`, without building the whole tree.

    An item is yielded once it is complete and emptied once the caller asks
    for the next, so a feed of thousands of postings with their text holds
    one posting's elements at a time beside its bytes. A root of any other
    name is not the feed asked for and raises `ValueError` before any item;
    a document that never closes raises `ParseError` after the last.
    """
    _refuse_doctype(raw)
    events = ET.iterparse(  # noqa: S314 - DOCTYPE refused above
        io.BytesIO(_drop_unusable_references(raw)), events=("start", "end")
    )
    depth = 0
    for event, element in events:
        if event == "start":
            if depth == 0 and element.tag != root:
                raise ValueError(f"not a <{root}> document: <{element.tag}>")
            depth += 1
            continue
        depth -= 1
        if depth == 1 and element.tag == item:
            yield element
            element.clear()


def _refuse_doctype(raw: bytes) -> None:
    root = _ROOT_TAG.search(raw)
    if b"<!DOCTYPE" in raw[: root.start() if root else len(raw)].upper():
        raise ValueError("refusing an XML document with a DOCTYPE")


# A character reference to a code point XML 1.0 has no character for: the C0
# controls but tab, newline and carriage return, a surrogate, U+FFFE and
# U+FFFF. A posting's text pasted from a document can carry one, and the
# parser refuses the whole feed for it: Nutanix's Jobvite feed of 7 MB failed
# four pulls on 2026-12-07 and 08 on one `&#x2;` inside "Pre&#x2;sales".
_CHARACTER_REFERENCE = re.compile(rb"&#(?:x([0-9A-Fa-f]+)|([0-9]+));")


def _xml_character(code: int) -> bool:
    return (
        code in (0x9, 0xA, 0xD)
        or 0x20 <= code <= 0xD7FF
        or 0xE000 <= code <= 0xFFFD
        or 0x10000 <= code <= 0x10FFFF
    )


def _drop_unusable_references(raw: bytes) -> bytes:
    """`raw` without the character references no XML character answers to,
    which stand for nothing a reader keeps; every other byte unchanged."""

    def keep(found: re.Match[bytes]) -> bytes:
        hexadecimal, decimal = found.groups()
        code = int(hexadecimal, 16) if hexadecimal else int(decimal)
        return found.group() if _xml_character(code) else b""

    return _CHARACTER_REFERENCE.sub(keep, raw)
