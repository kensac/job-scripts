"""Resolve Recruiterflow posting detail and availability."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.ats.common import UNSUPPORTED, AtsResolver, AtsResult
from core.fetching.ats.icims import json_ld_posting


class Recruiterflow(AtsResolver):
    """A Recruiterflow posting, read from the JSON-LD its page carries.

    The page is a script shell: its rendered text is 114 characters of
    chrome, which the static fetch rejects, while its schema.org JobPosting
    holds the title, place, date and whole text (Nile's job 170, 2026-12-14).
    A job the board does not have answers 404.
    """

    name = "recruiterflow"
    # The slash keeps the marker out of the mail domains, which inherit
    # resolver markers: recruiterflow.com also mails its own marketing.
    markers = ("recruiterflow.com/",)
    _JOB = re.compile(r"^/([A-Za-z0-9_-]+)/jobs/(\d+)/?$")
    _LD = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S)

    def canonical(self, url: str) -> str | None:
        match = self._job(url)
        return (
            f"https://recruiterflow.com/{match.group(1)}/jobs/{match.group(2)}" if match else None
        )

    def fetch(self, url: str) -> AtsResult:
        canonical = self.canonical(url)
        if not canonical:
            return UNSUPPORTED
        resp = self.get(canonical)
        early = self.from_response(resp)
        if early is not None:
            return early
        assert resp is not None
        return json_ld_posting(self, self._LD.findall(resp.text))

    def _job(self, url: str) -> re.Match[str] | None:
        parsed = urlparse(url)
        if parsed.netloc.lower() not in ("recruiterflow.com", "www.recruiterflow.com"):
            return None
        return self._JOB.match(parsed.path)
