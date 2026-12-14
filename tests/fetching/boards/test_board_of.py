"""Each format's canonicaliser (`BoardFormat.board_of`): the careers pages,
postings and embeds the switched-off sources stored on 2026-11-28 reduce to
the listings URL the format's own matcher accepts."""

from __future__ import annotations

import pytest

from core.fetching.boards import formats
from core.fetching.boards.rippling import rippling_board_on_page

# (stored URL, format, listings URL, slug). The stored URLs are the shapes the
# switched-off sources held, one or more per format.
CASES = [
    (
        "https://boards.greenhouse.io/andurilindustries/jobs/4802172007",
        "greenhouse",
        "https://boards-api.greenhouse.io/v1/boards/andurilindustries/jobs",
        "andurilindustries",
    ),
    (
        "https://job-boards.greenhouse.io/ClarityAI",
        "greenhouse",
        "https://boards-api.greenhouse.io/v1/boards/clarityai/jobs",
        "clarityai",
    ),
    (
        "https://boards.greenhouse.io/embed/job_board/js?for=acme",
        "greenhouse",
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        "acme",
    ),
    (
        "https://jobs.lever.co/palantir/ac978161-6f46-4f6b-ad9e-a258e642751c",
        "lever",
        "https://api.lever.co/v0/postings/palantir?mode=json",
        "palantir",
    ),
    (
        "https://jobs.eu.lever.co/acme",
        "lever",
        "https://api.eu.lever.co/v0/postings/acme?mode=json",
        "acme",
    ),
    (
        "https://jobs.ashbyhq.com/quora/b2462dc7-08d7-4060-8ceb-9a1fa16615fb",
        "ashby",
        "https://api.ashbyhq.com/posting-api/job-board/quora",
        "quora",
    ),
    (
        "https://apply.workable.com/zego/j/BCEAC9B2D1/",
        "workable",
        "https://apply.workable.com/api/v3/accounts/zego/jobs",
        "zego",
    ),
    (
        "https://zego.workable.com/",
        "workable",
        "https://apply.workable.com/api/v3/accounts/zego/jobs",
        "zego",
    ),
    (
        "https://jobs.smartrecruiters.com/BoschGroup/744000147613789",
        "smartrecruiters",
        "https://api.smartrecruiters.com/v1/companies/BoschGroup/postings",
        "BoschGroup",
    ),
    (
        "https://boeing.wd1.myworkdayjobs.com/en-US/EXTERNAL_CAREERS/job/USA---NAS-JRB/",
        "workday",
        "https://boeing.wd1.myworkdayjobs.com/wday/cxs/boeing/EXTERNAL_CAREERS/jobs",
        "boeing/EXTERNAL_CAREERS",
    ),
    # Workday's shared host names the tenant in the path, and the tenant's
    # own host serves the same site.
    (
        "https://wd1.myworkdaysite.com/en-US/recruiting/clorox/Clorox/introduceYourself",
        "workday",
        "https://clorox.wd1.myworkdayjobs.com/wday/cxs/clorox/Clorox/jobs",
        "clorox/Clorox",
    ),
    (
        "https://wd501.myworkdaysite.com/recruiting/syssero/Syssero_External",
        "workday",
        "https://syssero.wd501.myworkdayjobs.com/wday/cxs/syssero/Syssero_External/jobs",
        "syssero/Syssero_External",
    ),
    (
        "https://wd5.myworkdaysite.com/wday/cxs/everestre/careers/jobs",
        "workday",
        "https://everestre.wd5.myworkdayjobs.com/wday/cxs/everestre/careers/jobs",
        "everestre/careers",
    ),
    (
        "https://www.workatastartup.com/companies/bot-md",
        "ycombinator",
        "https://www.ycombinator.com/companies/bot-md/jobs",
        "bot-md",
    ),
    (
        "https://jobs.gem.com/function-health/am9icG9zdDramAtjvaEx5CaiubYzZIC0",
        "gem",
        "https://api.gem.com/job_board/v0/function-health/job_posts/",
        "function-health",
    ),
    (
        "https://nuvitek.pinpointhq.com/#js-careers-jobs-block",
        "pinpoint",
        "https://nuvitek.pinpointhq.com/postings.json",
        "nuvitek",
    ),
    (
        "https://targaresources.referrals.selectminds.com/jobs/general-maintenance-technician-4357",
        "selectminds",
        "https://targaresources.referrals.selectminds.com/jobs/search",
        "targaresources",
    ),
    (
        "https://targaresources.referrals.selectminds.com/jobs/search/1710986/page2",
        "selectminds",
        "https://targaresources.referrals.selectminds.com/jobs/search",
        "targaresources",
    ),
    (
        "https://amphenol-aerospace.acquiretm.com/job_details_clean.aspx?ID=2278",
        "acquiretm",
        "https://amphenol-aerospace.acquiretm.com/home.aspx",
        "amphenol-aerospace",
    ),
    (
        "https://timesmicrowave.acquiretm.com/search_clean.aspx",
        "acquiretm",
        "https://timesmicrowave.acquiretm.com/home.aspx",
        "timesmicrowave",
    ),
    (
        "https://ats.rippling.com/en-CA/loop/jobs",
        "rippling",
        "https://ats.rippling.com/api/v2/board/loop/jobs",
        "loop",
    ),
    (
        "https://ats.rippling.com/theguarantors-open-positions/jobs/40594c89-8739-4809-ba63-e20f0ea5e735",
        "rippling",
        "https://ats.rippling.com/api/v2/board/theguarantors-open-positions/jobs",
        "theguarantors-open-positions",
    ),
    (
        "https://ats.rippling.com/bonusly",
        "rippling",
        "https://ats.rippling.com/api/v2/board/bonusly/jobs",
        "bonusly",
    ),
    (
        "https://api.rippling.com/platform/api/ats/v1/board/redesigncareers/jobs",
        "rippling",
        "https://ats.rippling.com/api/v2/board/redesigncareers/jobs",
        "redesigncareers",
    ),
    (
        "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html"
        "?cid=ecbf2a64-52b7-4778-9d18-6461dbd43f0b&ccId=19000101_000001&type=JS&lang=en_US",
        "adp",
        "https://workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing/v1/"
        "job-requisitions?cid=ecbf2a64-52b7-4778-9d18-6461dbd43f0b",
        "ecbf2a64-52b7-4778-9d18-6461dbd43f0b",
    ),
    (
        "https://phf.tbe.taleo.net/phf02/ats/careers/v2/viewRequisition?org=COSTCO&cws=41&rid=11006",
        "taleo_business",
        "https://phf.tbe.taleo.net/phf02/ats/servlet/Rss?org=COSTCO&cws=41",
        "COSTCO",
    ),
    (
        "https://phf.tbe.taleo.net/phf03/ats/careers/v2/viewRequisition?cws=41&org=NBF1199&rid=11425",
        "taleo_business",
        "https://phf.tbe.taleo.net/phf03/ats/servlet/Rss?org=NBF1199&cws=41",
        "NBF1199",
    ),
    (
        "https://chp.tbe.taleo.net/chp01/ats/careers/jobSearch.jsp?cws=1&org=RI",
        "taleo_business",
        "https://chp.tbe.taleo.net/chp01/ats/servlet/Rss?org=RI&cws=1",
        "RI",
    ),
    (
        "https://phe.tbe.taleo.net/phe03/ats/careers/v2/searchResults?org=ALEXANDRIARE&cws=40",
        "taleo_business",
        "https://phe.tbe.taleo.net/phe03/ats/servlet/Rss?org=ALEXANDRIARE&cws=40",
        "ALEXANDRIARE",
    ),
    (
        "https://myjobs.adp.com/apply/cx/job-details?c=1046545&d=External&reqId=5001243135406",
        "adp_myjobs",
        "https://myjobs.adp.com/apply/cx?c=1046545&d=External",
        "apply",
    ),
    (
        "https://myjobs.adp.com/Sempra/cx/job-listing",
        "adp_myjobs",
        "https://myjobs.adp.com/sempra/cx",
        "sempra",
    ),
    (
        "https://pcctalentacquisitionportal.tal.net/vx/lang-en-GB/mobile-0/appcentre-ext/brand-7/"
        "xf-4529f9c669c1/candidate/jobboard/vacancy/3/adv/?start=100",
        "oleeo",
        "https://pcctalentacquisitionportal.tal.net/vx/mobile-0/appcentre-ext/brand-7/"
        "candidate/jobboard/vacancy/3/feed",
        "pcctalentacquisitionportal",
    ),
    (
        "https://PCCTalentAcquisitionPortal.tal.net/vx/mobile-0/appcentre-1/brand-7/"
        "candidate/jobboard/vacancy/3",
        "oleeo",
        "https://pcctalentacquisitionportal.tal.net/vx/mobile-0/appcentre-1/brand-7/"
        "candidate/jobboard/vacancy/3/feed",
        "pcctalentacquisitionportal",
    ),
    (
        "https://linde.csod.com/ux/ats/careersite/23/home/requisition/35186?c=linde",
        "csod",
        "https://linde.csod.com/ux/ats/careersite/23/home?c=linde",
        "linde",
    ),
    (
        "https://Linde.csod.com/ats/careersite/JobDetails.aspx?id=35186&site=23",
        "csod",
        "https://linde.csod.com/ux/ats/careersite/23/home?c=linde",
        "linde",
    ),
    (
        "https://recruiting2.ultipro.com/TRI1026TAGE/JobBoard/ea99d9d7-8281-44bc-8c5b-2dd2b13104b9/"
        "?q=&o=postedDateDesc",
        "ukg",
        "https://recruiting2.ultipro.com/TRI1026TAGE/JobBoard/ea99d9d7-8281-44bc-8c5b-2dd2b13104b9/"
        "JobBoardView/LoadSearchResults",
        "TRI1026TAGE",
    ),
    (
        "https://weyerhaeuser.rec.pro.ukg.net/WEY1001WEYE/JobBoard/29f87a50-a2b7-400b-9a35-308261dedb42/"
        "OpportunityDetail?opportunityId=6b49f306-fe49-4c24-9580-981ad31d3172",
        "ukg",
        "https://weyerhaeuser.rec.pro.ukg.net/WEY1001WEYE/JobBoard/29f87a50-a2b7-400b-9a35-308261dedb42/"
        "JobBoardView/LoadSearchResults",
        "WEY1001WEYE",
    ),
    (
        "https://recruiting.paylocity.com/recruiting/v2/api/feed/jobs/6cb5b6f3-7a3e-4331-b17e-47eb113b0fed",
        "paylocity",
        "https://recruiting.paylocity.com/Recruiting/Jobs/All/6cb5b6f3-7a3e-4331-b17e-47eb113b0fed",
        "6cb5b6f3-7a3e-4331-b17e-47eb113b0fed",
    ),
    (
        "https://recruiting.paylocity.com/Recruiting/PublicLeads/New/be8c528f-de92-49e0-bb94-70b1bc20bc91",
        "paylocity",
        "https://recruiting.paylocity.com/Recruiting/Jobs/All/be8c528f-de92-49e0-bb94-70b1bc20bc91",
        "be8c528f-de92-49e0-bb94-70b1bc20bc91",
    ),
    (
        "https://app.jazz.co/widgets/basic/create/calyxcontainers",
        "jazzhr",
        "https://app.jazz.co/feeds/export/jobs/calyxcontainers",
        "calyxcontainers",
    ),
    (
        "https://spacedynamicslaboratory.applytojob.com/apply/RbPzFtYi1v/GNC-Controls-Engineer",
        "jazzhr",
        "https://app.jazz.co/feeds/export/jobs/spacedynamicslaboratory",
        "spacedynamicslaboratory",
    ),
    (
        "https://jobs.jobvite.com/careers/ciconix/jobs?__jvst=Career%20Site",
        "jobvite",
        "https://jobs.jobvite.com/ciconix/jobs",
        "ciconix",
    ),
    (
        "https://jobs.jobvite.com/exabeam/#openings",
        "jobvite",
        "https://jobs.jobvite.com/exabeam/jobs",
        "exabeam",
    ),
    (
        "https://digacore.bamboohr.com/js/embed.js",
        "bamboohr",
        "https://digacore.bamboohr.com/careers/list",
        "digacore",
    ),
    (
        "https://rcmowers.bamboohr.com/careers/87",
        "bamboohr",
        "https://rcmowers.bamboohr.com/careers/list",
        "rcmowers",
    ),
    (
        "https://review-wave.breezy.hr/embed/js?inline=true&group_by=none",
        "breezy",
        "https://review-wave.breezy.hr/json",
        "review-wave",
    ),
    (
        "https://searchatlas.na.teamtailor.com/",
        "teamtailor",
        "https://searchatlas.na.teamtailor.com/jobs.rss",
        "searchatlas",
    ),
    (
        "https://vincitoyj.teamtailor.com/jobs/2294929-open-application-eu",
        "teamtailor",
        "https://vincitoyj.teamtailor.com/jobs.rss",
        "vincitoyj",
    ),
    (
        "https://cloudnc.careers.hibob.com/jobs/0aa63212-a169-4818-825f-4a04fbfc6a6d",
        "hibob",
        "https://cloudnc.careers.hibob.com/api/job-ad",
        "cloudnc",
    ),
    (
        "https://scimplify.keka.com/careers/jobdetails/44945",
        "keka",
        "https://scimplify.keka.com/careers/",
        "scimplify",
    ),
    (
        "https://jupiter.keka.com/careers",
        "keka",
        "https://jupiter.keka.com/careers/",
        "jupiter",
    ),
    (
        "https://syfe.careers-page.com/jobs/08217a5a-0ae8-4ebf-81b4-eb745d51017e",
        "manatal",
        "https://core.api.manatal.com/open/v3/career-page/syfe/jobs/",
        "syfe",
    ),
    (
        "https://careers-page.com/illinois-policy",
        "manatal",
        "https://core.api.manatal.com/open/v3/career-page/illinois-policy/jobs/",
        "illinois-policy",
    ),
    (
        "https://www.careers-page.com/torq-interface/job/4R746467",
        "manatal",
        "https://core.api.manatal.com/open/v3/career-page/torq-interface/jobs/",
        "torq-interface",
    ),
    (
        "https://recruiterflow.com/nile/jobs-page-widget",
        "recruiterflow",
        "https://recruiterflow.com/nile/jobs",
        "nile",
    ),
    (
        "https://recruiterflow.com/ekkiden/jobs/7139",
        "recruiterflow",
        "https://recruiterflow.com/ekkiden/jobs",
        "ekkiden",
    ),
    (
        "https://careers.kula.ai/alaffia/20076",
        "kula",
        "https://careers.kula.ai/alaffia",
        "alaffia",
    ),
    (
        "https://careers.kula.ai/alaan/64399-product-designer",
        "kula",
        "https://careers.kula.ai/alaan",
        "alaan",
    ),
    (
        "https://soundboks.recruitee.com/",
        "recruitee",
        "https://soundboks.recruitee.com/api/offers/",
        "soundboks",
    ),
    (
        "https://ailylabs.jobs.personio.com/",
        "personio",
        "https://ailylabs.jobs.personio.com/xml",
        "ailylabs",
    ),
    (
        "https://planqc-gmbh.jobs.personio.de/job/1327268?language=en",
        "personio",
        "https://planqc-gmbh.jobs.personio.de/xml",
        "planqc-gmbh",
    ),
    (
        "https://gradium.homerun.co/account-executive",
        "homerun",
        "https://feed.homerun.co/gradium",
        "gradium",
    ),
    (
        "https://jobs.homerun.co/",
        "homerun",
        "https://feed.homerun.co/jobs",
        "jobs",
    ),
    (
        "https://careers-entarian.icims.com/jobs/intro?hashed=-625979001",
        "icims",
        "https://careers-entarian.icims.com/jobs/search",
        "careers-entarian",
    ),
    (
        "https://career8.successfactors.com/careers?company=S003808746P",
        "successfactors_portal",
        "https://career8.successfactors.com/career?company=S003808746P",
        "S003808746P",
    ),
    (
        "https://amgen.eightfold.ai/careers/join?domain=amgen.com&jtn_form_id=GeneralTNF",
        "eightfold",
        "https://amgen.eightfold.ai/api/pcsx/search?domain=amgen.com",
        "amgen.com",
    ),
    (
        "https://careers.pageuppeople.com/513/cw/en-us/job/494187",
        "pageup",
        "https://careers.pageuppeople.com/513/cw/en-us/rss",
        "513",
    ),
    # Oracle Recruiting: a candidate experience page or a posting names its
    # site by number (2026-12-14: Fortinet's CX_2001, American Express's CX_1).
    (
        "https://edel.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001",
        "oracle",
        "https://edel.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/"
        "recruitingCEJobRequisitions?siteNumber=CX_2001",
        "edel/CX_2001",
    ),
    (
        "https://egug.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/25025473",
        "oracle",
        "https://egug.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/"
        "recruitingCEJobRequisitions?siteNumber=CX_1",
        "egug/CX_1",
    ),
    # Taleo: any page of a careersection reduces to that section's search
    # (2026-12-14).
    (
        "https://uhg.taleo.net/careersection/10000/mysubmissions.ftl?lang=en",
        "taleo",
        "https://uhg.taleo.net/careersection/10000/jobsearch.ftl?lang=en",
        "uhg/10000",
    ),
    (
        "https://weyerhaeuser.taleo.net/careersection/10000/joblist.ftl",
        "taleo",
        "https://weyerhaeuser.taleo.net/careersection/10000/jobsearch.ftl?lang=en",
        "weyerhaeuser/10000",
    ),
    (
        "https://textron.taleo.net/careersection/textron/jobdetail.ftl?job=338801&lang=en&portal=101430233",
        "taleo",
        "https://textron.taleo.net/careersection/textron/jobsearch.ftl?lang=en&portal=101430233",
        "textron/textron",
    ),
]

