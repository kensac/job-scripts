"""The registry of listing formats: which reader a source's listings URL gets.

A source stores only a URL. `format_for_url` walks `FORMATS` in order and
returns the first format whose matcher accepts the URL's host and path; a URL
no matcher accepts is `SHEET_ERA`, read by the generic feeds in
`core.fetching.listings`. `kind` is that format's stored name, and
`fetch_listings` pulls a source through the reader its format names. Each
entry pairs that matcher with the provider's reader (`boards/<provider>.py`)
and the two rules ingest applies to its pulls, `needs_company` and
`authoritative`. The optional `board_of`, `board_on_page`, `board_page` and
`employer_site` hooks serve only the resolver (`boards/resolve.py`), which turns a URL that is
not yet a listings URL into one a reader here accepts.

Order matters only where matchers overlap. Most formats are recognised by a
platform host they own; a few run on employers' own domains and are
recognised by a path alone on any host (Avature, Jibe, SuccessFactors,
Eightfold, BrassRing, Teamtailor, Radancy, Paradox, Phenom, Markdown), so a
host-specific format that could share such a path must stay ahead of it.
Coveo also runs on employers' domains, where nothing in the URL marks it, so
its format names each careers page (`boards.coveo.COVEO_PAGES`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlparse

from core.fetching.ats.adp import ADP_HOSTS, ADP_REQUISITIONS
from core.fetching.ats.adp_myjobs import MYJOBS_HOST, MYJOBS_PAGE, MYJOBS_SITE
from core.fetching.ats.csod import CSOD_PAGE, csod_corp
from core.fetching.boards.acquiretm import (
    ACQUIRETM_HOME,
    acquiretm_board_of,
    acquiretm_tenant,
    read_acquiretm,
)
from core.fetching.boards.adp import adp_board_of, read_adp
from core.fetching.boards.adp_myjobs import adp_myjobs_board_of, read_adp_myjobs
from core.fetching.boards.amazon import read_amazon
from core.fetching.boards.apple import read_apple
from core.fetching.boards.applicantpro import (
    APPLICANTPRO_DOMAINS,
    APPLICANTPRO_LIST,
    applicantpro_board_of,
    applicantpro_board_on_page,
    read_applicantpro,
)
from core.fetching.boards.ashby import ASHBY_API, ashby_board_of, read_ashby
from core.fetching.boards.avature import avature_board_of, is_avature_listing, read_avature
from core.fetching.boards.bamboohr import (
    BAMBOOHR_DOMAIN,
    BAMBOOHR_LIST,
    bamboohr_board_of,
    read_bamboohr,
)
from core.fetching.boards.brassring import read_brassring
from core.fetching.boards.breezy import BREEZY_DOMAIN, BREEZY_FEED, breezy_board_of, read_breezy
from core.fetching.boards.bytedance import BYTEDANCE_HOSTS, BYTEDANCE_SEARCH, read_bytedance
from core.fetching.boards.careerplug import (
    CAREERPLUG_LIST,
    careerplug_board_of,
    careerplug_tenant,
    read_careerplug,
)
from core.fetching.boards.clearcompany import (
    CLEARCOMPANY_API,
    CLEARCOMPANY_LIST,
    clearcompany_board_of,
    clearcompany_board_on_page,
    read_clearcompany,
)
from core.fetching.boards.cognizant import COGNIZANT_FEED, COGNIZANT_HOST, read_cognizant
from core.fetching.boards.comeet import COMEET_BOARD, COMEET_HOST, comeet_board_of, read_comeet
from core.fetching.boards.common import BOARD_NOT_FOUND, Board, url_segments
from core.fetching.boards.coveo import is_coveo_page, read_coveo
from core.fetching.boards.csod import csod_board_of, read_csod
from core.fetching.boards.curately import (
    CURATELY_HOST,
    CURATELY_SEARCH,
    curately_board_of,
    read_curately,
)
from core.fetching.boards.dayforce import (
    DAYFORCE_BOARD,
    DAYFORCE_HOST,
    dayforce_board_of,
    read_dayforce,
)
from core.fetching.boards.dover import (
    DOVER_BY_SLUG,
    DOVER_HOST,
    DOVER_JOBS,
    dover_board_of,
    read_dover,
)
from core.fetching.boards.eightfold import eightfold_board_of, read_eightfold
from core.fetching.boards.eog import EOG_HOST, EOG_SEARCH, read_eog
from core.fetching.boards.freshteam import (
    FRESHTEAM_DOMAIN,
    FRESHTEAM_FEED,
    freshteam_board_of,
    read_freshteam,
)
from core.fetching.boards.gem import GEM_API, GEM_BOARD, gem_board_of, read_gem
from core.fetching.boards.goldman import read_goldman
from core.fetching.boards.google import read_google
from core.fetching.boards.greenhouse import GREENHOUSE_API, greenhouse_board_of, read_greenhouse
from core.fetching.boards.gusto import (
    GUSTO_BOARD,
    GUSTO_HOST,
    gusto_board_of,
    gusto_board_on_page,
    read_gusto,
)
from core.fetching.boards.harri import (
    HARRI_GATEWAY,
    HARRI_PROFILE,
    HARRI_SLUG,
    harri_board_of,
    read_harri,
)
from core.fetching.boards.hibob import HIBOB_DOMAIN, HIBOB_JOB_ADS, hibob_board_of, read_hibob
from core.fetching.boards.hirebridge import (
    HIREBRIDGE_API,
    HIREBRIDGE_LIST,
    hirebridge_board_of,
    read_hirebridge,
)
from core.fetching.boards.homerun import (
    HOMERUN_FEED,
    HOMERUN_FEED_HOST,
    homerun_board_of,
    read_homerun,
)
from core.fetching.boards.ibm import read_ibm
from core.fetching.boards.icims import ICIMS_DOMAIN, ICIMS_SEARCH, icims_board_of, read_icims
from core.fetching.boards.jazzhr import JAZZHR_FEED, JAZZHR_HOST, jazzhr_board_of, read_jazzhr
from core.fetching.boards.jibe import read_jibe
from core.fetching.boards.jobscore import (
    JOBSCORE_FEED,
    JOBSCORE_HOST,
    jobscore_board_of,
    read_jobscore,
)
from core.fetching.boards.jobvite import JOBVITE_BOARD, JOBVITE_HOST, jobvite_board_of, read_jobvite
from core.fetching.boards.join import JOIN_COMPANIES, JOIN_HOST, join_board_of, read_join
from core.fetching.boards.keka import KEKA_CAREERS, keka_board_of, read_keka
from core.fetching.boards.kula import KULA_BOARD, KULA_HOST, kula_board_of, read_kula
from core.fetching.boards.lever import LEVER_API, lever_board_of, read_lever
from core.fetching.boards.manatal import (
    MANATAL_API_HOST,
    MANATAL_JOBS,
    manatal_board_of,
    read_manatal,
)
from core.fetching.boards.markdown import read_markdown
from core.fetching.boards.oleeo import OLEEO_FEED, oleeo_board_of, oleeo_tenant, read_oleeo
from core.fetching.boards.oracle import (
    ORACLE_DOMAIN,
    oracle_board_of,
    oracle_board_on_page,
    oracle_board_page,
    read_oracle,
)
from core.fetching.boards.pageup import PAGEUP_FEED, PAGEUP_HOST, pageup_board_of, read_pageup
from core.fetching.boards.paradox import PARADOX_FIRST_PAGE, paradox_board_on_page, read_paradox
from core.fetching.boards.paycom import PAYCOM_BOARD, PAYCOM_HOST, paycom_board_of, read_paycom
from core.fetching.boards.paycor import PAYCOR_FEED, PAYCOR_HOST, paycor_board_of, read_paycor
from core.fetching.boards.paylocity import (
    PAYLOCITY_BOARD,
    PAYLOCITY_HOST,
    paylocity_board_of,
    read_paylocity,
)
from core.fetching.boards.personio import (
    PERSONIO_FEED,
    PERSONIO_HOST,
    personio_board_of,
    read_personio,
)
from core.fetching.boards.phenom import read_phenom
from core.fetching.boards.pinpoint import (
    PINPOINT_DOMAIN,
    PINPOINT_FEED,
    pinpoint_board_of,
    read_pinpoint,
)
from core.fetching.boards.radancy import RADANCY_SEARCH, read_radancy
from core.fetching.boards.recruitcrm import (
    RECRUITCRM_HOST,
    RECRUITCRM_SITE,
    read_recruitcrm,
    recruitcrm_board_of,
)
from core.fetching.boards.recruitee import (
    RECRUITEE_DOMAIN,
    RECRUITEE_OFFERS,
    read_recruitee,
    recruitee_board_of,
)
from core.fetching.boards.recruiterflow import (
    RECRUITERFLOW_HOST,
    RECRUITERFLOW_JOBS,
    read_recruiterflow,
    recruiterflow_board_of,
)
from core.fetching.boards.rippling import (
    RIPPLING_BOARD,
    RIPPLING_HOST,
    read_rippling,
    rippling_board_of,
    rippling_board_on_page,
)
from core.fetching.boards.selectminds import (
    SELECTMINDS_DOMAIN,
    SELECTMINDS_SEARCH,
    read_selectminds,
    selectminds_board_of,
)
from core.fetching.boards.shopify import SHOPIFY_HOST, SHOPIFY_JOBS, read_shopify
from core.fetching.boards.sitecore_search import (
    SITECORE_HOST,
    SITECORE_SEARCH,
    read_sitecore_search,
)
from core.fetching.boards.smartrecruiters import (
    SMARTRECRUITERS_API,
    read_smartrecruiters,
    smartrecruiters_board_of,
)
from core.fetching.boards.successfactors import (
    is_successfactors_portal,
    read_successfactors,
    read_successfactors_portal,
    successfactors_portal_board_of,
)
from core.fetching.boards.talentlyft import TALENTLYFT_DOMAIN, read_talentlyft, talentlyft_board_of
from core.fetching.boards.taleo import TALEO_DOMAIN, TALEO_SECTION, read_taleo, taleo_board_of
from core.fetching.boards.taleo_business import (
    TBE_DOMAIN,
    TBE_FEED,
    read_taleo_business,
    taleo_business_board_of,
)
from core.fetching.boards.teamtailor import (
    TEAMTAILOR_FEED,
    read_teamtailor,
    teamtailor_board_of,
    teamtailor_board_on_page,
    teamtailor_board_page,
)
from core.fetching.boards.trinet import TRINET_BOARD, TRINET_HOST, read_trinet, trinet_board_of
from core.fetching.boards.ukg import UKG_HOST, UKG_SEARCH, read_ukg, ukg_board_of
from core.fetching.boards.workable import WORKABLE_HOST, read_workable, workable_board_of
from core.fetching.boards.workday import (
    WORKDAY_DOMAIN,
    WORKDAY_SEARCH,
    read_workday,
    workday_board_of,
)
from core.fetching.boards.ycombinator import (
    YC_BOARD,
    YC_HOST,
    read_ycombinator,
    ycombinator_board_of,
    ycombinator_employer_site,
)
from core.fetching.boards.zoho import ZOHO_DOMAINS, ZOHO_LIST, read_zoho, zoho_board_of
from core.fetching.hosts import EIGHTFOLD_PCSX, EIGHTFOLD_V2, PHENOM_SEARCH
from core.fetching.listings import fetch_job_postings
from core.fetching.posting import JobPosting

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ListingAddress:
    """The parts of a listings URL a matcher reads: its lowercased host and
    its path as written."""

    host: str
    path: str

    @classmethod
    def from_url(cls, url: str) -> ListingAddress:
        parsed = urlparse(url)
        return cls(parsed.netloc.lower(), parsed.path)


@dataclass(frozen=True, slots=True)
class BoardFormat:
    """One listing format: how its listings URL is recognised, the reader
    that pulls it, and the rules ingest applies to the pull."""

    # The format's stored name (`kind`), as sources and reports spell it.
    name: str
    matches: Callable[[ListingAddress], bool]
    # Pulls every posting a listings URL lists, given the source's company.
    # None only for `SHEET_ERA`, whose URLs `core.fetching.listings` reads.
    reader: Callable[[str, str], list[JobPosting]] | None
    # The source must name its company, because the board's rows omit the
    # employer or name a legal entity or department instead of the employer
    # people search for.
    needs_company: bool = field(default=False, kw_only=True)
    # The board lists every open posting, so a complete pull can mark the
    # postings it no longer lists unlisted. Aggregator feeds do not prove
    # closure. A reader that cannot prove it saw every posting raises
    # `PartialPull` instead of returning a short list.
    authoritative: bool = field(default=False, kw_only=True)
    # The boards a URL on this format's own hosts names: its careers page, a
    # posting, an embed script, an older API. Each is a listings URL this
    # format matches, and the listings URL itself maps to itself.
    board_of: Callable[[str], tuple[Board, ...]] | None = field(default=None, kw_only=True)
    # The boards a page on this format's hosts names only in its HTML, for a
    # tenant id that no URL of the site carries.
    board_on_page: Callable[[str, str], tuple[Board, ...]] | None = field(
        default=None, kw_only=True
    )
    # For a URL on this format's hosts that names no board, and whose own page
    # names none either: the page that does. An Oracle tenant's bare host
    # lands on its sign-in page, and its candidate experience root redirects
    # to its default site; Teamtailor's "powered by" link names the career
    # site that carried it.
    board_page: Callable[[str], str | None] | None = field(default=None, kw_only=True)
    # For a listing site's page for one company rather than the company's
    # own system: the company's website, as the board's page (its URL and
    # HTML) names it. The resolver looks there for the company's own board
    # before it takes this one.
    employer_site: Callable[[str, str], str | None] | None = field(default=None, kw_only=True)
    # Its postings' text is read only by the browser: the rows carry none, no
    # resolver answers it, and the posting page is a script shell the static
    # tier rejects. On a fleet without the browser (core.env.BROWSER_FETCH)
    # its postings are listed but never read, and the source surfaces say
    # so. Set from production: of the postings these formats' sources
    # fetched in the 60 days to 2026-12-05, every text came from the browser
    # (bamboohr 560, ibm 8,023, paycom 444, harri 394, applicantpro 358,
    # comeet 309, dover 158, recruitcrm 68). A static fetch of one posting
    # each of the last six read 16 to 1,220 characters of shell; BambooHR's
    # page is a shell under 10 and IBM's a WAF challenge. The next most
    # browser-bound formats were taleo (91%) and clearcompany (80%), whose
    # other postings the cheaper tiers read.
    text_needs_browser: bool = field(default=False, kw_only=True)

    def __post_init__(self) -> None:
        if self.needs_company and not self.authoritative:
            raise ValueError(f"{self.name}: a company board must prove a complete pull")


FORMATS = (
    BoardFormat(
        "greenhouse",
        lambda a: a.host == GREENHOUSE_API,
        read_greenhouse,
        authoritative=True,
        board_of=greenhouse_board_of,
    ),
    BoardFormat(
        "lever",
        lambda a: a.host in LEVER_API.values(),
        read_lever,
        needs_company=True,
        authoritative=True,
        board_of=lever_board_of,
    ),
    BoardFormat(
        "ashby",
        lambda a: a.host == ASHBY_API,
        read_ashby,
        needs_company=True,
        authoritative=True,
        board_of=ashby_board_of,
    ),
    BoardFormat(
        "workday",
        lambda a: a.host.endswith(WORKDAY_DOMAIN) and WORKDAY_SEARCH in a.path,
        read_workday,
        needs_company=True,
        authoritative=True,
        board_of=workday_board_of,
    ),
    BoardFormat(
        "smartrecruiters",
        lambda a: a.host == SMARTRECRUITERS_API,
        read_smartrecruiters,
        authoritative=True,
        board_of=smartrecruiters_board_of,
    ),
    BoardFormat(
        "oracle",
        lambda a: a.host.endswith(ORACLE_DOMAIN) and "/hcmRestApi/" in a.path,
        read_oracle,
        needs_company=True,
        authoritative=True,
        board_of=oracle_board_of,
        board_on_page=oracle_board_on_page,
        board_page=oracle_board_page,
    ),
    BoardFormat(
        "workable",
        lambda a: a.host == WORKABLE_HOST and a.path.startswith("/api/"),
        read_workable,
        needs_company=True,
        authoritative=True,
        board_of=workable_board_of,
    ),
    BoardFormat(
        "gem",
        lambda a: a.host == GEM_API and a.path.startswith(GEM_BOARD),
        read_gem,
        needs_company=True,
        authoritative=True,
        board_of=gem_board_of,
    ),
    BoardFormat(
        "rippling",
        lambda a: a.host == RIPPLING_HOST and bool(RIPPLING_BOARD.fullmatch(a.path)),
        read_rippling,
        needs_company=True,
        authoritative=True,
        board_of=rippling_board_of,
        board_on_page=rippling_board_on_page,
    ),
    # Avature serves on tenant hosts of its own and on employers' domains,
    # where its search page's path is the marker.
    BoardFormat(
        "avature",
        lambda a: is_avature_listing(a.host, a.path),
        read_avature,
        needs_company=True,
        authoritative=True,
        board_of=avature_board_of,
    ),
    BoardFormat(
        "taleo",
        lambda a: a.host.endswith(TALEO_DOMAIN) and bool(TALEO_SECTION.match(a.path)),
        read_taleo,
        needs_company=True,
        authoritative=True,
        board_of=taleo_board_of,
    ),
    # Taleo Business Edition: a career site's RSS feed on its data center's
    # host; the tenant is the feed's `org` and `cws` query.
    BoardFormat(
        "taleo_business",
        lambda a: a.host.endswith(TBE_DOMAIN) and bool(TBE_FEED.fullmatch(a.path)),
        read_taleo_business,
        needs_company=True,
        authoritative=True,
        board_of=taleo_business_board_of,
    ),
    BoardFormat(
        "ukg",
        lambda a: bool(UKG_HOST.fullmatch(a.host) and UKG_SEARCH.fullmatch(a.path)),
        read_ukg,
        needs_company=True,
        authoritative=True,
        board_of=ukg_board_of,
    ),
    BoardFormat(
        "apple",
        lambda a: a.host == "jobs.apple.com" and a.path.startswith("/api/"),
        read_apple,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "bytedance",
        lambda a: a.host in BYTEDANCE_HOSTS and a.path == BYTEDANCE_SEARCH,
        read_bytedance,
        needs_company=True,
        authoritative=True,
    ),
    # An iCIMS portal can use any tenant subdomain. Its search path identifies it.
    BoardFormat(
        "icims",
        lambda a: a.host.endswith(f".{ICIMS_DOMAIN}") and a.path.rstrip("/") == ICIMS_SEARCH,
        read_icims,
        needs_company=True,
        authoritative=True,
        board_of=icims_board_of,
    ),
    # Jibe runs on employer domains. Only its API path identifies the format.
    BoardFormat("jibe", lambda a: a.path.rstrip("/") == "/api/jobs", read_jibe, authoritative=True),
    BoardFormat(
        "ibm",
        lambda a: a.host == "www-api.ibm.com" and a.path == "/search/api/v2",
        read_ibm,
        needs_company=True,
        authoritative=True,
        text_needs_browser=True,
    ),
    BoardFormat(
        "goldman",
        lambda a: a.host == "api-higher.gs.com" and a.path == "/gateway/api/v1/graphql",
        read_goldman,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "amazon",
        lambda a: a.host == "www.amazon.jobs" and a.path.endswith("/search.json"),
        read_amazon,
        needs_company=True,
        authoritative=True,
    ),
    # One feed of every posting. Its rows name Google, YouTube or DeepMind,
    # all hired through Google's careers site, so the source names the company.
    BoardFormat(
        "google",
        lambda a: (
            a.host == "www.google.com" and a.path == "/about/careers/applications/jobs/feed.xml"
        ),
        read_google,
        needs_company=True,
        authoritative=True,
    ),
    # One Indeed-style XML feed of every posting, held to the count its list
    # page states. The site is Cognizant's own build, so its host is the mark.
    BoardFormat(
        "cognizant",
        lambda a: a.host == COGNIZANT_HOST and bool(COGNIZANT_FEED.fullmatch(a.path)),
        read_cognizant,
        needs_company=True,
        authoritative=True,
    ),
    # One server-rendered page of every role, held to the count it states.
    BoardFormat(
        "shopify",
        lambda a: a.host == SHOPIFY_HOST and a.path.rstrip("/") == SHOPIFY_JOBS,
        read_shopify,
        needs_company=True,
        authoritative=True,
    ),
    # EOG's SmartSearch portal: one page of every opening, no count.
    BoardFormat(
        "eog",
        lambda a: a.host == EOG_HOST and a.path.lower() == EOG_SEARCH,
        read_eog,
        needs_company=True,
        authoritative=True,
    ),
    # SuccessFactors Career Site Builder also runs on employer domains.
    BoardFormat(
        "successfactors",
        lambda a: a.path == "/services/rss/job/",
        read_successfactors,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "successfactors_portal",
        lambda a: is_successfactors_portal(a.host, a.path),
        read_successfactors_portal,
        needs_company=True,
        authoritative=True,
        board_of=successfactors_portal_board_of,
    ),
    # Eightfold's listing path is the marker across its tenant domains.
    BoardFormat(
        "eightfold",
        lambda a: a.path.rstrip("/") in (EIGHTFOLD_PCSX, EIGHTFOLD_V2),
        read_eightfold,
        needs_company=True,
        authoritative=True,
        board_of=eightfold_board_of,
    ),
    BoardFormat(
        "adp",
        lambda a: a.host in ADP_HOSTS and a.path == ADP_REQUISITIONS,
        read_adp,
        needs_company=True,
        authoritative=True,
        board_of=adp_board_of,
    ),
    # ADP Recruiting Management's career sites; the listings URL is the
    # site's page, /<site>/cx or /<site>, whose configuration hands out the
    # search's token.
    BoardFormat(
        "adp_myjobs",
        lambda a: (
            a.host == MYJOBS_HOST
            and bool(MYJOBS_SITE.fullmatch(a.path))
            and bool(MYJOBS_PAGE.fullmatch(a.path))
        ),
        read_adp_myjobs,
        needs_company=True,
        authoritative=True,
        board_of=adp_myjobs_board_of,
    ),
    # Sitecore Search's Discover API, on Sitecore's regional hosts; the
    # listings URL's query names the widget, token endpoint and locale.
    BoardFormat(
        "sitecore_search",
        lambda a: bool(SITECORE_HOST.fullmatch(a.host) and SITECORE_SEARCH.fullmatch(a.path)),
        read_sitecore_search,
        needs_company=True,
        authoritative=True,
    ),
    # BrassRing runs on sjobs.brassring.com and employer hosts (jobs.ubs.com).
    BoardFormat(
        "brassring",
        lambda a: a.path.lower() == "/tgnewui/search/home/home",
        read_brassring,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "paylocity",
        lambda a: a.host == PAYLOCITY_HOST and bool(PAYLOCITY_BOARD.fullmatch(a.path)),
        read_paylocity,
        needs_company=True,
        authoritative=True,
        board_of=paylocity_board_of,
    ),
    # AcquireTM: a tenant's career center home page, whose grid pages by
    # posting its own form back.
    BoardFormat(
        "acquiretm",
        lambda a: acquiretm_tenant(a.host) is not None and a.path.lower() == ACQUIRETM_HOME,
        read_acquiretm,
        needs_company=True,
        authoritative=True,
        board_of=acquiretm_board_of,
    ),
    # Oleeo job boards, on <tenant>.tal.net; the listings URL is a board's
    # Atom feed, held to the count its search list states.
    BoardFormat(
        "oleeo",
        lambda a: oleeo_tenant(a.host) is not None and bool(OLEEO_FEED.fullmatch(a.path)),
        read_oleeo,
        needs_company=True,
        authoritative=True,
        board_of=oleeo_board_of,
    ),
    # Cornerstone OnDemand career sites, on <corp>.csod.com; the listings URL
    # is the site's page, whose context carries the search's token and cloud.
    BoardFormat(
        "csod",
        lambda a: csod_corp(a.host) is not None and bool(CSOD_PAGE.fullmatch(a.path)),
        read_csod,
        needs_company=True,
        authoritative=True,
        board_of=csod_board_of,
    ),
    BoardFormat(
        "jazzhr",
        lambda a: a.host == JAZZHR_HOST and a.path.startswith(JAZZHR_FEED),
        read_jazzhr,
        needs_company=True,
        authoritative=True,
        board_of=jazzhr_board_of,
    ),
    BoardFormat(
        "jobvite",
        lambda a: a.host == JOBVITE_HOST and bool(JOBVITE_BOARD.fullmatch(a.path)),
        read_jobvite,
        needs_company=True,
        authoritative=True,
        board_of=jobvite_board_of,
    ),
    BoardFormat(
        "keka",
        lambda a: a.path == KEKA_CAREERS and bool(keka_board_of(f"https://{a.host}{a.path}")),
        read_keka,
        needs_company=True,
        authoritative=True,
        board_of=keka_board_of,
    ),
    BoardFormat(
        "bamboohr",
        lambda a: a.host.endswith(f".{BAMBOOHR_DOMAIN}") and a.path == BAMBOOHR_LIST,
        read_bamboohr,
        needs_company=True,
        authoritative=True,
        board_of=bamboohr_board_of,
        text_needs_browser=True,
    ),
    BoardFormat(
        "pinpoint",
        lambda a: a.host.endswith(f".{PINPOINT_DOMAIN}") and a.path == PINPOINT_FEED,
        read_pinpoint,
        needs_company=True,
        authoritative=True,
        board_of=pinpoint_board_of,
    ),
    # SelectMinds (Oracle Taleo Social Sourcing): the tenant's search page,
    # which names the search its pages walk.
    BoardFormat(
        "selectminds",
        lambda a: a.host.endswith(f".{SELECTMINDS_DOMAIN}") and a.path == SELECTMINDS_SEARCH,
        read_selectminds,
        needs_company=True,
        authoritative=True,
        board_of=selectminds_board_of,
    ),
    BoardFormat(
        "breezy",
        lambda a: a.host.endswith(f".{BREEZY_DOMAIN}") and a.path == BREEZY_FEED,
        read_breezy,
        needs_company=True,
        authoritative=True,
        board_of=breezy_board_of,
    ),
    # A Teamtailor career site on the employer's own domain serves its feed
    # at the same path, so the path is the marker on any host; the reader
    # refuses a feed that is not Teamtailor's.
    BoardFormat(
        "teamtailor",
        lambda a: a.path == TEAMTAILOR_FEED,
        read_teamtailor,
        needs_company=True,
        authoritative=True,
        board_of=teamtailor_board_of,
        board_on_page=teamtailor_board_on_page,
        board_page=teamtailor_board_page,
    ),
    BoardFormat(
        "pageup",
        lambda a: a.host == PAGEUP_HOST and bool(PAGEUP_FEED.fullmatch(a.path)),
        read_pageup,
        needs_company=True,
        authoritative=True,
        board_of=pageup_board_of,
    ),
    BoardFormat(
        "recruiterflow",
        lambda a: a.host == RECRUITERFLOW_HOST and bool(RECRUITERFLOW_JOBS.fullmatch(a.path)),
        read_recruiterflow,
        needs_company=True,
        authoritative=True,
        board_of=recruiterflow_board_of,
    ),
    BoardFormat(
        "hibob",
        lambda a: a.host.endswith(f".{HIBOB_DOMAIN}") and a.path.rstrip("/") == HIBOB_JOB_ADS,
        read_hibob,
        needs_company=True,
        authoritative=True,
        board_of=hibob_board_of,
    ),
    BoardFormat(
        "manatal",
        lambda a: a.host == MANATAL_API_HOST and bool(MANATAL_JOBS.fullmatch(a.path)),
        read_manatal,
        needs_company=True,
        authoritative=True,
        board_of=manatal_board_of,
    ),
    BoardFormat(
        "kula",
        lambda a: a.host == KULA_HOST and bool(KULA_BOARD.fullmatch(a.path)),
        read_kula,
        needs_company=True,
        authoritative=True,
        board_of=kula_board_of,
    ),
    BoardFormat(
        "recruitee",
        lambda a: (
            a.host.endswith(f".{RECRUITEE_DOMAIN}") and a.path.rstrip("/") == RECRUITEE_OFFERS
        ),
        read_recruitee,
        needs_company=True,
        authoritative=True,
        board_of=recruitee_board_of,
    ),
    BoardFormat(
        "personio",
        lambda a: bool(PERSONIO_HOST.fullmatch(a.host)) and a.path == PERSONIO_FEED,
        read_personio,
        needs_company=True,
        authoritative=True,
        board_of=personio_board_of,
    ),
    BoardFormat(
        "homerun",
        lambda a: a.host == HOMERUN_FEED_HOST and bool(HOMERUN_FEED.fullmatch(a.path)),
        read_homerun,
        needs_company=True,
        authoritative=True,
        board_of=homerun_board_of,
    ),
    BoardFormat(
        "paycom",
        lambda a: a.host == PAYCOM_HOST and bool(PAYCOM_BOARD.fullmatch(a.path)),
        read_paycom,
        needs_company=True,
        authoritative=True,
        board_of=paycom_board_of,
        text_needs_browser=True,
    ),
    BoardFormat(
        "applicantpro",
        lambda a: (
            a.host.endswith(tuple(f".{domain}" for domain in APPLICANTPRO_DOMAINS))
            and bool(APPLICANTPRO_LIST.fullmatch(a.path))
        ),
        read_applicantpro,
        needs_company=True,
        authoritative=True,
        board_of=applicantpro_board_of,
        board_on_page=applicantpro_board_on_page,
        text_needs_browser=True,
    ),
    BoardFormat(
        "dayforce",
        lambda a: a.host == DAYFORCE_HOST and bool(DAYFORCE_BOARD.fullmatch(a.path)),
        read_dayforce,
        needs_company=True,
        authoritative=True,
        board_of=dayforce_board_of,
    ),
    BoardFormat(
        "hirebridge",
        lambda a: a.host == HIREBRIDGE_API and a.path == HIREBRIDGE_LIST,
        read_hirebridge,
        needs_company=True,
        authoritative=True,
        board_of=hirebridge_board_of,
    ),
    BoardFormat(
        "dover",
        lambda a: (
            a.host == DOVER_HOST
            and bool(DOVER_JOBS.fullmatch(a.path) or DOVER_BY_SLUG.fullmatch(a.path))
        ),
        read_dover,
        needs_company=True,
        authoritative=True,
        board_of=dover_board_of,
        text_needs_browser=True,
    ),
    BoardFormat(
        "gusto",
        lambda a: a.host == GUSTO_HOST and bool(GUSTO_BOARD.fullmatch(a.path)),
        read_gusto,
        needs_company=True,
        authoritative=True,
        board_of=gusto_board_of,
        board_on_page=gusto_board_on_page,
    ),
    BoardFormat(
        "trinet",
        lambda a: a.host == TRINET_HOST and bool(TRINET_BOARD.fullmatch(a.path)),
        read_trinet,
        needs_company=True,
        authoritative=True,
        board_of=trinet_board_of,
    ),
    BoardFormat(
        "jobscore",
        lambda a: a.host == JOBSCORE_HOST and bool(JOBSCORE_FEED.fullmatch(a.path)),
        read_jobscore,
        needs_company=True,
        authoritative=True,
        board_of=jobscore_board_of,
    ),
    BoardFormat(
        "comeet",
        lambda a: a.host == COMEET_HOST and bool(COMEET_BOARD.fullmatch(a.path)),
        read_comeet,
        needs_company=True,
        authoritative=True,
        board_of=comeet_board_of,
        text_needs_browser=True,
    ),
    BoardFormat(
        "careerplug",
        lambda a: careerplug_tenant(a.host) is not None and a.path == CAREERPLUG_LIST,
        read_careerplug,
        needs_company=True,
        authoritative=True,
        board_of=careerplug_board_of,
    ),
    BoardFormat(
        "clearcompany",
        lambda a: a.host == CLEARCOMPANY_API and bool(CLEARCOMPANY_LIST.fullmatch(a.path)),
        read_clearcompany,
        needs_company=True,
        authoritative=True,
        board_of=clearcompany_board_of,
        board_on_page=clearcompany_board_on_page,
    ),
    BoardFormat(
        "harri",
        lambda a: (
            a.host == HARRI_GATEWAY
            and a.path.startswith(HARRI_PROFILE)
            and bool(HARRI_SLUG.fullmatch(a.path.removeprefix(HARRI_PROFILE)))
        ),
        read_harri,
        needs_company=True,
        authoritative=True,
        board_of=harri_board_of,
        text_needs_browser=True,
    ),
    BoardFormat(
        "zoho",
        lambda a: a.host.endswith(tuple(f".{d}" for d in ZOHO_DOMAINS)) and a.path == ZOHO_LIST,
        read_zoho,
        needs_company=True,
        authoritative=True,
        board_of=zoho_board_of,
    ),
    BoardFormat(
        "recruitcrm",
        lambda a: (
            a.host == RECRUITCRM_HOST
            and len(url_segments(a.path)) == 2
            and url_segments(a.path)[0] == RECRUITCRM_SITE
        ),
        read_recruitcrm,
        needs_company=True,
        authoritative=True,
        board_of=recruitcrm_board_of,
        text_needs_browser=True,
    ),
    BoardFormat(
        "freshteam",
        lambda a: a.host.endswith(f".{FRESHTEAM_DOMAIN}") and a.path == FRESHTEAM_FEED,
        read_freshteam,
        needs_company=True,
        authoritative=True,
        board_of=freshteam_board_of,
    ),
    BoardFormat(
        "paycor",
        lambda a: a.host == PAYCOR_HOST and a.path == PAYCOR_FEED,
        read_paycor,
        needs_company=True,
        authoritative=True,
        board_of=paycor_board_of,
    ),
    # A TalentLyft board is its tenant host's root, so the host is the marker.
    BoardFormat(
        "talentlyft",
        lambda a: a.host.endswith(f".{TALENTLYFT_DOMAIN}") and a.path == "/",
        read_talentlyft,
        needs_company=True,
        authoritative=True,
        board_of=talentlyft_board_of,
    ),
    BoardFormat(
        "join",
        lambda a: (
            a.host == JOIN_HOST
            and len(url_segments(a.path)) == 2
            and url_segments(a.path)[0] == JOIN_COMPANIES
        ),
        read_join,
        needs_company=True,
        authoritative=True,
        board_of=join_board_of,
    ),
    BoardFormat(
        "curately",
        lambda a: (
            a.host == CURATELY_HOST
            and len(url_segments(a.path)) == 2
            and url_segments(a.path)[1] == CURATELY_SEARCH
        ),
        read_curately,
        needs_company=True,
        authoritative=True,
        board_of=curately_board_of,
    ),
    # Coveo serves from employers' own hosts on paths they chose, and only the
    # careers page's body says Coveo, so the format names each careers page
    # known to carry its configuration (boards.coveo.COVEO_PAGES).
    BoardFormat(
        "coveo",
        lambda a: is_coveo_page(a.host, a.path),
        read_coveo,
        needs_company=True,
        authoritative=True,
    ),
    # A YC company's jobs page: its rows name the company.
    BoardFormat(
        "ycombinator",
        lambda a: a.host == YC_HOST and bool(YC_BOARD.fullmatch(a.path)),
        read_ycombinator,
        authoritative=True,
        board_of=ycombinator_board_of,
        employer_site=ycombinator_employer_site,
    ),
    # Radancy runs on employer domains. Its search call's path is the marker.
    BoardFormat(
        "radancy",
        lambda a: bool(RADANCY_SEARCH.fullmatch(a.path)),
        read_radancy,
        needs_company=True,
        authoritative=True,
    ),
    # Paradox career sites run on employer domains. The list's first page,
    # /jobs/page/1, is the marker: /jobs alone is every careers site's.
    BoardFormat(
        "paradox",
        lambda a: a.path == PARADOX_FIRST_PAGE,
        read_paradox,
        needs_company=True,
        authoritative=True,
        board_on_page=paradox_board_on_page,
    ),
    # Phenom runs on employer domains. Its search page path is the marker.
    BoardFormat(
        "phenom",
        lambda a: bool(PHENOM_SEARCH.match(a.path)),
        read_phenom,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat("markdown", lambda a: a.path.endswith(".md"), read_markdown),
)
# Every URL no format matches: the community lists' JSON feeds, Airtable and
# Jobright, which prove no closure.
SHEET_ERA = BoardFormat("sheet_era", lambda a: True, None)


def format_for_url(url: str) -> BoardFormat:
    """The first format in `FORMATS` that accepts the URL, else `SHEET_ERA`."""
    address = ListingAddress.from_url(url)
    return next(
        (board_format for board_format in FORMATS if board_format.matches(address)), SHEET_ERA
    )


def kind(url: str) -> str:
    """The listing format selected by a source URL."""
    return format_for_url(url).name


# The formats each of ingest's rules applies to, by stored name.
NEEDS_COMPANY = frozenset(
    board_format.name for board_format in FORMATS if board_format.needs_company
)
AUTHORITATIVE = frozenset(
    board_format.name for board_format in FORMATS if board_format.authoritative
)
TEXT_NEEDS_BROWSER = frozenset(
    board_format.name for board_format in FORMATS if board_format.text_needs_browser
)


def fetch_listings(
    url: str, company: str | None = None, *, time_zone: str = "UTC"
) -> list[JobPosting]:
    """Every posting a source's listings URL lists, read by its format's
    reader. Raises `PartialPull` when the reader could not prove it saw
    every posting, and `BoardNotFound` when the platform says the board does
    not exist. `time_zone` is the instance's, for the fallback readers
    of sites that format dates in the reader's zone."""
    board_format = format_for_url(url)
    if board_format.reader is None:
        return fetch_job_postings(url, time_zone)
    company = (company or "").strip()
    # The source's company is the only company these rows get. Fetched without
    # one, every posting is stored nameless and the pull reads as a success:
    # 884 Lever and Ashby sources inserted without one on 2026-09-12 left
    # 71,070 nameless jobs by 2026-11-01. Failing the pull puts the source on
    # the failure path, which ends on the sources_switched_off warning.
    if board_format.needs_company and not company:
        raise ValueError(f"a {board_format.name} board names no company; set the source's company")
    postings = board_format.reader(url, company)
    # Debug: the pull's own summary (tasks.ingest) and its task progress carry
    # the count.
    logger.debug(f"Fetched {len(postings)} postings from {url}")
    return postings


# A failed pull keeps only its error's message (tasks.error), and a pull that
# raised `BoardNotFound` begins it with BOARD_NOT_FOUND. Readers of failed
# pulls tell those apart with these: `is_board_not_found` for one recorded
# error, BOARD_NOT_FOUND_LIKE for a LIKE over the tasks table.
BOARD_NOT_FOUND_LIKE = f"{BOARD_NOT_FOUND}:%"


def is_board_not_found(error: str | None) -> bool:
    """Whether a failed pull's recorded error is a `BoardNotFound`."""
    return bool(error and error.startswith(f"{BOARD_NOT_FOUND}:"))
