"""Resolve a Google careers posting from the data its page embeds."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

from core.fetching.ats.common import (
    UNSUPPORTED,
    AtsResolver,
    AtsResult,
    Status,
    clean_html,
    join_posting_sections,
)

# Google's careers feed links careers.google.com/jobs/results/<id>-<slug>/,
# which redirects to www.google.com/about/careers/applications/jobs/results/
# with the same tail, and the aggregators link that path with the bare id (111
# of the 121 Google rows in production on 2026-10-16). The bare id answers the
# posting too, so it is the one spelling every form reduces to.
GOOGLE_JOB = re.compile(r"^/(?:about/careers/applications/)?jobs/results/(\d+)(?:-[^/]*)?/?$")
GOOGLE_HOSTS = frozenset({"www.google.com", "google.com", "careers.google.com"})

# The page's first data block, which holds the posting the URL names.
_POSTING = re.compile(
    r"AF_initDataCallback\(\{key: 'ds:0', hash: '\d+', data:(.*?), sideChannel: \{\}\}\);"
    r"</script>",
    re.S,
)
# Where each part of the posting sits in that block's one row, in the order
# the careers feed (core.fetching.boards.google) writes its description:
# the notes on how the role hires and where it can be worked, the
# qualifications (headed in their own html), about the job, and the
# responsibilities, each with the feed's heading. Read off three postings'
# pages on 2026-12-01; one's text matched its feed description line for line
# but for the feed's closing equal-opportunity statement, which the row does
# not carry.
_ID, _TITLE, _PLACES = 0, 1, 9
_SECTIONS = ((15, None), (18, None), (4, None), (10, "About the job"), (3, "Responsibilities"))


class GoogleCareers(AtsResolver):
    """A posting on Google's careers site, read from the posting data its
    page embeds for the browser to render.

    The page's text is the site: its navigation, then a search sidebar
    ("3,017 jobs matched" and other openings), and the posting about 4,500
    characters in. A refresh stored that as the posting's text (239 postings
    on 2026-12-01, over the feed's clean description), and two of a team's
    roles then read as one (#1792). The posting itself is the page's first
    data block, a row whose first field is the posting's id.

    A posting no longer open answers 200 with that block empty: 6 of 6
    postings gone from the feed did, and 3 of 3 still in it answered their
    row (2026-12-01). A page without the block, or with a row for another id,
    is a page whose shape changed, and says nothing either way.

    Not an applicant-tracking system: the marker's slash keeps google.com
    out of the mail domains, which inherit resolver markers.
    """

    name = "google"
    markers = ("google.com/about/careers/applications/jobs/results/",)

    def matches(self, url: str) -> bool:
        parsed = urlparse(url)
        return (parsed.hostname or "").lower() in GOOGLE_HOSTS and bool(
            GOOGLE_JOB.match(parsed.path)
        )

    def canonical(self, url: str) -> str | None:
        match = GOOGLE_JOB.match(urlparse(url).path)
        if not match or not self.matches(url):
            return None
        return f"https://www.google.com/about/careers/applications/jobs/results/{match.group(1)}"

    def fetch(self, url: str) -> AtsResult:
        page = self.canonical(url)
        if page is None:
            return UNSUPPORTED
        job_id = page.rsplit("/", 1)[1]
        resp = self.get(page)
        early = self.from_response(resp)
        if early is not None:
            return early
        assert resp is not None
        block = _POSTING.search(resp.text)
        if block is None:
            return AtsResult(Status.ERROR, source=self.name)
        data = json.loads(block.group(1))
        if data == []:
            return AtsResult(Status.GONE, source=self.name)
        row = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else None
        if row is None or len(row) <= max(i for i, _ in _SECTIONS) or row[_ID] != job_id:
            return AtsResult(Status.ERROR, source=self.name)
        return self.result(posting_text(row))


def _html(field: Any) -> str:
    """A text field of the row, which the page writes as [None, html]."""
    if isinstance(field, list) and len(field) > 1 and isinstance(field[1], str):
        return clean_html(field[1])
    return ""


def posting_text(row: list[Any]) -> str | None:
    """The posting's text from its row: title, places, then its sections,
    or None when the row carries no section."""
    sections = [(heading, _html(row[i])) for i, heading in _SECTIONS]
    if not any(text for _, text in sections):
        return None
    places = row[_PLACES] if isinstance(row[_PLACES], list) else []
    return join_posting_sections(
        row[_TITLE] if isinstance(row[_TITLE], str) else None,
        "; ".join(p[0] for p in places if isinstance(p, list) and p and isinstance(p[0], str)),
        *(join_posting_sections(heading, text) if text else None for heading, text in sections),
    )


GOOGLE = GoogleCareers()
