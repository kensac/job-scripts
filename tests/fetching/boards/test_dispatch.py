"""Dispatch board behavior over producer-shaped feed excerpts."""

from __future__ import annotations

import datetime

import pytest
import requests

from core.fetching import client, listings
from core.fetching.boards import common as board_common
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound
from tests.fetching.boards.responses import BoardResponse as _Resp


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://boards-api.greenhouse.io/v1/boards/spacex/jobs", "greenhouse"),
        ("https://api.lever.co/v0/postings/palantir?mode=json", "lever"),
        ("https://api.ashbyhq.com/posting-api/job-board/quora", "ashby"),
        (
            "https://ngc.wd1.myworkdayjobs.com/wday/cxs/ngc/Northrop_Grumman_External_Site/jobs",
            "workday",
        ),
        (
            "https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/README.md",
            "markdown",
        ),
        (
            "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json",
            "sheet_era",
        ),
        # The public Workday page is not the search endpoint.
        ("https://ngc.wd1.myworkdayjobs.com/Northrop_Grumman_External_Site", "sheet_era"),
        ("https://api.smartrecruiters.com/v1/companies/BoschGroup/postings", "smartrecruiters"),
        (
            "https://fa-evmr-saasfaprod1.fa.ocs.oraclecloud.com/hcmRestApi/resources/latest/"
            "recruitingCEJobRequisitions?siteNumber=CX_1",
            "oracle",
        ),
        ("https://apply.workable.com/api/v3/accounts/zego/jobs", "workable"),
        ("https://bloomberg.avature.net/careers/SearchJobs", "avature"),
        ("https://koch.avature.net/en_US/careers/SearchJobs", "avature"),
        # Two Sigma's own domain is Avature underneath, but nothing in the
        # URL says so; the source stores twosigma.avature.net, which redirects.
        ("https://careers.twosigma.com/careers/OpenRoles", "sheet_era"),
        # Eightfold serves from each tenant's own domain; the path is the mark.
        ("https://jobs.northropgrumman.com/api/pcsx/search?domain=ngc.com", "eightfold"),
        ("https://explore.jobs.netflix.net/api/apply/v2/jobs?domain=netflix.com", "eightfold"),
        ("https://jobs.northropgrumman.com/careers?domain=ngc.com", "sheet_era"),
        (
            "https://api.lifeattiktok.com/api/v1/public/supplier/search/job/posts?website-path=tiktok",
            "bytedance",
        ),
        (
            "https://jobs.bytedance.com/api/v1/public/supplier/search/job/posts?website-path=en",
            "bytedance",
        ),
        ("https://lifeattiktok.com/search/7686350939411253509", "sheet_era"),
        ("https://careers-gdms.icims.com/jobs/search", "icims"),
        ("https://expleo-jobs-us-en.icims.com/jobs/search", "icims"),
        ("https://careers.spiritaero.com/api/jobs", "jibe"),
        # A posting on a portal, or a career site's own page, is not its listing.
        ("https://careers-gdms.icims.com/jobs/75243/job", "sheet_era"),
        ("https://careers.spiritaero.com/jobs", "sheet_era"),
        # The public pages of those three are not their APIs.
        ("https://jobs.smartrecruiters.com/BoschGroup", "sheet_era"),
        ("https://apply.workable.com/zego/", "sheet_era"),
        ("https://www.amazon.jobs/en/search.json", "amazon"),
        # A posting page on the same host is not the search.
        ("https://www.amazon.jobs/en/jobs/10567672/data-center-operation-technician", "sheet_era"),
        (
            "https://textron.taleo.net/careersection/textron/jobsearch.ftl?lang=en&portal=8140753014",
            "taleo",
        ),
        # A Taleo posting page and the search endpoint itself are not boards.
        ("https://textron.taleo.net/careersection/textron/jobdetail.ftl?job=342919", "sheet_era"),
        (
            "https://textron.taleo.net/careersection/rest/jobboard/searchjobs?portal=8140753014",
            "sheet_era",
        ),
        # A Taleo Business Edition career site's feed; its search page and
        # postings are not.
        ("https://phg.tbe.taleo.net/phg01/ats/servlet/Rss?org=NVRINC&cws=52", "taleo_business"),
        (
            "https://phe.tbe.taleo.net/phe03/ats/careers/v2/searchResults?org=ALEXANDRIARE&cws=40",
            "sheet_era",
        ),
        (
            "https://phe.tbe.taleo.net/phe03/ats/careers/v2/viewRequisition"
            "?org=ALEXANDRIARE&cws=40&rid=1394",
            "sheet_era",
        ),
        ("https://jobs.apple.com/api/v1/search", "apple"),
        # Apple's public search page is not its API.
        ("https://jobs.apple.com/en-us/search", "sheet_era"),
        ("https://www-api.ibm.com/search/api/v2", "ibm"),
        ("https://api-higher.gs.com/gateway/api/v1/graphql", "goldman"),
        # IBM's and Goldman's public search pages are not their APIs.
        ("https://www.ibm.com/careers/search", "sheet_era"),
        ("https://higher.gs.com/results", "sheet_era"),
        ("https://www.google.com/about/careers/applications/jobs/feed.xml", "google"),
        # Cognizant's feed under any edition of its site, with or without the
        # query its page links; its list page and postings are not the feed.
        ("https://careers.cognizant.com/global-en/jobs/xml/", "cognizant"),
        ("https://careers.cognizant.com/us-en/jobs/xml/?rss=true", "cognizant"),
        ("https://careers.cognizant.com/global-en/jobs/", "sheet_era"),
        (
            "https://careers.cognizant.com/global-en/jobs/00071297191/product-sales-consultant-back-up-exec/",
            "sheet_era",
        ),
        # Shopify's list of roles, not a role.
        ("https://www.shopify.com/careers/jobs", "shopify"),
        (
            "https://www.shopify.com/careers/dev-degree-2027_1c145a88-cc82-4728-b725-98184e494be3",
            "sheet_era",
        ),
        # EOG's search, as its page spells it either way; a posting is not it.
        ("https://careers.eogresources.com/process_jobsearch.asp", "eog"),
        ("https://careers.eogresources.com/Process_jobsearch.asp", "eog"),
        ("https://careers.eogresources.com/jobdetails.asp?jo_num=11412", "sheet_era"),
        # Google's search page and its old host's feed are not the listing.
        ("https://www.google.com/about/careers/applications/jobs/results", "sheet_era"),
        ("https://careers.google.com/jobs/feed.xml", "sheet_era"),
        ("https://jobs.l3harris.com/services/rss/job/", "successfactors"),
        ("https://api.gem.com/job_board/v0/function-health/job_posts/", "gem"),
        ("https://ats.rippling.com/api/v2/board/loop/jobs", "rippling"),
        (
            "https://recruiting.ultipro.com/SEA1007SEACO/JobBoard/7851737e-66c7-908f-77e9-6d69f4eb0ead/JobBoardView/LoadSearchResults",
            "ukg",
        ),
        (
            "https://recruiting2.ultipro.com/MES1003MFAC/JobBoard/69451223-cdce-4faf-9407-23a2cd5ac83b/JobBoardView/LoadSearchResults",
            "ukg",
        ),
        # A tenant moved to rec.pro.ukg.net, where the ultipro hosts 404 it.
        (
            "https://weyerhaeuser.rec.pro.ukg.net/WEY1001WEYE/JobBoard/29f87a50-a2b7-400b-9a35-308261dedb42/JobBoardView/LoadSearchResults",
            "ukg",
        ),
        (
            "https://weyerhaeuser.rec.pro.ukg.net/WEY1001WEYE/JobBoard/29f87a50-a2b7-400b-9a35-308261dedb42/OpportunityDetail?opportunityId=6b49f306-fe49-4c24-9580-981ad31d3172",
            "sheet_era",
        ),
        # An Avature tenant on its own domain is known by its search path.
        ("https://careers.lululemon.com/en_US/careers/SearchJobs", "avature"),
        ("https://careers.ralphlauren.com/en_US/CareersCorporate/SearchJobsCorporate", "avature"),
        ("https://careers.lululemon.com/en_US/careers/JobDetail/Role/66353", "sheet_era"),
        # Workday's site named SearchJobs is Workday's; a lowercase path is no
        # Avature page.
        ("https://fis.wd5.myworkdayjobs.com/wday/cxs/fis/SearchJobs/jobs", "workday"),
        ("https://magnifyyourtalent.com/searchjobs/", "sheet_era"),
        # A Coveo careers page is known by name; another site's page at the
        # same path is not, nor is a posting on the Coveo site.
        ("https://careers.slb.com/job-listing", "coveo"),
        ("https://careers.slb.com/job-listing/", "coveo"),
        ("https://careers.example.com/job-listing", "sheet_era"),
        ("https://careers.slb.com/jobdescription.aspx?id=EF18383-en_US%201", "sheet_era"),
        # A Radancy site's search call, on the employer's host and language.
        ("https://jobs.intuit.com/search-jobs/results", "radancy"),
        ("https://www.ccep.jobs/en/search-jobs/results", "radancy"),
        ("https://careers.fedex.com/jobs/page/1", "paradox"),
        ("https://dardenrscjobs.recruiting.com/jobs/page/1", "paradox"),
        # A careers site's /jobs, or a later page of a list, is not the mark.
        ("https://careers.fedex.com/jobs", "sheet_era"),
        ("https://careers.fedex.com/jobs/page/2", "sheet_era"),
        # Its search page and its postings are not the call.
        ("https://jobs.intuit.com/search-jobs", "sheet_era"),
        (
            "https://jobs.intuit.com/job/san-diego/senior-staff-technical-program-manager/27595/104440833904",
            "sheet_era",
        ),
        # Sitecore Search's Discover call, on its regional host.
        (
            "https://discover-euc1.sitecorecloud.io/discover/v2/126200477?widget=asml_job_search"
            "&token=https://www.asml.com/api/search-token&language=en&country=us",
            "sitecore_search",
        ),
        ("https://discover.sitecorecloud.io/discover/v2/11000", "sitecore_search"),
        # Its other calls, and the site's search page, are not the search.
        ("https://discover-euc1.sitecorecloud.io/discover/v2", "sheet_era"),
        ("https://www.asml.com/en/careers/find-your-job", "sheet_era"),
        # A UKG board page and its postings are not the listings.
        (
            "https://recruiting.ultipro.com/SEA1007SEACO/JobBoard/7851737e-66c7-908f-77e9-6d69f4eb0ead/",
            "sheet_era",
        ),
        (
            "https://recruiting.ultipro.com/SEA1007SEACO/JobBoard/7851737e-66c7-908f-77e9-6d69f4eb0ead/OpportunityDetail?opportunityId=28745f89-de05-4f43-ac09-61693ca75353",
            "sheet_era",
        ),
        # Their public pages, and a Rippling posting, are not the listings.
        ("https://jobs.gem.com/function-health", "sheet_era"),
        ("https://ats.rippling.com/loop/jobs", "sheet_era"),
        (
            "https://ats.rippling.com/api/v2/board/loop/jobs/39bb252a-aad2-4980-b030-a893f6ef8166",
            "sheet_era",
        ),
        # A Career Site Builder search page is not its feed.
        ("https://jobs.l3harris.com/search/?q=", "sheet_era"),
        (
            "https://workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing/v1/"
            "job-requisitions?cid=91a10898-d8ce-4d8a-8e43-34624df15cff",
            "adp",
        ),
        (
            "https://workforcenow.cloud.adp.com/mascsr/default/careercenter/public/events/"
            "staffing/v1/job-requisitions?cid=df63d239-d757-467d-9f34-72d69f021f8c",
            "adp",
        ),
        # A SelectMinds tenant's search page; the search it redirects to,
        # and a posting, are not.
        ("https://targaresources.referrals.selectminds.com/jobs/search", "selectminds"),
        ("https://targaresources.referrals.selectminds.com/jobs/search/1710986", "sheet_era"),
        (
            "https://targaresources.referrals.selectminds.com/jobs/general-maintenance-technician-4357",
            "sheet_era",
        ),
        ("https://referrals.selectminds.com/jobs/search", "sheet_era"),
        ("https://myjobs.adp.com/sempra/cx", "adp_myjobs"),
        ("https://myjobs.adp.com/accesscorpcareers", "adp_myjobs"),
        ("https://myjobs.adp.com/apply/cx?c=1046545&d=External", "adp_myjobs"),
        # A MyJobs posting, and the site's API, are not its page.
        ("https://myjobs.adp.com/sempra/cx/job-details?reqId=5001235893806", "sheet_era"),
        ("https://myjobs.adp.com/public/staffing/v1/career-site/sempra", "sheet_era"),
        ("https://myjobs.adp.com/public", "sheet_era"),
        (
            "https://pcctalentacquisitionportal.tal.net/vx/mobile-0/appcentre-1/brand-7/"
            "candidate/jobboard/vacancy/3/feed",
            "oleeo",
        ),
        ("https://lazard-careers.tal.net/vx/candidate/jobboard/vacancy/2/feed", "oleeo"),
        # An Oleeo board's search list, and a posting, are not its feed.
        (
            "https://pcctalentacquisitionportal.tal.net/vx/mobile-0/appcentre-1/brand-7/"
            "candidate/jobboard/vacancy/3/adv/",
            "sheet_era",
        ),
        (
            "https://pcctalentacquisitionportal.tal.net/vx/mobile-0/appcentre-ext/brand-7/"
            "candidate/so/pm/1/pl/3/opp/25568-Quality-Director/en-GB",
            "sheet_era",
        ),
        ("https://linde.csod.com/ux/ats/careersite/23/home?c=linde", "csod"),
        ("https://linde.csod.com/ux/ats/careersite/23/home", "csod"),
        # A csod posting, the site's API and the platform's own host are not a page.
        (
            "https://linde.csod.com/ux/ats/careersite/23/home/requisition/35186?c=linde",
            "sheet_era",
        ),
        ("https://linde.csod.com/services/x/career-site/v1/careersites/23", "sheet_era"),
        ("https://csod.com/ux/ats/careersite/23/home", "sheet_era"),
        # An ADP career center page, and a posting on it, are not the API.
        (
            "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html"
            "?cid=91a10898-d8ce-4d8a-8e43-34624df15cff&ccId=19000101_000001",
            "sheet_era",
        ),
        (
            "https://recruiting.paylocity.com/recruiting/jobs/All/"
            "5c109104-7c4d-415c-9ee4-54e3af55f9e7/XR-Trading-LLC",
            "paylocity",
        ),
        (
            "https://recruiting.paylocity.com/Recruiting/Jobs/All/acf634cc-bb17-43ff-950e-ad7dfb8b47de",
            "paylocity",
        ),
        # A Paylocity posting, and its empty job feed, are not the board.
        ("https://recruiting.paylocity.com/Recruiting/Jobs/Details/4476288", "sheet_era"),
        # An AcquireTM tenant's home page; its postings, its search page and
        # the platform's own site are not.
        ("https://amphenol-aerospace.acquiretm.com/home.aspx", "acquiretm"),
        ("https://amphenol-icc.acquiretm.com/Home.aspx", "acquiretm"),
        (
            "https://amphenol-aerospace.acquiretm.com/job_details_clean.aspx?ID=2278",
            "sheet_era",
        ),
        ("https://amphenol.acquiretm.com/search_clean.aspx", "sheet_era"),
        ("https://www.acquiretm.com/home.aspx", "sheet_era"),
        (
            "https://recruiting.paylocity.com/recruiting/v2/api/feed/jobs/"
            "acf634cc-bb17-43ff-950e-ad7dfb8b47de",
            "sheet_era",
        ),
        (
            "https://sjobs.brassring.com/TGnewUI/Search/Home/Home?partnerid=25539&siteid=5313",
            "brassring",
        ),
        ("https://jobs.ubs.com/TGnewUI/Search/Home/Home?partnerid=25008&siteid=5012", "brassring"),
        # A BrassRing posting page is not its search page.
        (
            "https://jobs.ubs.com/TGnewUI/Search/home/HomeWithPreLoad?partnerid=25008"
            "&siteid=5012&PageType=JobDetails&jobid=350625",
            "sheet_era",
        ),
        # A Career Portal's job export, on a SuccessFactors or SAP host.
        (
            "https://career8.successfactors.com/career?company=MoodysProd"
            "&career_ns=job_listing_summary&resultType=XML",
            "successfactors_portal",
        ),
        ("https://career5.successfactors.eu/career?company=AZGROUPPROD", "successfactors_portal"),
        ("https://career41.sapsf.com/career?company=hcollp", "successfactors_portal"),
        # Its requisition page, and the newer /careers path, are not the export.
        (
            "https://career8.successfactors.com/sfcareer/jobreqcareer?jobId=15174&company=MoodysProd",
            "sheet_era",
        ),
        ("https://career8.successfactors.com/careers?company=S003808746P", "sheet_era"),
        # Phenom serves from each employer's own domain; its search page is the mark.
        ("https://careers.franklintempleton.com/us/en/search-results", "phenom"),
        ("https://careers.marsh.com/global/en/search-results", "phenom"),
        ("https://career.lpl.com/search-results", "phenom"),
        # A Phenom posting and its home page are not the listing.
        ("https://careers.franklintempleton.com/us/en/job/869864", "sheet_era"),
        ("https://careers.franklintempleton.com/us/en", "sheet_era"),
        (
            "https://www.paycomonline.net/v4/ats/web.php/portal/4C80D30417FBE57815F7114147B89F74"
            "/career-page",
            "paycom",
        ),
        # A Paycom posting, or the older link that redirects to the page, is not it.
        (
            "https://www.paycomonline.net/v4/ats/web.php/portal/4C80D30417FBE57815F7114147B89F74"
            "/jobs/363809",
            "sheet_era",
        ),
        ("https://ciphertechsolutions.applicantpro.com/core/jobs/1978", "applicantpro"),
        ("https://laballey.isolvedhire.com/core/jobs/7871", "applicantpro"),
        ("https://ciphertechsolutions.applicantpro.com/jobs/", "sheet_era"),
        ("https://jobs.dayforcehcm.com/en-US/corpay/CANDIDATEPORTAL", "dayforce"),
        ("https://jobs.dayforcehcm.com/en-US/corpay/CANDIDATEPORTAL/jobs/57780", "sheet_era"),
        ("https://dayforcehcm.com/CandidatePortal/en-US/Corpay", "sheet_era"),
        ("https://hbapi.hirebridge.com/careercenter/v2/GetJobListings?cid=8099", "hirebridge"),
        ("https://recruit.hirebridge.com/v3/CareerCenter/v2?cid=8099", "sheet_era"),
        # A Teamtailor feed on the employer's own domain; its careers page is not.
        ("https://careers.wearegap.com/jobs.rss", "teamtailor"),
        # A Personio careers site's feed, on either of its domains; the site is not.
        ("https://ailylabs.jobs.personio.com/xml", "personio"),
        ("https://planqc-gmbh.jobs.personio.de/xml", "personio"),
        ("https://ailylabs.jobs.personio.com/", "sheet_era"),
        # A Homerun feed; the careers site it belongs to is not.
        ("https://feed.homerun.co/gradium", "homerun"),
        ("https://gradium.homerun.co/", "sheet_era"),
        ("https://careers.wearegap.com/jobs", "sheet_era"),
        # A Recruiterflow careers page, which embeds its jobs; a job is not.
        ("https://recruiterflow.com/ekkiden/jobs", "recruiterflow"),
        ("https://recruiterflow.com/ekkiden/jobs/7139", "sheet_era"),
        # A HiBob careers site's job ads; its pages are not.
        ("https://cloudnc.careers.hibob.com/api/job-ad", "hibob"),
        ("https://cloudnc.careers.hibob.com/jobs", "sheet_era"),
        # A Keka tenant's careers page, which names its portal id; its jobs are not.
        ("https://scimplify.keka.com/careers/", "keka"),
        ("https://scimplify.keka.com/careers/jobdetails/44945", "sheet_era"),
        # Manatal's open career-page API; the career page is not.
        ("https://core.api.manatal.com/open/v3/career-page/syfe/jobs/", "manatal"),
        ("https://syfe.careers-page.com/", "sheet_era"),
        # A Kula careers page, which carries its jobs; a job is not.
        ("https://careers.kula.ai/alaan", "kula"),
        ("https://careers.kula.ai/alaan/64399", "sheet_era"),
        # Workday's shared host is reduced to the tenant's host, never read.
        ("https://wd1.myworkdaysite.com/en-US/recruiting/clorox/Clorox", "sheet_era"),
        ("https://www.ycombinator.com/companies/porter/jobs", "ycombinator"),
        ("https://www.ycombinator.com/companies/porter", "sheet_era"),
        ("https://www.ycombinator.com/jobs", "sheet_era"),
        ("https://app.dover.com/api/v1/careers-page-slug/codingal", "dover"),
        ("https://app.dover.com/jobs/codingal", "sheet_era"),
        (
            "https://careers-api.clearcompany.com/v1/b7275efc-9cca-0714-50de-696bb4c81e2d",
            "clearcompany",
        ),
        ("https://ellie-careers.careerplug.com/jobs", "careerplug"),
    ],
)
def test_kind_is_read_off_the_url(url, expected):
    assert formats.kind(url) == expected
    assert formats.format_for_url(url).name == expected


