"""Resolve ADP Recruiting Management (MyJobs) posting detail.

A MyJobs career site is `https://myjobs.adp.com/<site>/cx`, a script shell
whose data comes from my.adp.com. Every call needs the `myJobsToken` header,
which the site's own public configuration hands out; the board reader
(`boards.adp_myjobs`) and this resolver both ask for it as the page does.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from core.fetching.ats.common import (
    UNSUPPORTED,
    AtsResolver,
    AtsResult,
    Status,
    clean_html,
    join_posting_sections,
    parse_posted_date,
)

MYJOBS_HOST = "myjobs.adp.com"
# A career site's page, /<site>/cx (the bare /<site> serves the same page),
# and its postings under it. The host's own paths are not sites.
MYJOBS_SITE = re.compile(r"/(?!(?:public|assets|cx)(?:/|$))([A-Za-z0-9_-]+)(?:/cx(?:/.*)?)?/?")
# The site's page alone, which is what a listings URL is.
MYJOBS_PAGE = re.compile(r"/[A-Za-z0-9_-]+(?:/cx)?/?")
# The query a career site shared by many employers keys its employer by:
# ADP's own site is /apply/cx?c=1046545&d=External, where /apply alone is
# the shared shell (2026-12-13).
MYJOBS_TENANT_KEYS = ("c", "d")
MYJOBS_API = "https://my.adp.com/myadp_prefix/mycareer/public/staffing/v1/job-requisitions"
# The time zone the page sends with every call; the answer is the same in any.
MYJOBS_TZ = "America/New_York"


def myjobs_site(url: str) -> tuple[str, dict[str, str]] | None:
    """The career site a MyJobs URL is on, and the employer keys its query
    carries, or None for a URL that is not on a career site."""
    parsed = urlparse(url)
    page = MYJOBS_SITE.fullmatch(parsed.path)
    if parsed.netloc.lower() != MYJOBS_HOST or not page:
        return None
    query = parse_qs(parsed.query)
    keys = {k: query[k][0] for k in MYJOBS_TENANT_KEYS if query.get(k)}
    return page.group(1).lower(), keys


def myjobs_listings_url(site: str, keys: dict[str, str]) -> str:
    return f"https://{MYJOBS_HOST}/{site}/cx" + (f"?{urlencode(keys)}" if keys else "")


def myjobs_posting_url(site: str, keys: dict[str, str], req_id: str) -> str:
    return f"https://{MYJOBS_HOST}/{site}/cx/job-details?{urlencode({**keys, 'reqId': req_id})}"


def myjobs_token(
    get: Callable[..., requests.Response | None], site: str, keys: dict[str, str]
) -> str | None:
    """The token the site's public configuration hands its page, or None
    when the site did not answer with one. A site that does not exist
    answers 400."""
    resp = get(
        f"https://{MYJOBS_HOST}/public/staffing/v1/career-site/{site}",
        params=keys or None,
    )
    if resp is None or resp.status_code != 200:
        return None
    return resp.json().get("myJobsToken") or None


def myjobs_place(location: dict) -> str:
    """A requisition location as city, state or province, and country."""
    address = location.get("address") or {}
    return ", ".join(
        part
        for part in (
            address.get("cityName"),
            (address.get("countrySubdivisionLevel1") or {}).get("codeValue"),
            (address.get("country") or {}).get("codeValue"),
        )
        if part
    )


def _pay(requisition: dict) -> str | None:
    """The pay range the page shows from the requisition's transparency
    fields (Sempra: 103,500 to 163,500 USD, 2026-12-13)."""
    amounts = {
        field.get("categoryCode", {}).get("codeValue", "").rsplit("_", 1)[-1]: field
        for field in (requisition.get("customFieldGroup") or {}).get("amountFields") or []
    }
    low, high = amounts.get("payTransparencyMinSalary"), amounts.get("payTransparencyMaxSalary")
    if not (low and high):
        return None
    currency = low.get("currencyCode") or ""
    return f"Pay range: {_amount(low)} to {_amount(high)} {currency}".strip()


def _amount(field: dict) -> str:
    value = float(field["amountValue"])
    return f"{value:,.0f}" if value.is_integer() else f"{value:,.2f}"


def myjobs_text(requisition: dict) -> str:
    """A requisition as its detail page shows it: title, places, the
    description, each qualification section, the pay range and the tenant's
    long text fields (Sempra's "Total Rewards Philosophy")."""
    strings = (requisition.get("customFieldGroup") or {}).get("stringFields") or []
    return join_posting_sections(
        requisition.get("requisitionTitle"),
        "; ".join(myjobs_place(loc) for loc in requisition.get("requisitionLocations") or []),
        clean_html(requisition.get("requisitionDescription") or ""),
        *(
            clean_html(section.get("requirementDescription") or "")
            for section in requisition.get("screeningRequirements") or []
        ),
        _pay(requisition),
        *(clean_html(field.get("stringValue") or "") for field in strings),
    )


class AdpMyJobs(AtsResolver):
    """The posting page is a script shell; its text is the requisition the
    page reads from `job-requisitions/search-meta/<reqId>`.

    No answer tells a closed posting apart. Of five catalog postings on
    2026-12-13, the one its board listed answered its requisition and the
    four the boards no longer listed answered 400 "Bad Request", which is
    also the answer to a stale or wrong token and to a made-up id; another
    made-up id answered 404. So anything but a requisition is ERROR, and the
    board pull, which is complete, closes postings.
    """

    name = "adp_myjobs"
    # The slash keeps the marker out of the mail domains, which inherit
    # resolver markers.
    markers = (f"{MYJOBS_HOST}/",)

    def _parts(self, url: str) -> tuple[str, dict[str, str], str] | None:
        site = myjobs_site(url)
        req_id = parse_qs(urlparse(url).query).get("reqId", [""])[0]
        if site is None or not req_id.isdigit():
            return None
        return site[0], site[1], req_id

    def canonical(self, url: str) -> str | None:
        parts = self._parts(url)
        return myjobs_posting_url(*parts) if parts else None

    def fetch(self, url: str) -> AtsResult:
        parts = self._parts(url)
        if parts is None:
            return UNSUPPORTED
        site, keys, req_id = parts
        token = myjobs_token(self.get, site, keys)
        if token is None:
            return AtsResult(Status.ERROR, source=self.name)
        resp = self.get(
            f"{MYJOBS_API}/search-meta/{req_id}",
            params={"tz": MYJOBS_TZ},
            headers={"myJobsToken": token},
        )
        if resp is None or resp.status_code != 200:
            if resp is not None and resp.status_code == 429:
                return AtsResult(Status.REFUSED, source=self.name)
            return AtsResult(Status.ERROR, source=self.name)
        requisitions = resp.json().get("jobRequisitions") or []
        if not requisitions:
            return AtsResult(Status.ERROR, source=self.name)
        requisition = requisitions[0]
        posted = next(
            (
                instruction.get("timestampLastPosted")
                for instruction in requisition.get("postingInstructions") or []
                if instruction.get("timestampLastPosted")
            ),
            None,
        )
        return replace(self.result(myjobs_text(requisition)), posted=parse_posted_date(posted))
