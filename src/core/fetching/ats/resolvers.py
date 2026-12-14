"""The resolvers, in the order a posting URL tries them, and what they say
of one posting: its text (`resolve`, `resolve_listed`), its one canonical
spelling (`canonicalize`), and the listings a source that can read it starts
with (`listing_prefixes`). Each resolver is the module named for its
applicant-tracking system; their shared contract is `ats.common`."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from urllib.parse import urlparse

from core.fetching.ats.adp import Adp
from core.fetching.ats.adp_myjobs import AdpMyJobs
from core.fetching.ats.apple import Apple
from core.fetching.ats.ashby import Ashby
from core.fetching.ats.brassring import BrassRing
from core.fetching.ats.common import UNSUPPORTED, AtsResolver, AtsResult, Status
from core.fetching.ats.csod import Csod
from core.fetching.ats.eightfold import EIGHTFOLD, Eightfold
from core.fetching.ats.gem import Gem
from core.fetching.ats.goldman import Goldman
from core.fetching.ats.google import GOOGLE
from core.fetching.ats.greenhouse import Greenhouse
from core.fetching.ats.ibm import Ibm
from core.fetching.ats.icims import ICims
from core.fetching.ats.lever import Lever
from core.fetching.ats.oracle import Oracle
from core.fetching.ats.phenom import PHENOM, Phenom
from core.fetching.ats.recruiterflow import Recruiterflow
from core.fetching.ats.rippling import Rippling
from core.fetching.ats.smartrecruiters import SmartRecruiters
from core.fetching.ats.ukg import Ukg
from core.fetching.ats.workable import Workable
from core.fetching.ats.workday import Workday
from core.fetching.hosts import EIGHTFOLD_PCSX, EIGHTFOLD_V2, PHENOM_SEARCH

logger = logging.getLogger(__name__)

RESOLVERS: list[AtsResolver] = [
    Greenhouse(),
    Lever(),
    Ashby(),
    SmartRecruiters(),
    Workday(),
    Oracle(),
    Workable(),
    Gem(),
    Rippling(),
    ICims(),
    Apple(),
    Goldman(),
    Ibm(),
    Adp(),
    AdpMyJobs(),
    Ukg(),
    BrassRing(),
    Csod(),
    Recruiterflow(),
    # Two that match by host alone, where the host proves the site: an
    # Eightfold posting on eightfold.ai, and Google's careers site.
    EIGHTFOLD,
    GOOGLE,
]


# amazon.jobs serves one posting under many spellings: its board lists
# /en/jobs/10567672/data-center-operation-technician, the aggregators link
# /jobs/10567672/apply, and other locales and the bare id work too. Each
# redirects to /<locale>/jobs/<id>/<slug> (measured 2026-10-05), and the slug
# cannot be had without a request, so the id under /en/ is the one spelling
# every form reduces to. account.amazon.jobs/jobs/<id>/apply is the board's
# own apply link for the same id. Not a resolver: a resolver's markers also
# make its host an ATS mail domain (is_ats_email_domain), and amazon.jobs is
# an employer's site, not an applicant-tracking system.
_AMAZON_JOB = re.compile(r"^/(?:[A-Za-z-]+/)*jobs/(\d+)(?:/|$)")


def employer_canonical(url: str) -> str | None:
    """The one spelling of a posting on an employer's own careers site."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host == "amazon.jobs" or host.endswith(".amazon.jobs"):
        match = _AMAZON_JOB.match(parsed.path)
        return f"https://www.amazon.jobs/en/jobs/{match.group(1)}" if match else None
    if GOOGLE.matches(url):
        return GOOGLE.canonical(url)
    return None


def canonicalize(url: str) -> str | None:
    """Canonical clickable URL for a posting."""
    employer = employer_canonical(url)
    if employer:
        return employer
    for resolver in RESOLVERS:
        if not resolver.matches(url):
            continue
        try:
            return resolver.canonical(url)
        except Exception as exc:
            logger.debug(f"[{resolver.name}] canonicalization error {url}: {exc}")
            return None
    return None


def resolve(url: str) -> AtsResult:
    resolver = next((r for r in RESOLVERS if r.matches(url)), None)
    if resolver is None:
        return UNSUPPORTED
    return _logged(resolver, url, lambda: resolver.fetch(url))


def resolve_listed(url: str, listings_url: str) -> AtsResult:
    """A posting's text on a board that runs on its employer's host, known
    by listings_url: the listing of a source on the posting's host, which a
    URL cannot name. Eightfold and Phenom resolve this way."""
    phenom = PHENOM_SEARCH.match(urlparse(listings_url).path)
    resolver: Eightfold | Phenom = PHENOM if phenom else EIGHTFOLD
    return _logged(resolver, url, lambda: resolver.fetch_listed(url, listings_url) or UNSUPPORTED)


def _logged(resolver: AtsResolver, url: str, fetch: Callable[[], AtsResult]) -> AtsResult:
    try:
        result = fetch()
    except Exception as exc:
        logger.debug(f"[{resolver.name}] resolver error {url}: {exc}")
        return AtsResult(Status.ERROR, source=resolver.name)
    # Debug: a hit is the page_fetches row it writes, and gone is the closed
    # verdict it records, one per posting (observability.md, "What a log line
    # is for").
    if result.ok:
        logger.debug(f"ATS hit [{resolver.name}]: {len(result.text or '')} chars from {url}")
    elif result.status is Status.GONE:
        logger.debug(f"ATS reports posting gone [{resolver.name}]: {url}")
    return result


def listing_prefixes(url: str) -> tuple[str, str] | None:
    """The listings URLs a source that can resolve this posting starts with:
    an Eightfold search or a Phenom search page on the posting's host. None
    when the URL is shaped like neither. The caller finds the source; a
    resolver never guesses a host runs its board."""
    parsed = urlparse(url)
    if parsed.scheme == "https" and Eightfold._JOB.match(parsed.path):
        origin = f"https://{parsed.netloc.lower()}"
        return f"{origin}{EIGHTFOLD_PCSX}?", f"{origin}{EIGHTFOLD_V2}?"
    phenom = PHENOM.listing(url)
    return (phenom, phenom) if phenom else None