# URLs a format's matcher accepts that are not its listings page: Avature
# reads any page of a tenant's avature.net host, but a portal's sign-in page,
# its root and a posting reduce to its search, and a filtered search to the
# whole one (2026-12-14). The resolver reduces these before it pulls them.
READER_PAGES = [
    (
        "https://jackhenry.avature.net/careers/Login",
        "avature",
        "https://jackhenry.avature.net/careers/SearchJobs",
        "jackhenry",
    ),
    (
        "https://delta.avature.net/talentcommunities/",
        "avature",
        "https://delta.avature.net/talentcommunities/SearchJobs",
        "delta",
    ),
    (
        "https://westrockta.avature.net/en_US/careers/SearchJobs/?1331=4732336&1331_format=779"
        "&listFilterMode=1&folderRecordsPerPage=10&",
        "avature",
        "https://westrockta.avature.net/en_US/careers/SearchJobs",
        "westrockta",
    ),
    (
        "https://bloomberg.avature.net/careers/JobDetail/Senior-Engineer/12345",
        "avature",
        "https://bloomberg.avature.net/careers/SearchJobs",
        "bloomberg",
    ),
    (
        "https://careers.lululemon.com/en_US/careers/SearchJobs/?jobOffset=10",
        "avature",
        "https://careers.lululemon.com/en_US/careers/SearchJobs",
        "careers.lululemon.com",
    ),
]