def test_boards_that_never_name_a_company_are_the_ones_that_need_one():
    assert {
        "lever",
        "ashby",
        "workday",
        "oracle",
        "workable",
        "taleo",
        "taleo_business",
        "apple",
        "bytedance",
        "icims",
        "ibm",
        "goldman",
        "google",
        "cognizant",
        "shopify",
        "eog",
        "amazon",
        "successfactors",
        "successfactors_portal",
        "phenom",
        "eightfold",
        "avature",
        "gem",
        "rippling",
        "adp",
        "adp_myjobs",
        "oleeo",
        "csod",
        "paylocity",
        "acquiretm",
        "ukg",
        "brassring",
        "bamboohr",
        "breezy",
        "jazzhr",
        "jobvite",
        "keka",
        "pageup",
        "recruiterflow",
        "hibob",
        "manatal",
        "kula",
        "pinpoint",
        "selectminds",
        "recruitee",
        "personio",
        "homerun",
        "teamtailor",
        "paycom",
        "applicantpro",
        "dayforce",
        "hirebridge",
        "dover",
        "gusto",
        "trinet",
        "jobscore",
        "comeet",
        "careerplug",
        "clearcompany",
        "harri",
        "zoho",
        "recruitcrm",
        "freshteam",
        "paycor",
        "sitecore_search",
        "radancy",
        "paradox",
        "talentlyft",
        "join",
        "curately",
        "coveo",
    } == formats.NEEDS_COMPANY
    # Every board that needs a company is one whose absence closes a posting.
    assert formats.NEEDS_COMPANY <= formats.AUTHORITATIVE


