"""Resolve Recruiterflow posting detail and availability."""

from __future__ import annotations

import re
from dataclasses import replace
from urllib.parse import urlparse

from core.fetching.ats.common import (
    UNSUPPORTED,
    AtsResolver,
    AtsResult,
    clean_html,
    join_posting_sections,
    parse_posted_date,
)
from core.fetching.ats.icims import is_job_posting_json_ld, json_ld_location, parse_json_ld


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
        posting = next(
            (
                d
                for d in map(parse_json_ld, self._LD.findall(resp.text))
                if is_job_posting_json_ld(d)
            ),
            None,
        )
        if posting is None:
            return self.result(None)
        places = posting.get("jobLocation") or []
        places = places if isinstance(places, list) else [places]
        result = self.result(
            join_posting_sections(
                posting.get("title"),
                "; ".join(json_ld_location(p) for p in places if json_ld_location(p)),
                clean_html(posting.get("description") or ""),
            )
        )
        return replace(result, posted=parse_posted_date(posting.get("datePosted")))

    def _job(self, url: str) -> re.Match[str] | None:
        parsed = urlparse(url)
        if parsed.netloc.lower() not in ("recruiterflow.com", "www.recruiterflow.com"):
            return None
        return self._JOB.match(parsed.path)