@pytest.mark.parametrize("url, name, listings_url, slug", CASES)
def test_a_stored_url_reduces_to_its_formats_listings_url(url, name, listings_url, slug):
    board_format = next(f for f in formats.FORMATS if f.name == name)
    assert board_format.board_of is not None
    board = board_format.board_of(url)[0]
    assert (board.listings_url, board.slug) == (listings_url, slug)
    # The stored URL is no reader's, and the reduced one is this format's.
    assert formats.kind(url) == "sheet_era"
    assert formats.kind(board.listings_url) == name


@pytest.mark.parametrize("url, name, listings_url, slug", READER_PAGES)
def test_a_page_the_reader_matches_reduces_to_its_listings_url(url, name, listings_url, slug):
    board_format = next(f for f in formats.FORMATS if f.name == name)
    assert board_format.board_of is not None
    board = board_format.board_of(url)[0]
    assert (board.listings_url, board.slug) == (listings_url, slug)
    assert formats.kind(url) == formats.kind(board.listings_url) == name


@pytest.mark.parametrize("url, name, listings_url, slug", CASES + READER_PAGES)
def test_a_listings_url_reduces_to_itself(url, name, listings_url, slug):
    board_format = next(f for f in formats.FORMATS if f.name == name)
    assert board_format.board_of is not None
    assert board_format.board_of(listings_url)[0].listings_url == listings_url