def test_each_format_owns_its_fetcher_and_source_rules():
    by_name = {board_format.name: board_format for board_format in formats.FORMATS}
    assert len(by_name) == len(formats.FORMATS)
    assert set(by_name) == {
        "adp",
        "adp_myjobs",
        "amazon",
        "apple",
        "ashby",
        "avature",
        "brassring",
        "bytedance",
        "csod",
        "eightfold",
        "gem",
        "goldman",
        "google",
        "cognizant",
        "shopify",
        "eog",
        "greenhouse",
        "ibm",
        "icims",
        "jibe",
        "lever",
        "markdown",
        "oleeo",
        "oracle",
        "paylocity",
        "acquiretm",
        "phenom",
        "rippling",
        "smartrecruiters",
        "successfactors",
        "successfactors_portal",
        "taleo",
        "taleo_business",
        "ukg",
        "workable",
        "workday",
        "bamboohr",
        "breezy",
        "jazzhr",
        "jobvite",
        "keka",
        "pageup",
        "recruiterflow",
        "hibob",
        "manatal",
        "kula",
        "pinpoint",
        "selectminds",
        "recruitee",
        "personio",
        "homerun",
        "teamtailor",
        "paycom",
        "applicantpro",
        "dayforce",
        "hirebridge",
        "dover",
        "gusto",
        "trinet",
        "jobscore",
        "comeet",
        "careerplug",
        "clearcompany",
        "harri",
        "zoho",
        "recruitcrm",
        "freshteam",
        "paycor",
        "sitecore_search",
        "radancy",
        "paradox",
        "talentlyft",
        "join",
        "curately",
        "coveo",
        "ycombinator",
    }
    assert {name for name, board_format in by_name.items() if board_format.needs_company} == {
        "adp",
        "adp_myjobs",
        "amazon",
        "apple",
        "ashby",
        "avature",
        "brassring",
        "bytedance",
        "csod",
        "eightfold",
        "gem",
        "goldman",
        "google",
        "cognizant",
        "shopify",
        "eog",
        "ibm",
        "icims",
        "lever",
        "oleeo",
        "oracle",
        "paylocity",
        "acquiretm",
        "phenom",
        "rippling",
        "successfactors",
        "successfactors_portal",
        "taleo",
        "taleo_business",
        "ukg",
        "workable",
        "workday",
        "bamboohr",
        "breezy",
        "jazzhr",
        "jobvite",
        "keka",
        "pageup",
        "recruiterflow",
        "hibob",
        "manatal",
        "kula",
        "pinpoint",
        "selectminds",
        "recruitee",
        "personio",
        "homerun",
        "teamtailor",
        "paycom",
        "applicantpro",
        "dayforce",
        "hirebridge",
        "dover",
        "gusto",
        "trinet",
        "jobscore",
        "comeet",
        "careerplug",
        "clearcompany",
        "harri",
        "zoho",
        "recruitcrm",
        "freshteam",
        "paycor",
        "sitecore_search",
        "radancy",
        "paradox",
        "talentlyft",
        "join",
        "curately",
        "coveo",
    }
    assert {name for name, board_format in by_name.items() if board_format.authoritative} == {
        "adp",
        "adp_myjobs",
        "amazon",
        "apple",
        "ashby",
        "avature",
        "brassring",
        "bytedance",
        "csod",
        "eightfold",
        "gem",
        "goldman",
        "google",
        "cognizant",
        "shopify",
        "eog",
        "greenhouse",
        "ibm",
        "icims",
        "jibe",
        "lever",
        "oleeo",
        "oracle",
        "paylocity",
        "acquiretm",
        "phenom",
        "rippling",
        "smartrecruiters",
        "successfactors",
        "successfactors_portal",
        "taleo",
        "taleo_business",
        "ukg",
        "workable",
        "workday",
        "bamboohr",
        "breezy",
        "jazzhr",
        "jobvite",
        "keka",
        "pageup",
        "recruiterflow",
        "hibob",
        "manatal",
        "kula",
        "pinpoint",
        "selectminds",
        "recruitee",
        "personio",
        "homerun",
        "teamtailor",
        "paycom",
        "applicantpro",
        "dayforce",
        "hirebridge",
        "dover",
        "gusto",
        "trinet",
        "jobscore",
        "comeet",
        "careerplug",
        "clearcompany",
        "harri",
        "zoho",
        "recruitcrm",
        "freshteam",
        "paycor",
        "sitecore_search",
        "radancy",
        "paradox",
        "talentlyft",
        "join",
        "curately",
        "coveo",
        "ycombinator",
    }
    assert all(board_format.reader is not None for board_format in by_name.values())
    assert formats.format_for_url("https://airtable.com/appX/shrY").reader is None


