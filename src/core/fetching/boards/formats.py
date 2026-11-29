"""Board format identity and the rules attached to each listing format."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlparse

from core.fetching.ats.adp import ADP_HOSTS, ADP_REQUISITIONS
from core.fetching.boards.adp import _adp, adp_board_of
from core.fetching.boards.amazon import _amazon
from core.fetching.boards.apple import _apple
from core.fetching.boards.applicantpro import (
    APPLICANTPRO_DOMAINS,
    APPLICANTPRO_LIST,
    _applicantpro,
    applicantpro_board_of,
    applicantpro_board_on_page,
)
from core.fetching.boards.ashby import ASHBY_API, _ashby, ashby_board_of
from core.fetching.boards.avature import _avature
from core.fetching.boards.bamboohr import (
    BAMBOOHR_DOMAIN,
    BAMBOOHR_LIST,
    _bamboohr,
    bamboohr_board_of,
)
from core.fetching.boards.brassring import _brassring
from core.fetching.boards.breezy import BREEZY_DOMAIN, BREEZY_FEED, _breezy, breezy_board_of
from core.fetching.boards.bytedance import _BYTEDANCE_HOSTS, _BYTEDANCE_SEARCH, _bytedance
from core.fetching.boards.careerplug import (
    CAREERPLUG_LIST,
    _careerplug,
    careerplug_board_of,
    careerplug_tenant,
)
from core.fetching.boards.clearcompany import (
    CLEARCOMPANY_API,
    CLEARCOMPANY_LIST,
    _clearcompany,
    clearcompany_board_of,
    clearcompany_board_on_page,
)
from core.fetching.boards.comeet import COMEET_BOARD, COMEET_HOST, _comeet, comeet_board_of
from core.fetching.boards.common import Board, url_segments
from core.fetching.boards.curately import (
    CURATELY_HOST,
    CURATELY_SEARCH,
    _curately,
    curately_board_of,
)
from core.fetching.boards.dayforce import (
    DAYFORCE_BOARD,
    DAYFORCE_HOST,
    _dayforce,
    dayforce_board_of,
)
from core.fetching.boards.dover import (
    DOVER_BY_SLUG,
    DOVER_HOST,
    DOVER_JOBS,
    _dover,
    dover_board_of,
)
from core.fetching.boards.eightfold import _eightfold, eightfold_board_of
from core.fetching.boards.freshteam import (
    FRESHTEAM_DOMAIN,
    FRESHTEAM_FEED,
    _freshteam,
    freshteam_board_of,
)
from core.fetching.boards.gem import GEM_API, GEM_BOARD, _gem, gem_board_of
from core.fetching.boards.goldman import _goldman
from core.fetching.boards.google import _google
from core.fetching.boards.greenhouse import GREENHOUSE_API, _greenhouse, greenhouse_board_of
from core.fetching.boards.gusto import (
    GUSTO_BOARD,
    GUSTO_HOST,
    _gusto,
    gusto_board_of,
    gusto_board_on_page,
)
from core.fetching.boards.harri import (
    HARRI_GATEWAY,
    HARRI_PROFILE,
    HARRI_SLUG,
    _harri,
    harri_board_of,
)
from core.fetching.boards.hirebridge import (
    HIREBRIDGE_API,
    HIREBRIDGE_LIST,
    _hirebridge,
    hirebridge_board_of,
)
from core.fetching.boards.ibm import _ibm
from core.fetching.boards.icims import ICIMS_DOMAIN, ICIMS_SEARCH, _icims, icims_board_of
from core.fetching.boards.jazzhr import JAZZHR_FEED, JAZZHR_HOST, _jazzhr, jazzhr_board_of
from core.fetching.boards.jibe import _jibe
from core.fetching.boards.jobscore import (
    JOBSCORE_FEED,
    JOBSCORE_HOST,
    _jobscore,
    jobscore_board_of,
)
from core.fetching.boards.jobvite import _JOBVITE_BOARD, JOBVITE_HOST, _jobvite, jobvite_board_of
from core.fetching.boards.join import JOIN_COMPANIES, JOIN_HOST, _join, join_board_of
from core.fetching.boards.lever import LEVER_API, _lever, lever_board_of
from core.fetching.boards.markdown import _markdown
from core.fetching.boards.oracle import _oracle
from core.fetching.boards.pageup import _PAGEUP_FEED, PAGEUP_HOST, _pageup, pageup_board_of
from core.fetching.boards.paycom import PAYCOM_BOARD, PAYCOM_HOST, _paycom, paycom_board_of
from core.fetching.boards.paycor import PAYCOR_FEED, PAYCOR_HOST, _paycor, paycor_board_of
from core.fetching.boards.paylocity import (
    PAYLOCITY_BOARD,
    PAYLOCITY_HOST,
    _paylocity,
    paylocity_board_of,
)
from core.fetching.boards.phenom import _phenom
from core.fetching.boards.pinpoint import (
    PINPOINT_DOMAIN,
    PINPOINT_FEED,
    _pinpoint,
    pinpoint_board_of,
)
from core.fetching.boards.recruitcrm import (
    RECRUITCRM_HOST,
    RECRUITCRM_SITE,
    _recruitcrm,
    recruitcrm_board_of,
)
from core.fetching.boards.recruitee import (
    RECRUITEE_DOMAIN,
    RECRUITEE_OFFERS,
    _recruitee,
    recruitee_board_of,
)
from core.fetching.boards.rippling import (
    _RIPPLING_BOARD,
    RIPPLING_HOST,
    _rippling,
    rippling_board_of,
    rippling_board_on_page,
)
from core.fetching.boards.smartrecruiters import (
    SMARTRECRUITERS_API,
    _smartrecruiters,
    smartrecruiters_board_of,
)
from core.fetching.boards.successfactors import (
    _successfactors,
    _successfactors_portal,
    is_successfactors_portal,
    successfactors_portal_board_of,
)
from core.fetching.boards.talentlyft import TALENTLYFT_DOMAIN, _talentlyft, talentlyft_board_of
from core.fetching.boards.taleo import _TALEO_SECTION, _taleo
from core.fetching.boards.teamtailor import (
    TEAMTAILOR_FEED,
    _teamtailor,
    teamtailor_board_of,
    teamtailor_board_on_page,
)
from core.fetching.boards.trinet import TRINET_BOARD, TRINET_HOST, _trinet, trinet_board_of
from core.fetching.boards.ukg import _UKG_HOST, _UKG_SEARCH, _ukg, ukg_board_of
from core.fetching.boards.workable import WORKABLE_HOST, _workable, workable_board_of
from core.fetching.boards.workday import WORKDAY_DOMAIN, WORKDAY_SEARCH, _workday, workday_board_of
from core.fetching.boards.ycombinator import (
    YC_BOARD,
    YC_HOST,
    _ycombinator,
    ycombinator_board_of,
    ycombinator_employer_site,
)
from core.fetching.boards.zoho import ZOHO_DOMAINS, ZOHO_LIST, _zoho, zoho_board_of
from core.fetching.hosts import EIGHTFOLD_PCSX, EIGHTFOLD_V2, PHENOM_SEARCH
from core.fetching.posting import JobPosting


@dataclass(frozen=True, slots=True)
class ListingAddress:
    host: str
    path: str

    @classmethod
    def from_url(cls, url: str) -> ListingAddress:
        parsed = urlparse(url)
        return cls(parsed.netloc.lower(), parsed.path)


@dataclass(frozen=True, slots=True)
class BoardFormat:
    """One listing format's identity, fetcher, and source/closure rules."""

    name: str
    matches: Callable[[ListingAddress], bool]
    fetcher: Callable[[str, str], list[JobPosting]] | None
    needs_company: bool = field(default=False, kw_only=True)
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
    # For a listing site's page for one company rather than the company's
    # own system: the company's website, as the board's page (its URL and
    # HTML) names it. The resolver looks there for the company's own board
    # before it takes this one.
    employer_site: Callable[[str, str], str | None] | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        if self.needs_company and not self.authoritative:
            raise ValueError(f"{self.name}: a company board must prove a complete pull")