def test_an_eightfold_tenant_is_tried_in_both_generations():
    (eightfold,) = [f for f in formats.FORMATS if f.name == "eightfold"]
    assert eightfold.board_of is not None
    assert [
        b.listings_url
        for b in eightfold.board_of("https://ngc.eightfold.ai/careers?domain=ngc.com")
    ] == [
        "https://ngc.eightfold.ai/api/pcsx/search?domain=ngc.com",
        "https://ngc.eightfold.ai/api/apply/v2/jobs?domain=ngc.com",
    ]
    # The domain is not the host's: without it the page names no tenant.
    assert eightfold.board_of("https://ngc.eightfold.ai/careerhub") == ()


@pytest.mark.parametrize(
    "url",
    [
        # Platform pages that name no tenant, from the switched-off sources.
        "https://app.teamtailor.com/companies/CoiP51vV6JY@na/dashboard",
        "https://www.teamtailor.com/?utm_campaign=poweredby",
        "https://recruitee.com",
        "https://www.personio.com/careers/",
        "https://jobs.personio.com/",
        "https://www.homerun.co/",
        "https://cdn.homerun.co/49753/ghost-logo.png",
        "https://404.homerun.co/working_at/quaderno",
        "https://feed.homerun.co/ghost_atom_6a6e2fa1.xml",
        "https://www.hibob.com/de/platform/finance/",
        "https://careers.hibob.com/",
        "https://www.keka.com/careers/",
        # A tenant's HR app, not its careers page.
        "https://jupiter.keka.com/#/login",
        "https://www.careers-page.com/",
        "https://app.manatal.com/login",
        "https://recruiterflow.com/glossary/ats",
        "https://recruiterflow.com/api/careers/social/image?company=nile",
        "https://careers.kula.ai/",
        "https://api.kula.ai/v1/job-boards/job-posts?limit=100",
        "https://app.jazz.co",
        "https://info.jazzhr.com/job-seekers.html",
        "https://workforcenow.adp.com/mascsr/default/mdf/recwebcomponents/recruitment/main-config/recruitment.js",
        "https://n31.ultipro.com/Login.aspx",
        "https://access.paylocity.com/?ReturnUrl=%2FSignIn",
        "https://recruiting.paylocity.com/Recruiting/Jobs/Details/4365966",
        "https://performancemanager4.successfactors.com/verp/vmod_v1/ui/extlib/jquery_3.5.1/jquery.js",
        "https://www.bamboohr.com/",
        "https://referrals.selectminds.com/jobs/search",
        "https://www.acquiretm.com",
        "https://cdn.acquiretm.com/assets/Did You Know/22-088_EEOC_KnowYourRights_10_20.pdf",
        "https://boards.greenhouse.io/embed/job_board/js",
        "https://jobs.lever.co/",
        "https://www.ycombinator.com/jobs",
        "https://www.myworkdaysite.com/",
        "https://wd5.myworkdaysite.com/en-US/recruiting/sysco",
        "https://wd5.myworkdaysite.com/en-US/careers/sysco/syscocareers",
        # A TBE page that names no career site, and TBE's own error pages.
        "https://phe.tbe.taleo.net/phe03/ats/careers/v2/searchResults?org=ALEXANDRIARE",
        "https://phe.tbe.taleo.net/errorpages/page_not_found_404.html.en",
        "https://phe.tbe.taleo.net/dispatcher/servlet/DispatcherServlet?org=VPH&cws=42",
        "https://pcctalentacquisitionportal.tal.net/vx/mobile-0/appcentre-ext/brand-7/candidate/"
        "so/pm/1/pl/3/opp/25568-Quality-Director/en-GB",
        "https://www.tal.net/vx/candidate/jobboard/vacancy/3/feed",
        "https://www.csod.com/ux/ats/careersite/23/home",
        "https://linde.csod.com/services/x/career-site/v1/careersites/23",
        # An Oracle site under the tenant's own name is read off its page,
        # and a bare Fusion host names no site.
        "https://eicl.fa.em5.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CORP",
        "https://egug.fa.us2.oraclecloud.com/",
        # A bare Avature host names no portal, and a page the tenant named
        # itself may be its search (Two Sigma's OpenRoles), read as it is.
        "https://delta.avature.net/",
        "https://twosigma.avature.net/careers/OpenRoles",
        # A Taleo host's sitemap and search call are no section's page.
        "https://uhg.taleo.net/careersection/sitemap.jss?portalCode=10000&lang=en",
        "https://uhg.taleo.net/careersection/rest/jobboard/searchjobs?lang=en&portal=1",
    ],
)
def test_a_platform_page_that_names_no_tenant_reduces_to_nothing(url):
    assert [
        (f.name, b) for f in formats.FORMATS if f.board_of is not None for b in f.board_of(url)
    ] == []


def test_eightfolds_own_app_host_is_not_the_tenants():
    (eightfold,) = [f for f in formats.FORMATS if f.name == "eightfold"]
    assert eightfold.board_of is not None
    # Starbucks' page links app.eightfold.ai with its domain (2026-11-28).
    assert eightfold.board_of("https://app.eightfold.ai/careers?domain=starbucks.com") == ()


def test_a_rippling_embed_names_its_board_in_its_container():
    # Avicado's careers page, 2026-11-28.
    page = (
        '<div id="rr-job-board" data-job-board-id="avicado-join-our-team"></div>\n'
        '<script data-cookieconsent="ignore" '
        'src="https://static-assets.ripplingcdn.com/ats/embeds/job-board.v1.js" async></script>'
    )
    (board,) = rippling_board_on_page("https://avicado.com/who-we-are/join-our-team/", page)
    assert board.listings_url == "https://ats.rippling.com/api/v2/board/avicado-join-our-team/jobs"
    assert formats.kind(board.listings_url) == "rippling"
    # The attribute alone, without Rippling's embed, is some other widget's.
    assert rippling_board_on_page("https://acme.com/", page.split("\n")[0]) == ()