def test_company_requirement_cannot_be_non_authoritative():
    with pytest.raises(ValueError, match="company board"):
        formats.BoardFormat("invalid", lambda address: True, None, needs_company=True)


@pytest.mark.parametrize("company", [None, "", "  "])
@pytest.mark.parametrize(
    "url",
    [
        "https://api.lever.co/v0/postings/sonarsource?mode=json",
        "https://api.ashbyhq.com/posting-api/job-board/fluidstack",
    ],
)
def test_a_board_that_needs_a_company_refuses_to_pull_without_one(monkeypatch, url, company):
    # A feed that answers: without the refusal, its posting is stored nameless.
    posting = {
        "text": "Engineer",
        "title": "Engineer",
        "hostedUrl": "https://jobs.lever.co/sonarsource/ac978161-6f46-4f6b-ad9e-a258e642751c",
        "jobUrl": "https://jobs.ashbyhq.com/fluidstack/ac978161-6f46-4f6b-ad9e-a258e642751c",
    }
    asked: list[str] = []
    monkeypatch.setattr(
        client.session,
        "get",
        lambda url, **kw: (
            asked.append(url) or _Resp([posting] if "lever" in url else {"jobs": [posting]})
        ),
    )
    with pytest.raises(ValueError, match="names no company"):
        formats.fetch_listings(url, company)
    assert asked == []


