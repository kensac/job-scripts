"""Fetch listings from the Zoho Recruit board format."""

from __future__ import annotations

import datetime
from urllib.parse import quote, unquote, urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    paced_get,
    posting_from_listing,
    query_value,
    tenant_label,
    url_segments,
)
from core.fetching.posting import JobPosting

# Zoho serves a tenant from the domain of its data centre; each of these
# answered the public listing call for an unknown tenant with the same
# ORG_NOT_FOUND refusal on 2026-11-28.
ZOHO_DOMAINS = (
    "zohorecruit.com",
    "zohorecruit.eu",
    "zohorecruit.in",
    "zohorecruit.com.au",
    "zohorecruit.jp",
    "zohorecruit.ca",
)
# The call the careers page's embed script (embed_jobs.js) makes, named by
# the tenant host and the career page's name.
ZOHO_LIST = "/recruit/v2/public/Job_Openings"
# A career site is /jobs/<page name>; a tenant can run several (Infoverity
# runs one per region), and the one every tenant has and every embed on the
# switched-off sources named is "Careers" (2026-11-28).
_ZOHO_SITE = "jobs"
_ZOHO_DEFAULT_PAGE = "Careers"
# The fields the reply carries only when asked for, as the embed asks with
# `extra_fields`: the posting's text, its date and the rest of its place.
_ZOHO_EXTRA = '["Job_Description","Date_Opened","State","Remote_Job"]'
# Date_Opened is month first on every tenant read on 2026-11-28 (seven
# tenants; "11/13/2026" and "11/24/2026" fix the order), and ISO on the
# career page's own copy of the same rows.
_ZOHO_DATES = ("%m/%d/%Y", "%Y-%m-%d")
# A tenant can set its page to show a teaser: the first 150 characters and
# "...", on every row (HEROIC, Modern Networks, RelPro on 2026-11-28; the
# other four tenants read sent 1,341 to 6,324 characters). A teaser is not
# the posting's text and is not stored; the page fetch reads the posting.
_ZOHO_TEASER = 150
_ZOHO_ELLIPSIS = "..."
# Remote_Job is "Yes" on a remote posting and absent otherwise in the call's
# reply, and a boolean in the career page's copy (2026-11-28).
_ZOHO_REMOTE = ("Yes", True)


def _zoho_tenant(host: str) -> str | None:
    domain = next((d for d in ZOHO_DOMAINS if host.endswith(f".{d}")), None)
    return tenant_label(host, domain, PLATFORM_LABELS) if domain else None


def zoho_board_of(url: str) -> tuple[Board, ...]:
    """The career page any page on a Zoho Recruit tenant host belongs to:
    /jobs/<page>[/<id>/<slug>] names its page, the listing call names it in
    `pagename`, and an older portal page (Portal.na, ViewJob.na, Apply.na)
    or the bare host is the tenant's default page."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    tenant = _zoho_tenant(host)
    if tenant is None:
        return ()
    segments = url_segments(parsed.path)
    if parsed.path == ZOHO_LIST:
        page = query_value(parsed.query, "pagename")
    elif len(segments) >= 2 and segments[0] == _ZOHO_SITE:
        page = unquote(segments[1])
    else:
        page = _ZOHO_DEFAULT_PAGE
    if not page:
        return ()
    return (Board(f"https://{host}{ZOHO_LIST}?pagename={quote(page)}", f"{tenant}/{page}"),)


def _zoho_posted(text: str | None) -> int:
    for pattern in _ZOHO_DATES:
        try:
            day = datetime.datetime.strptime(f"{text} +0000", f"{pattern} %z")
        except TypeError, ValueError:
            continue
        return int(day.timestamp())
    return 0


def read_zoho(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.zohorecruit.com/recruit/v2/public/Job_Openings?pagename={page}&extra_fields=[...]

    The call the career page's embed script makes: every posting the page
    shows, in one unpaged reply with no count, each with its text (plain,
    already stripped of markup) unless the tenant shows a teaser. Fusion Growth Partners answered 91
    rows in one reply on 2026-11-28. A row whose `Publish` is false is a
    filled position the tenant keeps on the page, which the embed marks
    "Position filled"; it is not an open posting. An unknown tenant answers
    403 ORG_NOT_FOUND and an unknown page 404 CAREER_PAGE_NOT_FOUND, both
    failing the pull, so an empty list is an empty board. Rows name no
    employer.
    """
    parsed = urlparse(url)
    page = query_value(parsed.query, "pagename") or _ZOHO_DEFAULT_PAGE
    resp = paced_get(
        f"https://{parsed.netloc}{ZOHO_LIST}",
        params={"pagename": page, "extra_fields": _ZOHO_EXTRA},
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != "success" or not isinstance(data.get("data"), list):
        raise ValueError(f"not a Zoho Recruit listing: {str(data)[:200]}")
    out: list[JobPosting] = []
    for j in data["data"]:
        if not j.get("Publish") or not j.get("$url"):
            continue
        title = j.get("Job_Opening_Name") or j.get("Posting_Title")
        text = j.get("Job_Description") or ""
        if text.endswith(_ZOHO_ELLIPSIS) and len(text) <= _ZOHO_TEASER + len(_ZOHO_ELLIPSIS):
            text = ""
        place = ", ".join(str(j[k]) for k in ("City", "State", "Country") if j.get(k))
        places = [place, *(["Remote"] if j.get("Remote_Job") in _ZOHO_REMOTE else [])]
        # A tenant on its own domain (careers.heroic.com) links postings
        # there; the tenant host serves the same path.
        posting = urlparse(j["$url"])._replace(netloc=parsed.netloc, query="").geturl()
        p = posting_from_listing(
            company,
            title,
            places,
            posting,
            _zoho_posted(j.get("Date_Opened")),
            raw={k: v for k, v in j.items() if k != "Job_Description"},
            description=(
                join_posting_sections(title, "; ".join(x for x in places if x), clean_html(text))
                if text
                else ""
            ),
        )
        if p:
            out.append(p)
    return out