# A company board lists every open posting, so a complete pull can mark absent
# postings unlisted. Aggregator feeds do not prove closure. Taleo, iCIMS,
# Jibe, Eightfold and Avature report a partial pull when completeness fails.
# A board needs its source company when its rows omit the employer or name a
# legal entity or department instead of the employer people search for.
FORMATS = (
    BoardFormat(
        "greenhouse",
        lambda a: a.host == GREENHOUSE_API,
        _greenhouse,
        authoritative=True,
        board_of=greenhouse_board_of,
    ),
    BoardFormat(
        "lever",
        lambda a: a.host in LEVER_API.values(),
        _lever,
        needs_company=True,
        authoritative=True,
        board_of=lever_board_of,
    ),
    BoardFormat(
        "ashby",
        lambda a: a.host == ASHBY_API,
        _ashby,
        needs_company=True,
        authoritative=True,
        board_of=ashby_board_of,
    ),
    BoardFormat(
        "workday",
        lambda a: a.host.endswith(WORKDAY_DOMAIN) and WORKDAY_SEARCH in a.path,
        _workday,
        needs_company=True,
        authoritative=True,
        board_of=workday_board_of,
    ),
    BoardFormat(
        "smartrecruiters",
        lambda a: a.host == SMARTRECRUITERS_API,
        _smartrecruiters,
        authoritative=True,
        board_of=smartrecruiters_board_of,
    ),
    BoardFormat(
        "oracle",
        lambda a: a.host.endswith("oraclecloud.com") and "/hcmRestApi/" in a.path,
        _oracle,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "workable",
        lambda a: a.host == WORKABLE_HOST and a.path.startswith("/api/"),
        _workable,
        needs_company=True,
        authoritative=True,
        board_of=workable_board_of,
    ),
    BoardFormat(
        "gem",
        lambda a: a.host == GEM_API and a.path.startswith(GEM_BOARD),
        _gem,
        needs_company=True,
        authoritative=True,
        board_of=gem_board_of,
    ),
    BoardFormat(
        "rippling",
        lambda a: a.host == RIPPLING_HOST and bool(_RIPPLING_BOARD.fullmatch(a.path)),
        _rippling,
        needs_company=True,
        authoritative=True,
        board_of=rippling_board_of,
        board_on_page=rippling_board_on_page,
    ),
    BoardFormat(
        "avature",
        lambda a: a.host.endswith(".avature.net"),
        _avature,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "taleo",
        lambda a: a.host.endswith(".taleo.net") and bool(_TALEO_SECTION.match(a.path)),
        _taleo,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "ukg",
        lambda a: bool(_UKG_HOST.fullmatch(a.host) and _UKG_SEARCH.fullmatch(a.path)),
        _ukg,
        needs_company=True,
        authoritative=True,
        board_of=ukg_board_of,
    ),
    BoardFormat(
        "apple",
        lambda a: a.host == "jobs.apple.com" and a.path.startswith("/api/"),
        _apple,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "bytedance",
        lambda a: a.host in _BYTEDANCE_HOSTS and a.path == _BYTEDANCE_SEARCH,
        _bytedance,
        needs_company=True,
        authoritative=True,
    ),
    # An iCIMS portal can use any tenant subdomain. Its search path identifies it.
    BoardFormat(
        "icims",
        lambda a: a.host.endswith(f".{ICIMS_DOMAIN}") and a.path.rstrip("/") == ICIMS_SEARCH,
        _icims,
        needs_company=True,
        authoritative=True,
        board_of=icims_board_of,
    ),
    # Jibe runs on employer domains. Only its API path identifies the format.
    BoardFormat("jibe", lambda a: a.path.rstrip("/") == "/api/jobs", _jibe, authoritative=True),
    BoardFormat(
        "ibm",
        lambda a: a.host == "www-api.ibm.com" and a.path == "/search/api/v2",
        _ibm,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "goldman",
        lambda a: a.host == "api-higher.gs.com" and a.path == "/gateway/api/v1/graphql",
        _goldman,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "amazon",
        lambda a: a.host == "www.amazon.jobs" and a.path.endswith("/search.json"),
        _amazon,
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
        _google,
        needs_company=True,
        authoritative=True,
    ),
    # SuccessFactors Career Site Builder also runs on employer domains.
    BoardFormat(
        "successfactors",
        lambda a: a.path == "/services/rss/job/",
        _successfactors,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "successfactors_portal",
        lambda a: is_successfactors_portal(a.host, a.path),
        _successfactors_portal,
        needs_company=True,
        authoritative=True,
        board_of=successfactors_portal_board_of,
    ),
    # Eightfold's listing path is the marker across its tenant domains.
    BoardFormat(
        "eightfold",
        lambda a: a.path.rstrip("/") in (EIGHTFOLD_PCSX, EIGHTFOLD_V2),
        _eightfold,
        needs_company=True,
        authoritative=True,
        board_of=eightfold_board_of,
    ),
    BoardFormat(
        "adp",
        lambda a: a.host in ADP_HOSTS and a.path == ADP_REQUISITIONS,
        _adp,
        needs_company=True,
        authoritative=True,
        board_of=adp_board_of,
    ),
    # BrassRing runs on sjobs.brassring.com and employer hosts (jobs.ubs.com).
    BoardFormat(
        "brassring",
        lambda a: a.path.lower() == "/tgnewui/search/home/home",
        _brassring,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat(
        "paylocity",
        lambda a: a.host == PAYLOCITY_HOST and bool(PAYLOCITY_BOARD.fullmatch(a.path)),
        _paylocity,
        needs_company=True,
        authoritative=True,
        board_of=paylocity_board_of,
    ),
    BoardFormat(
        "jazzhr",
        lambda a: a.host == JAZZHR_HOST and a.path.startswith(JAZZHR_FEED),
        _jazzhr,
        needs_company=True,
        authoritative=True,
        board_of=jazzhr_board_of,
    ),
    BoardFormat(
        "jobvite",
        lambda a: a.host == JOBVITE_HOST and bool(_JOBVITE_BOARD.fullmatch(a.path)),
        _jobvite,
        needs_company=True,
        authoritative=True,
        board_of=jobvite_board_of,
    ),
    BoardFormat(
        "bamboohr",
        lambda a: a.host.endswith(f".{BAMBOOHR_DOMAIN}") and a.path == BAMBOOHR_LIST,
        _bamboohr,
        needs_company=True,
        authoritative=True,
        board_of=bamboohr_board_of,
    ),
    BoardFormat(
        "pinpoint",
        lambda a: a.host.endswith(f".{PINPOINT_DOMAIN}") and a.path == PINPOINT_FEED,
        _pinpoint,
        needs_company=True,
        authoritative=True,
        board_of=pinpoint_board_of,
    ),
    BoardFormat(
        "breezy",
        lambda a: a.host.endswith(f".{BREEZY_DOMAIN}") and a.path == BREEZY_FEED,
        _breezy,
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
        _teamtailor,
        needs_company=True,
        authoritative=True,
        board_of=teamtailor_board_of,
        board_on_page=teamtailor_board_on_page,
    ),
    BoardFormat(
        "pageup",
        lambda a: a.host == PAGEUP_HOST and bool(_PAGEUP_FEED.fullmatch(a.path)),
        _pageup,
        needs_company=True,
        authoritative=True,
        board_of=pageup_board_of,
    ),
    BoardFormat(
        "recruitee",
        lambda a: (
            a.host.endswith(f".{RECRUITEE_DOMAIN}") and a.path.rstrip("/") == RECRUITEE_OFFERS
        ),
        _recruitee,
        needs_company=True,
        authoritative=True,
        board_of=recruitee_board_of,
    ),
    BoardFormat(
        "paycom",
        lambda a: a.host == PAYCOM_HOST and bool(PAYCOM_BOARD.fullmatch(a.path)),
        _paycom,
        needs_company=True,
        authoritative=True,
        board_of=paycom_board_of,
    ),
    BoardFormat(
        "applicantpro",
        lambda a: (
            a.host.endswith(tuple(f".{domain}" for domain in APPLICANTPRO_DOMAINS))
            and bool(APPLICANTPRO_LIST.fullmatch(a.path))
        ),
        _applicantpro,
        needs_company=True,
        authoritative=True,
        board_of=applicantpro_board_of,
        board_on_page=applicantpro_board_on_page,
    ),
    BoardFormat(
        "dayforce",
        lambda a: a.host == DAYFORCE_HOST and bool(DAYFORCE_BOARD.fullmatch(a.path)),
        _dayforce,
        needs_company=True,
        authoritative=True,
        board_of=dayforce_board_of,
    ),
    BoardFormat(
        "hirebridge",
        lambda a: a.host == HIREBRIDGE_API and a.path == HIREBRIDGE_LIST,
        _hirebridge,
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
        _dover,
        needs_company=True,
        authoritative=True,
        board_of=dover_board_of,
    ),
    BoardFormat(
        "gusto",
        lambda a: a.host == GUSTO_HOST and bool(GUSTO_BOARD.fullmatch(a.path)),
        _gusto,
        needs_company=True,
        authoritative=True,
        board_of=gusto_board_of,
        board_on_page=gusto_board_on_page,
    ),
    BoardFormat(
        "trinet",
        lambda a: a.host == TRINET_HOST and bool(TRINET_BOARD.fullmatch(a.path)),
        _trinet,
        needs_company=True,
        authoritative=True,
        board_of=trinet_board_of,
    ),
    BoardFormat(
        "jobscore",
        lambda a: a.host == JOBSCORE_HOST and bool(JOBSCORE_FEED.fullmatch(a.path)),
        _jobscore,
        needs_company=True,
        authoritative=True,
        board_of=jobscore_board_of,
    ),
    BoardFormat(
        "comeet",
        lambda a: a.host == COMEET_HOST and bool(COMEET_BOARD.fullmatch(a.path)),
        _comeet,
        needs_company=True,
        authoritative=True,
        board_of=comeet_board_of,
    ),
    BoardFormat(
        "careerplug",
        lambda a: careerplug_tenant(a.host) is not None and a.path == CAREERPLUG_LIST,
        _careerplug,
        needs_company=True,
        authoritative=True,
        board_of=careerplug_board_of,
    ),
    BoardFormat(
        "clearcompany",
        lambda a: a.host == CLEARCOMPANY_API and bool(CLEARCOMPANY_LIST.fullmatch(a.path)),
        _clearcompany,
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
        _harri,
        needs_company=True,
        authoritative=True,
        board_of=harri_board_of,
    ),
    BoardFormat(
        "zoho",
        lambda a: a.host.endswith(tuple(f".{d}" for d in ZOHO_DOMAINS)) and a.path == ZOHO_LIST,
        _zoho,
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
        _recruitcrm,
        needs_company=True,
        authoritative=True,
        board_of=recruitcrm_board_of,
    ),
    BoardFormat(
        "freshteam",
        lambda a: a.host.endswith(f".{FRESHTEAM_DOMAIN}") and a.path == FRESHTEAM_FEED,
        _freshteam,
        needs_company=True,
        authoritative=True,
        board_of=freshteam_board_of,
    ),
    BoardFormat(
        "paycor",
        lambda a: a.host == PAYCOR_HOST and a.path == PAYCOR_FEED,
        _paycor,
        needs_company=True,
        authoritative=True,
        board_of=paycor_board_of,
    ),
    # A TalentLyft board is its tenant host's root, so the host is the marker.
    BoardFormat(
        "talentlyft",
        lambda a: a.host.endswith(f".{TALENTLYFT_DOMAIN}") and a.path == "/",
        _talentlyft,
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
        _join,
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
        _curately,
        needs_company=True,
        authoritative=True,
        board_of=curately_board_of,
    ),
    # A YC company's jobs page: its rows name the company.
    BoardFormat(
        "ycombinator",
        lambda a: a.host == YC_HOST and bool(YC_BOARD.fullmatch(a.path)),
        _ycombinator,
        authoritative=True,
        board_of=ycombinator_board_of,
        employer_site=ycombinator_employer_site,
    ),
    # Phenom runs on employer domains. Its search page path is the marker.
    BoardFormat(
        "phenom",
        lambda a: bool(PHENOM_SEARCH.match(a.path)),
        _phenom,
        needs_company=True,
        authoritative=True,
    ),
    BoardFormat("markdown", lambda a: a.path.endswith(".md"), _markdown),
)
SHEET_ERA = BoardFormat("sheet_era", lambda a: True, None)


def format_for_url(url: str) -> BoardFormat:
    address = ListingAddress.from_url(url)
    return next(
        (board_format for board_format in FORMATS if board_format.matches(address)), SHEET_ERA
    )