def test_unknown_urls_fall_through_to_the_sheet_era_fetcher(monkeypatch):
    seen = []
    monkeypatch.setattr(
        formats, "fetch_job_postings", lambda url, zone: seen.append((url, zone)) or []
    )
    assert formats.fetch_listings("https://airtable.com/appX/shrY", "Acme") == []
    assert (
        formats.fetch_listings("https://airtable.com/appX/shrY", "Acme", time_zone="Europe/Berlin")
        == []
    )
    assert seen == [
        ("https://airtable.com/appX/shrY", "UTC"),
        ("https://airtable.com/appX/shrY", "Europe/Berlin"),
    ]


def _answer(url: str, status: int, body: bytes) -> requests.Response:
    resp = requests.Response()
    resp.status_code, resp.url, resp._content = status, url, body
    return resp


# What each platform answered for a board token nobody has (2026-12-07).
_NO_BOARD = [
    (
        "https://boards-api.greenhouse.io/v1/boards/zzqqnotaboard9183/jobs",
        b'{"status":404,"error":"Job not found"}',
    ),
    ("https://api.ashbyhq.com/posting-api/job-board/zzqqnotaboard9183", b"Not Found"),
    (
        "https://api.lever.co/v0/postings/zzqqnotaboard9183?mode=json",
        b'{"ok":false,"error":"Document not found"}',
    ),
]


