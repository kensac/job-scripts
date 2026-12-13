"""What every resolver shares: the result it answers with, the request it
sends, and the helpers each vendor's posting text is assembled from."""

from __future__ import annotations

import datetime
import enum
import html
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlparse

import ftfy
import requests
from bs4 import BeautifulSoup

from core.fetching.client import session as _session

logger = logging.getLogger(__name__)


class Status(enum.Enum):
    OK = "ok"
    GONE = "gone"
    UNSUPPORTED = "unsupported"
    ERROR = "error"
    # The board answered 429: too many from this address. Not an error to
    # fall back from, since the browser would hit the same host.
    REFUSED = "refused"


@dataclass(frozen=True)
class AtsResult:
    status: Status
    text: str | None = None
    source: str | None = None
    # The day the board says the posting went up, when the API states one.
    # Workday's list endpoint says only "Posted 30+ Days Ago" past its window,
    # but the posting's own JSON carries the start date, so 1,154 undated rows
    # on 2026-09-04 could be dated from the fetch they were about to get.
    posted: datetime.date | None = None

    @property
    def ok(self) -> bool:
        return self.status is Status.OK


UNSUPPORTED = AtsResult(Status.UNSUPPORTED)


def source_posting_url(url: str, listings_url: str | None) -> str:
    """An embedded posting's catalog source supplies its board identity.

    A hostname guess cannot prove a closure: a wrong board and a removed
    posting both return 404. Only use the configured Greenhouse API source.
    Keep the original URL as the storage key and browser fallback.
    """
    posting = urlparse(url)
    job_id = (parse_qs(posting.query).get("gh_jid") or [None])[0]
    listing = urlparse(listings_url or "")
    board = re.fullmatch(r"/v1/boards/([A-Za-z0-9_-]+)/jobs/?", listing.path)
    if (
        job_id
        and job_id.isascii()
        and job_id.isdecimal()
        and listing.hostname == "boards-api.greenhouse.io"
        and board
    ):
        return f"https://boards.greenhouse.io/{board.group(1)}/jobs/{job_id}"
    return url


def clean_html(raw: str) -> str:
    text = BeautifulSoup(html.unescape(raw or ""), "html.parser").get_text("\n")
    return ftfy.fix_text(re.sub(r"\n{3,}", "\n\n", text)).strip()


def parse_posted_date(text: str | None) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


def join_posting_sections(*parts: str | None) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip()).strip()


class AtsResolver(ABC):
    name: ClassVar[str]
    markers: ClassVar[tuple[str, ...]]

    def matches(self, url: str) -> bool:
        return any(m in url for m in self.markers)

    @abstractmethod
    def fetch(self, url: str) -> AtsResult: ...

    def canonical(self, url: str) -> str | None:
        """Collapse URL variants of one posting onto a single clickable URL."""
        return None

    def get(self, url: str, **kwargs: Any) -> requests.Response | None:
        return self._send(_session.get, url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> requests.Response | None:
        return self._send(_session.post, url, **kwargs)

    def _send(
        self, send: Callable[..., requests.Response], url: str, **kwargs: Any
    ) -> requests.Response | None:
        """The answer, or None when there was none to read: a resolver
        reads None as ERROR, never as the posting's closure."""
        try:
            return send(url, **kwargs)
        except requests.RequestException as exc:
            logger.debug(f"[{self.name}] request failed {url}: {exc}")
            return None

    def result(self, text: str | None) -> AtsResult:
        if text:
            return AtsResult(Status.OK, text, self.name)
        return AtsResult(Status.ERROR, source=self.name)

    def from_response(self, resp: requests.Response | None) -> AtsResult | None:
        if resp is None:
            return AtsResult(Status.ERROR, source=self.name)
        if resp.status_code in (404, 410):
            return AtsResult(Status.GONE, source=self.name)
        if resp.status_code == 429:
            return AtsResult(Status.REFUSED, source=self.name)
        if resp.status_code != 200:
            return AtsResult(Status.ERROR, source=self.name)
        return None
