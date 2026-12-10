"""Posting evidence for applications that need not belong to the catalog."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

from api import db, hosts
from core.fetching.ats import resolvers
from core.fetching.forms import posting_urls
from core.fetching.hosts import pace_key

# Only hosted ATS routes whose resolvers construct fixed public API
# endpoints. Never scrape arbitrary URLs supplied by an application form.
_RESOLVABLE_ATS_HOSTS = frozenset(
    {
        "jobs.ashbyhq.com",
        "jobs.lever.co",
        "jobs.eu.lever.co",
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
    }
)


async def external_posting(user_id: int, fill_id: int) -> str | None:
    """The posting text behind a fill's form url, read through its ATS's
    public API, or None when the url is not one of those ATS routes or the
    host's slot for this address is not open."""
    fill = db.query_one(
        "SELECT url FROM application_fills WHERE id = %s AND user_id = %s",
        (fill_id, user_id),
    )
    if not fill:
        return None
    form_url = urlsplit(fill["url"])
    if form_url.scheme != "https" or form_url.netloc not in _RESOLVABLE_ATS_HOSTS:
        return None
    url = resolvers.canonicalize(posting_urls(fill["url"])[0])
    if not url:
        return None
    # Tokens are path components, not encoded paths or query fragments.
    if not re.fullmatch(r"/[A-Za-z0-9_-]+/(?:jobs/)?[A-Za-z0-9-]+", urlsplit(url).path):
        return None
    # The read takes this address's slot for the board, as every read does
    # (api.hosts.take_read); without one it does not ask the host.
    if await asyncio.to_thread(hosts.take_read, pace_key(url)) is not None:
        return None
    result = await asyncio.to_thread(resolvers.resolve, url)
    return result.text if result.ok else None