@pytest.mark.parametrize("url, body", _NO_BOARD)
def test_a_board_the_platform_does_not_have_is_not_found(monkeypatch, url, body):
    monkeypatch.setattr(client.session, "get", lambda asked, **kw: _answer(asked, 404, body))
    with pytest.raises(BoardNotFound) as raised:
        formats.fetch_listings(url, "Acme")
    # The failed task keeps only the text, and the format detector reads it.
    assert formats.is_board_not_found(str(raised.value))
    assert raised.value.response is not None and raised.value.response.status_code == 404


@pytest.mark.parametrize("url, body", _NO_BOARD)
def test_any_other_refusal_is_not_a_missing_board(monkeypatch, url, body):
    monkeypatch.setattr(client.session, "get", lambda asked, **kw: _answer(asked, 500, body))
    with pytest.raises(requests.HTTPError) as raised:
        formats.fetch_listings(url, "Acme")
    assert not isinstance(raised.value, BoardNotFound)
    assert not formats.is_board_not_found(str(raised.value))


def test_an_airtable_share_is_read_in_the_zone_it_is_given(monkeypatch):
    sent: list[dict] = []

    def get(url, headers=None, **kw):
        sent.append(headers or {})
        raise RuntimeError("stop after the first request")

    monkeypatch.setattr(listings, "pace", lambda url: None)
    monkeypatch.setattr(listings.session, "get", get)
    with pytest.raises(RuntimeError):
        listings.fetch_job_postings("https://airtable.com/appX/shrY", "America/Chicago")
    assert sent[0]["x-time-zone"] == "America/Chicago"


