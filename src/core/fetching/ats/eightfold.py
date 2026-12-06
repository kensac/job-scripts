"""Resolve Eightfold detail on Eightfold's own host, or on a tenant's host
beside a source that vouches for it."""

from __future__ import annotations

import datetime
import re
from dataclasses import replace
from urllib.parse import urlparse

from core.fetching.ats.common import (
    UNSUPPORTED,
    AtsResolver,
    AtsResult,
    clean_html,
    join_posting_sections,
)
from core.fetching.hosts import EIGHTFOLD_PCSX, EIGHTFOLD_V2


class Eightfold(AtsResolver):
    """An Eightfold posting, read from its tenant's detail endpoint.

    The posting page is a shell. On 2026-10-05 the static tier returned
    139,000 to 163,000 characters for eight Lockheed and Northrop postings,
    the title and the site's theme JSON, and not one 50-character run of the
    description; the gate passed all eight. A removed posting's page is the
    same shell. The detail endpoint carries the text and answers 404 for a
    posting it no longer has.

    A tenant posts on its own domain (jobs.northropgrumman.com), so a posting
    URL there does not say it is Eightfold's, and a guessed endpoint on a host
    that is not would answer 404 and read as a closure. On such a host this
    answers only beside the listings URL of a source on the same host
    (resolve's listings_url). A posting on <tenant>.eightfold.ai is on
    Eightfold's own host, which the URL does prove: an aggregator links PayPal
    and Micron postings there with no source on the host, and their pages
    were stored as the shell (218 postings on 2026-12-01). Their older
    generation's endpoint answered both tenants' postings, where the newer
    one answered PayPal's and 404 for Micron's, a position the older one
    holds, so the older one is read; it answered the first ten positions
    each tenant listed, 20 of 20. The marker's slash keeps eightfold.ai out of the mail domains,
    which inherit resolver markers.
    """

    name = "eightfold"
    markers = ("eightfold.ai/careers/job/",)
    _JOB = re.compile(r"^/careers/job/(\d+)/?$")

    def matches(self, url: str) -> bool:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return (
            parsed.scheme == "https"
            and host.endswith(".eightfold.ai")
            and self._JOB.match(parsed.path) is not None
        )

    def serves_shell(self, url: str) -> bool:
        """Whether url is a posting page on Eightfold's own host, which a
        fetch without a browser reads as the shell, in any of its forms. A
        tenant's listing also links /careers/job/private?pid=<id>, which no
        detail endpoint here reads: Estee Lauder's linked 16 postings so, and
        13 of their pages were stored as the shell (2026-11-19)."""
        parsed = urlparse(url)
        return (parsed.hostname or "").lower().endswith(".eightfold.ai") and (
            parsed.path.startswith("/careers/job/")
        )

    def fetch(self, url: str) -> AtsResult:
        """A posting on Eightfold's own host, read from it."""
        if not self.matches(url):
            return UNSUPPORTED
        parsed = urlparse(url)
        match = self._JOB.match(parsed.path)
        assert match is not None
        return self._read(f"https://{parsed.hostname}", match.group(1), pcsx=False)

    def fetch_listed(self, url: str, listings_url: str) -> AtsResult | None:
        """The posting's text, or None when listings_url is not an Eightfold
        listing on the posting's own host."""
        posting, listing = urlparse(url), urlparse(listings_url)
        match = self._JOB.match(posting.path)
        generation = listing.path.rstrip("/")
        if (
            not match
            or posting.netloc.lower() != listing.netloc.lower()
            or generation not in (EIGHTFOLD_PCSX, EIGHTFOLD_V2)
        ):
            return None
        return self._read(
            f"https://{listing.netloc}", match.group(1), pcsx=generation == EIGHTFOLD_PCSX
        )

    def _read(self, origin: str, job_id: str, *, pcsx: bool) -> AtsResult:
        """The position's text from one generation's detail endpoint."""
        resp = self.get(
            f"{origin}/api/pcsx/position_details?position_id={job_id}"
            if pcsx
            else f"{origin}{EIGHTFOLD_V2}/{job_id}"
        )
        early = self.from_response(resp)
        if early is not None:
            return early
        assert resp is not None
        body = resp.json()
        data = (body.get("data") or {}) if pcsx else body
        text = data.get("jobDescription") if pcsx else data.get("job_description")
        result = self.result(
            join_posting_sections(
                data.get("name"),
                "; ".join(data.get("locations") or []),
                clean_html(text or ""),
            )
            if text
            else None
        )
        ts = data.get("postedTs") if pcsx else data.get("t_create")
        posted = datetime.datetime.fromtimestamp(int(ts), datetime.UTC).date() if ts else None
        return replace(result, posted=posted)


EIGHTFOLD = Eightfold()
