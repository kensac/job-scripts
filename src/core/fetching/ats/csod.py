"""Resolve Cornerstone OnDemand (csod) career site posting detail.

A career site is `https://<corp>.csod.com/ux/ats/careersite/<site>/home`, a
script shell whose data comes from the tenant's own host and from a regional
search cloud. The shell carries a session token and the cloud's address in
its `csod.context`, and every call the page makes sends that token; the board
reader (`boards.csod`) and this resolver both read it off the page first.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import NamedTuple
from urllib.parse import parse_qs, urlparse

import requests

from core.fetching.ats.common import (
    UNSUPPORTED,
    AtsResolver,
    AtsResult,
    Status,
    clean_html,
    join_posting_sections,
)

CSOD_DOMAIN = "csod.com"
# Hosts under csod.com that are Cornerstone's own site, not a tenant's.
_CSOD_OWN = frozenset({"www", "api"})
# A career site's page, /ux/ats/careersite/<site>/home, and a posting under
# it, /ux/ats/careersite/<site>/home/requisition/<id>.
CSOD_SITE = re.compile(
    r"/ux/ats/careersite/(\d+)(?:/home(?:/requisition/(\d+))?)?/?", re.IGNORECASE
)
# The site's page alone, which is what a listings URL is.
CSOD_PAGE = re.compile(r"/ux/ats/careersite/\d+/home/?", re.IGNORECASE)
# The older posting page, which redirects to the career site's
# (linde: JobDetails.aspx?id=35186&site=23, 2026-12-13).
_CSOD_LEGACY = re.compile(r"/ats/careersite/JobDetails\.aspx", re.IGNORECASE)
# The page's context, assigned in one inline script.
_CSOD_CONTEXT = re.compile(r"csod\.context=(\{.*?\});\s*</script>", re.DOTALL)


class CsodSession(NamedTuple):
    """What the career site's page hands its script: the bearer token every
    call sends, the regional search cloud (`https://eu-fra.api.csod.com/`)
    and the site's culture, which the search and the posting are asked in."""

    token: str
    cloud: str
    culture_id: int
    culture_name: str


def csod_corp(host: str) -> str | None:
    """The tenant a csod host names, `linde` of linde.csod.com."""
    corp = host.lower().removesuffix(f".{CSOD_DOMAIN}")
    if corp == host.lower() or not corp or "." in corp or corp in _CSOD_OWN:
        return None
    return corp


def csod_site(url: str) -> tuple[str, int, str | None] | None:
    """The tenant, career site and requisition (None on a site's own page)
    a csod URL names, or None for a URL that is not on a career site."""
    parsed = urlparse(url)
    corp = csod_corp(parsed.netloc)
    if corp is None:
        return None
    if _CSOD_LEGACY.fullmatch(parsed.path):
        query = parse_qs(parsed.query)
        site, req = query.get("site", [""])[0], query.get("id", [""])[0]
        if site.isdigit() and req.isdigit():
            return corp, int(site), req
        return None
    match = CSOD_SITE.fullmatch(parsed.path)
    if not match:
        return None
    return corp, int(match.group(1)), match.group(2)


def csod_listings_url(corp: str, site: int) -> str:
    return f"https://{corp}.{CSOD_DOMAIN}/ux/ats/careersite/{site}/home?c={corp}"


def csod_posting_url(corp: str, site: int, req: str) -> str:
    return f"https://{corp}.{CSOD_DOMAIN}/ux/ats/careersite/{site}/home/requisition/{req}?c={corp}"


def csod_session(
    get: Callable[..., requests.Response | None], corp: str, site: int
) -> CsodSession | None:
    """The token, cloud and culture the career site's page carries, or None
    when it carried none. A site that does not exist answers 200 with an
    error page and no context (ttec site 1, 2026-12-13)."""
    resp = get(csod_listings_url(corp, site))
    if resp is None or resp.status_code != 200:
        return None
    match = _CSOD_CONTEXT.search(resp.text)
    if not match:
        return None
    context = json.loads(match.group(1))
    token = context.get("token")
    cloud = (context.get("endpoints") or {}).get("cloud")
    if not token or not cloud:
        return None
    return CsodSession(
        token,
        cloud if cloud.endswith("/") else f"{cloud}/",
        int(context.get("cultureID") or 1),
        context.get("cultureName") or "en-US",
    )


def csod_text(fields: dict) -> str:
    """A requisition as its page shows it: the job ad, the tenant's template
    with the description in it, or the title and description where the
    tenant has no ad."""
    ad = clean_html(fields.get("ad") or "")
    if ad:
        return ad
    return join_posting_sections(fields.get("title"), clean_html(fields.get("description") or ""))


class Csod(AtsResolver):
    """The posting page is a script shell; its text is the job ad the page
    reads from the tenant's `CareerSite/<site>/JobRequisitions/<id>`.

    No answer tells a closed posting apart. That call answers HTTP 200 with
    `"status": 400` for every requisition the site does not show: closed,
    cancelled, still open but posted only elsewhere, or made up (linde,
    2026-12-13). The page then reads "This job is not available" for all of
    them alike. `jobDetails` answers most of those 200 with a status id, and
    9 of 35 sampled unlisted requisitions had status 2, the status of every
    listed one, so nothing in it says the posting left this site either. So
    anything but an ad is ERROR, and the board pull, which is complete,
    closes postings.
    """

    name = "csod"
    # The slash keeps the markers out of the mail domains, which inherit
    # resolver markers.
    markers = (f".{CSOD_DOMAIN}/ux/ats/careersite/", f".{CSOD_DOMAIN}/ats/careersite/")

    def _parts(self, url: str) -> tuple[str, int, str] | None:
        site = csod_site(url)
        if site is None or site[2] is None:
            return None
        return site[0], site[1], site[2]

    def canonical(self, url: str) -> str | None:
        parts = self._parts(url)
        return csod_posting_url(*parts) if parts else None

    def fetch(self, url: str) -> AtsResult:
        parts = self._parts(url)
        if parts is None:
            return UNSUPPORTED
        corp, site, req = parts
        session = csod_session(self.get, corp, site)
        if session is None:
            return AtsResult(Status.ERROR, source=self.name)
        resp = self.get(
            f"https://{corp}.{CSOD_DOMAIN}/Services/API/ATS/CareerSite/{site}/JobRequisitions/{req}",
            params={"useMobileAd": "false", "cultureId": session.culture_id},
            headers={"Authorization": f"Bearer {session.token}"},
        )
        if resp is None or resp.status_code != 200:
            if resp is not None and resp.status_code == 429:
                return AtsResult(Status.REFUSED, source=self.name)
            return AtsResult(Status.ERROR, source=self.name)
        body = resp.json()
        items = [item for entry in body.get("data") or [] for item in entry.get("items") or []]
        if body.get("status") != 200 or not items:
            return AtsResult(Status.ERROR, source=self.name)
        return self.result(csod_text(items[0].get("fields") or {}))