def test_an_airtable_date_without_an_offset_is_in_the_requested_zone():
    midnight_new_york = datetime.datetime(2026, 12, 5, 5, tzinfo=datetime.UTC)
    assert listings._parse_airtable_date("2026-12-05", "America/New_York") == int(
        midnight_new_york.timestamp()
    )
    assert listings._parse_airtable_date("2026-12-05T00:00:00.000Z", "America/New_York") == int(
        datetime.datetime(2026, 12, 5, tzinfo=datetime.UTC).timestamp()
    )


def test_a_nul_byte_in_a_posting_is_dropped_before_it_reaches_jsonb():
    p = board_common.posting_from_listing(
        "Northwell",
        "Nurse\x00",
        ["NY"],
        "https://x.test/1",
        0,
        raw={
            "Id": "1",
            "ShortDescriptionStr": "care\x00giver",
            "secondaryLocations": [{"Name": "a\x00b"}],
        },
        description="text\x00here",
    )
    assert p is not None and p.title == "Nurse" and p.description == "texthere"
    assert p.raw == {
        "Id": "1",
        "ShortDescriptionStr": "caregiver",
        "secondaryLocations": [{"Name": "ab"}],
    }


def test_an_unpaced_host_is_not_slowed(monkeypatch):
    slept = []
    monkeypatch.setattr(client.time, "sleep", slept.append)
    client.set_pace({})
    client.pace("https://apply.workable.com/api/v3/accounts/a/jobs")
    client.pace("https://apply.workable.com/api/v3/accounts/a/jobs")
    assert slept == []
