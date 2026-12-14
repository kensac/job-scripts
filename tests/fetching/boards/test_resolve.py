"""The board resolver (`core.fetching.boards.resolve`) over employer pages
shaped like the ones the switched-off sources pointed at on 2026-11-28: an
embed script, a frame, a bare tenant host, a careers link one level down, a
page that names its tenant only in its HTML, a page that loads its board
with a script, a YC company page, and the pages that name no board at all.
The browser is never started: `web` serves rendered pages from a map too."""

from __future__ import annotations

import html
import json

import pytest
import requests

from core.fetching import client
from core.fetching.boards import rendered, resolve
from core.fetching.boards.rendered import Rendered
from core.fetching.boards.resolve import Reason, resolve_board


class Page:
    """A reply as the session returns it: status, final URL, type and body."""

    def __init__(self, body, *, url: str = "", status: int = 200, kind: str = "text/html"):
        self.body = body
        self.url = url
        self.status_code = status
        self.headers = {"Content-Type": kind}

    @property
    def text(self):
        return self.body if isinstance(self.body, str) else json.dumps(self.body)

    @property
    def content(self):
        return self.text.encode()

    def json(self):
        return self.body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} for {self.url}")


def _json(body, status: int = 200) -> Page:
    return Page(body, status=status, kind="application/json")


@pytest.fixture
def shown(monkeypatch):
    """Rendered pages by URL; record every URL rendered. A page not in the
    map fails to render, as a page the browser cannot load does."""
    pages: dict[str, Rendered] = {}
    asked: list[str] = []

    def render(url):
        asked.append(url)
        return pages.get(url, "render failed: not served")

    monkeypatch.setattr(rendered, "render", render)
    return pages, asked


@pytest.fixture
def web(monkeypatch, shown):
    """Serve pages by URL without its query; record every URL asked."""
    pages: dict[str, Page] = {}
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        page = pages.get(url.split("?", 1)[0])
        if page is None:
            return Page("not found", url=url, status=404)
        page.url = page.url or url
        return page

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(client.session, "post", get)
    monkeypatch.setattr(client, "_PACE_SECONDS", {})
    monkeypatch.setattr(client, "_DEFAULT_PACE", 0.0)
    return pages, asked


_GREENHOUSE_JOBS = {
    "jobs": [
        {
            "title": "Software Engineer",
            "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
            "location": {"name": "Remote"},
            "first_published": "2026-11-01T00:00:00-04:00",
            "content": "<p>Build things.</p>",
        }
    ]
}


def test_an_embed_script_on_the_employers_page_is_its_board(web):
    pages, asked = web
    pages["https://acme.com/careers"] = Page(
        '<html><body><div id="grnhse_app"></div>'
        '<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>'
        "</body></html>"
    )
    pages["https://boards-api.greenhouse.io/v1/boards/acme/jobs"] = _json(_GREENHOUSE_JOBS)
    found = resolve_board("https://acme.com/careers", "Acme")
    assert (found.listings_url, found.format, found.slug, found.via) == (
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        "greenhouse",
        "acme",
        "page",
    )
    assert (found.postings, found.titles, found.reason) == (1, ("Software Engineer",), None)
    assert asked[0] == "https://acme.com/careers"


def test_a_bare_tenant_host_in_an_embed_is_its_board(web):
    pages, _ = web
    # BambooHR's embed names its tenant in a data attribute, with no scheme.
    pages["https://acme.com/join-us"] = Page(
        '<div id="BambooHR" data-domain="acme.bamboohr.com" data-version="1.0.0"></div>'
    )
    pages["https://acme.bamboohr.com/careers/list"] = _json(
        {"meta": {"totalCount": 0}, "result": []}
    )
    found = resolve_board("https://acme.com/join-us", "Acme")
    assert (found.listings_url, found.format, found.postings) == (
        "https://acme.bamboohr.com/careers/list",
        "bamboohr",
        0,
    )


def test_a_home_page_is_followed_one_level_to_its_careers_page(web):
    pages, asked = web
    pages["https://acme.com/"] = Page(
        '<nav><a href="/about">About</a><a href="/careers">Careers</a>'
        '<a href="https://other.com/jobs">Partner jobs</a>'
        '<a href="/blog/2026/11/we-are-hiring-engineers">Blog</a></nav>'
    )
    pages["https://acme.com/careers"] = Page(
        '<a href="https://jobs.lever.co/acme/1b2c">Software Engineer</a>'
        '<a href="https://jobs.lever.co/acme/3d4e">Designer</a>'
    )
    pages["https://api.lever.co/v0/postings/acme"] = _json([])
    found = resolve_board("https://acme.com/", "Acme")
    assert (found.listings_url, found.via) == (
        "https://api.lever.co/v0/postings/acme?mode=json",
        "linked page",
    )
    # Only the site's own careers link is followed, never another site's.
    assert "https://other.com/jobs" not in asked
    assert "https://acme.com/blog/2026/11/we-are-hiring-engineers" not in asked


def test_a_candidate_that_does_not_pull_is_not_a_board(web):
    pages, _ = web
    pages["https://acme.com/careers"] = Page(
        '<iframe src="https://acme.breezy.hr/embed/js?inline=true"></iframe>'
    )
    # No reply registered for acme.breezy.hr/json: the tenant answers 404.
    found = resolve_board("https://acme.com/careers", "Acme")
    assert found.listings_url is None
    assert found.reason == Reason.NOT_VERIFIED
    assert "https://acme.breezy.hr/json" in (found.detail or "")


def test_eightfold_tries_the_other_generation_when_the_first_refuses(web):
    pages, _ = web
    # Starbucks' careers page names its domain only inside its config JSON.
    pages["https://starbucks.eightfold.ai/careers"] = Page(
        "<script>var c = {&#34;product_homepage_url&#34;: "
        "&#34;https://starbucks.eightfold.ai/careers?domain=starbucks.com&#34;};</script>"
    )
    pages["https://starbucks.eightfold.ai/api/pcsx/search"] = _json(
        {"error": "PCSX is not enabled"}, status=403
    )
    pages["https://starbucks.eightfold.ai/api/apply/v2/jobs"] = _json({"positions": [], "count": 0})
    found = resolve_board("https://starbucks.eightfold.ai/careers", "Starbucks")
    assert found.listings_url == (
        "https://starbucks.eightfold.ai/api/apply/v2/jobs?domain=starbucks.com"
    )
    assert found.via == "page"
    assert len(found.rejected) == 1 and "pcsx" in found.rejected[0]


def test_a_redirect_to_the_board_is_its_board(web):
    pages, _ = web
    # The older Dayforce links redirect to the careers site.
    pages["https://usr58.dayforcehcm.com/CandidatePortal/en-US/hightower"] = Page(
        "<html></html>", url="https://jobs.dayforcehcm.com/hightower/CANDIDATEPORTAL"
    )
    pages["https://jobs.dayforcehcm.com/api/auth/csrf"] = _json({"csrfToken": "t"})
    pages["https://jobs.dayforcehcm.com/api/geo/hightower/jobposting/search"] = _json(
        {"jobPostings": [], "maxCount": 0, "offset": 0, "count": 0}
    )
    found = resolve_board("https://usr58.dayforcehcm.com/CandidatePortal/en-US/hightower")
    assert found.listings_url == "https://jobs.dayforcehcm.com/en-US/hightower/CANDIDATEPORTAL"
    assert (found.slug, found.postings, found.via) == ("hightower", 0, "page")


def test_a_tenant_only_the_page_names_is_read_off_it(web):
    pages, _ = web
    pages["https://ciphertechsolutions.applicantpro.com/jobs/"] = Page(
        "<script>window.bootstrapVue('#job_listings', ['JobListings'], "
        "{ componentData: { organizationId : 1651, domainId : 1978, } });</script>"
    )
    pages["https://ciphertechsolutions.applicantpro.com/core/jobs/1978"] = _json(
        {"success": True, "data": {"jobs": [], "jobCount": 0}}
    )
    found = resolve_board("https://ciphertechsolutions.applicantpro.com/jobs/")
    assert (found.listings_url, found.format) == (
        "https://ciphertechsolutions.applicantpro.com/core/jobs/1978",
        "applicantpro",
    )


def test_a_url_on_the_platforms_host_needs_no_page(web):
    pages, asked = web
    pages["https://acme.bamboohr.com/careers/list"] = _json(
        {"meta": {"totalCount": 0}, "result": []}
    )
    found = resolve_board("https://acme.bamboohr.com/careers", "Acme")
    assert (found.listings_url, found.via) == ("https://acme.bamboohr.com/careers/list", "url")
    assert asked == ["https://acme.bamboohr.com/careers/list"]


def test_a_reader_url_is_verified_as_it_is(web):
    pages, _ = web
    url = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
    pages[url] = _json(_GREENHOUSE_JOBS)
    found = resolve_board(url, "Acme")
    assert (found.listings_url, found.via, found.slug) == (url, "reader", "acme")
    assert resolve.report_row("gh_acme", "", found)["status"] == "unchanged"


def test_a_powered_by_link_is_read_as_the_career_site_it_names(web):
    pages, asked = web
    # www.teamtailor.com is the platform's own site, which names no tenant;
    # its "powered by" link names the career site that carried it.
    pages["https://careers.acme.com/"] = Page(
        '<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>'
    )
    pages["https://boards-api.greenhouse.io/v1/boards/acme/jobs"] = _json(_GREENHOUSE_JOBS)
    stored = "https://www.teamtailor.com/?utm_content=careers.acme.com"
    found = resolve_board(stored, "Acme")
    assert (found.listings_url, found.via) == (
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        "page",
    )
    assert asked[0] == "https://careers.acme.com/"
    # The answer is for the stored URL, not the career site it was read from.
    assert found.url == stored
    assert resolve.report_row("acme", "", found)["old_url"] == stored


@pytest.mark.parametrize(
    "url, reason",
    [
        ("https://www.instagram.com/p/DcKHxU4lrhQ/", Reason.SOCIAL),
        ("https://www.linkedin.com/company/shipcoldtrack/jobs/", Reason.SOCIAL),
        ("https://www.ycombinator.com/jobs", Reason.AGGREGATOR),
        ("https://docs.google.com/document/d/17upw/", Reason.DOCUMENT),
        ("https://acme.factorialhr.com/job_posting/engineer-1234", Reason.UNSUPPORTED),
        ("https://app.teamtailor.com/companies/CoiP51vV6JY@na/dashboard", Reason.LOGIN),
        ("https://www.jazzhr.com/", Reason.PLATFORM_NO_TENANT),
        # Paradox serves career sites only on employers' own domains: its
        # tenant hosts are recruiters' sign-in, its asset hosts refuse.
        ("https://darden.paradox.ai", Reason.PLATFORM_NO_TENANT),
        ("https://olivia.paradox.ai", Reason.PLATFORM_NO_TENANT),
        (
            "https://cdn.sites.fedex.paradox.ai/common-libraries/font-awesome-4.7.0/css/font-awesome.min.css",
            Reason.PLATFORM_NO_TENANT,
        ),
        ("unresolved://unresolved_blossom", Reason.NOT_A_URL),
    ],
)
def test_a_url_that_cannot_name_a_board_is_classified_without_a_request(web, url, reason):
    _, asked = web
    assert resolve_board(url).reason == reason
    assert asked == []


def test_a_page_that_links_an_ats_with_no_reader_says_which(web):
    pages, _ = web
    pages["https://acme.com/careers"] = Page(
        '<a href="https://acme.factorialhr.com/job_posting/engineer-1234">Apply</a>'
    )
    found = resolve_board("https://acme.com/careers")
    assert (found.reason, found.detail) == (Reason.UNSUPPORTED, "Factorial")


def test_a_page_with_no_board_says_so(web):
    pages, _ = web
    pages["https://acme.com/careers"] = Page("<p>Email jobs@acme.com with your resume.</p>")
    assert resolve_board("https://acme.com/careers").reason == Reason.NO_ATS


def test_a_login_page_says_so(web):
    pages, _ = web
    pages["https://acme.com/portal"] = Page(
        '<form><input name="user"><input type="password" name="pw"></form>',
        url="https://acme.com/portal/login",
    )
    assert resolve_board("https://acme.com/portal").reason == Reason.LOGIN


def test_a_page_that_cannot_be_read_says_why(web):
    pages, _ = web
    pages["https://acme.com/careers"] = Page("Forbidden", status=403)
    found = resolve_board("https://acme.com/careers")
    assert (found.reason, found.detail) == (Reason.FETCH_FAILED, "HTTP 403")


def test_a_page_naming_many_employers_boards_is_not_one_employers(web):
    pages, asked = web
    links = "".join(f'<a href="https://jobs.lever.co/company{i}">Company {i}</a>' for i in range(5))
    pages["https://acme.com/portfolio"] = Page(links)
    found = resolve_board("https://acme.com/portfolio")
    assert found.reason == Reason.SEVERAL
    # None of them is pulled.
    assert asked == ["https://acme.com/portfolio"]


def test_a_large_board_is_verified_by_its_first_requests(web, monkeypatch):
    pages, asked = web
    url = "https://acme.eightfold.ai/api/pcsx/search?domain=acme.com"
    # A tenant whose count is far past the budget: every page is full.
    page = _json(
        {"data": {"positions": [{"name": "Job", "positionUrl": "/careers/job/1"}], "count": 10**5}}
    )
    pages["https://acme.eightfold.ai/api/pcsx/search"] = page
    monkeypatch.setattr(resolve, "_VERIFY_REQUESTS", 3)
    found = resolve_board(url, "Acme")
    assert (found.listings_url, found.partial, found.postings) == (url, True, None)
    assert len(asked) == 3


def test_resolve_many_keeps_the_input_order(web, monkeypatch):
    seen: list[str] = []

    def fake(url, company=""):
        seen.append(url)
        return resolve.Resolution(url, reason=Reason.NO_ATS)

    monkeypatch.setattr(resolve, "resolve_board", fake)
    rows = [("a", "https://x.com/1"), ("b", "https://y.com/"), ("c", "https://x.com/2")]
    out = resolve.resolve_many(rows, workers=2, pace=0)
    assert [(name, r.url) for name, r in out] == [(n, u) for n, u in rows]
    # One domain's rows run in order, in one thread.
    assert seen.index("https://x.com/1") < seen.index("https://x.com/2")
    client.set_pace({})


def test_main_writes_a_report_and_nothing_else(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        resolve,
        "resolve_board",
        lambda url, company="": resolve.Resolution(
            url,
            listings_url="https://acme.bamboohr.com/careers/list",
            format="bamboohr",
            slug="acme",
            postings=2,
            titles=("A", "B"),
            via="url",
        ),
    )
    source = tmp_path / "in.csv"
    source.write_text("discovery-acme,https://acme.bamboohr.com/careers,bamboohr\n")
    out = tmp_path / "out.json"
    resolve.main(["--csv", str(source), "--out", str(out), "--workers", "1", "--pace", "0"])
    client.set_pace({})
    (row,) = json.loads(out.read_text())
    assert row == {
        "name": "discovery-acme",
        "label": "bamboohr",
        "old_url": "https://acme.bamboohr.com/careers",
        "status": "resolved",
        "new_url": "https://acme.bamboohr.com/careers/list",
        "format": "bamboohr",
        "slug": "acme",
        "postings": 2,
        "partial": False,
        "sample_titles": ["A", "B"],
        "via": "url",
        "reason": None,
        "detail": None,
        "rejected": [],
    }
    assert json.loads(capsys.readouterr().out)["resolved"] == {"bamboohr": 1}


def test_a_string_that_only_looks_like_a_url_is_skipped(web):
    pages, _ = web
    # An unbalanced bracket parses as a broken IPv6 host (careers.take2games.com).
    pages["https://acme.com/careers"] = Page(
        '<a href="https://acme.com[/x">x</a><script>var u = "https://cdn.acme.com[0/";</script>'
        '<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>'
    )
    pages["https://boards-api.greenhouse.io/v1/boards/acme/jobs"] = _json(_GREENHOUSE_JOBS)
    assert resolve_board("https://acme.com/careers").format == "greenhouse"


def test_a_careers_page_with_a_site_login_widget_is_not_a_login_page(web):
    pages, _ = web
    pages["https://acme.com/careers"] = Page(
        "<p>We are hiring.</p><form><input type='password' name='pw'></form>"
    )
    assert resolve_board("https://acme.com/careers").reason == Reason.NO_ATS


def test_a_board_a_script_loads_is_named_by_the_rendered_page(web, shown):
    pages, _ = web
    rendered_pages, renders = shown
    # The static page carries only the embed's loader; the board id is in
    # the script's arguments, and the embed asks Ashby's API once it runs.
    pages["https://acme.com/careers"] = Page(
        '<div id="jobs"></div><script src="/assets/careers.js"></script>'
    )
    rendered_pages["https://acme.com/careers"] = Rendered(
        "https://acme.com/careers",
        '<div id="jobs"><div class="ashby-job-posting-brief-list"></div></div>',
        (
            "https://acme.com/assets/careers.js",
            "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true",
        ),
    )
    pages["https://api.ashbyhq.com/posting-api/job-board/acme"] = _json({"jobs": []})
    found = resolve_board("https://acme.com/careers", "Acme")
    assert (found.listings_url, found.format, found.via) == (
        "https://api.ashbyhq.com/posting-api/job-board/acme",
        "ashby",
        "rendered page",
    )
    assert renders == ["https://acme.com/careers"]


def test_a_page_with_a_board_in_its_static_html_is_never_rendered(web, shown):
    pages, _ = web
    _, renders = shown
    pages["https://acme.com/careers"] = Page(
        '<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>'
    )
    pages["https://boards-api.greenhouse.io/v1/boards/acme/jobs"] = _json(_GREENHOUSE_JOBS)
    assert resolve_board("https://acme.com/careers", "Acme").via == "page"
    assert renders == []


def test_the_rendered_pages_careers_link_is_rendered_once_more(web, shown):
    pages, _ = web
    rendered_pages, renders = shown
    pages["https://acme.com/"] = Page("<div id='root'></div>")
    # The home page's navigation exists only once rendered.
    rendered_pages["https://acme.com/"] = Rendered(
        "https://acme.com/", '<nav><a href="/join-us">Careers</a></nav>', ()
    )
    rendered_pages["https://acme.com/join-us"] = Rendered(
        "https://acme.com/join-us",
        '<iframe src="https://jobs.lever.co/acme?embed=true"></iframe>',
        (),
    )
    pages["https://api.lever.co/v0/postings/acme"] = _json([])
    found = resolve_board("https://acme.com/", "Acme")
    assert (found.listings_url, found.via) == (
        "https://api.lever.co/v0/postings/acme?mode=json",
        "rendered linked page",
    )
    assert renders == ["https://acme.com/", "https://acme.com/join-us"]


def test_a_page_that_names_no_board_rendered_says_so_after_two_renders(web, shown):
    pages, _ = web
    rendered_pages, renders = shown
    pages["https://acme.com/"] = Page('<a href="/careers">Careers</a>')
    pages["https://acme.com/careers"] = Page("<p>Email jobs@acme.com.</p>")
    rendered_pages["https://acme.com/"] = Rendered(
        "https://acme.com/", '<a href="/careers">Careers</a>', ()
    )
    rendered_pages["https://acme.com/careers"] = Rendered(
        "https://acme.com/careers", "<p>Email jobs@acme.com.</p>", ()
    )
    assert resolve_board("https://acme.com/").reason == Reason.NO_ATS
    assert renders == ["https://acme.com/", "https://acme.com/careers"]


def test_a_page_the_static_fetch_is_refused_is_rendered(web, shown):
    pages, _ = web
    rendered_pages, _ = shown
    # A bot wall answers the plain request and lets the browser through.
    pages["https://acme.com/careers"] = Page("Forbidden", status=403)
    rendered_pages["https://acme.com/careers"] = Rendered(
        "https://acme.com/careers",
        '<div id="BambooHR" data-domain="acme.bamboohr.com"></div>',
        (),
    )
    pages["https://acme.bamboohr.com/careers/list"] = _json(
        {"meta": {"totalCount": 0}, "result": []}
    )
    found = resolve_board("https://acme.com/careers", "Acme")
    assert (found.format, found.via) == ("bamboohr", "rendered page")


def _yc_page(slug: str, website: str, postings: list[dict]) -> Page:
    props = {
        "company": {"slug": slug, "name": "Porter", "website": website},
        "jobPostings": postings,
    }
    data = html.escape(json.dumps({"props": props}), quote=True)
    return Page(f'<div id="app" data-page="{data}"></div>')


_YC_POSTING = {
    "id": 92849,
    "title": "Founding Security Engineer",
    "url": "/companies/porter/jobs/UdlFqlr-founding-security-engineer",
    "location": "New York, NY, US",
    "companyName": "Porter",
}


def test_a_yc_company_page_defers_to_the_companys_own_board(web):
    pages, _ = web
    yc = "https://www.ycombinator.com/companies/porter/jobs"
    pages[yc] = _yc_page("porter", "https://porter.run", [_YC_POSTING])
    pages["https://porter.run"] = Page(
        '<a href="https://jobs.ashbyhq.com/porter">Careers</a>'
        # The company's site links its YC page back.
        f'<a href="{yc}">YC</a>'
    )
    pages["https://api.ashbyhq.com/posting-api/job-board/porter"] = _json({"jobs": []})
    found = resolve_board("https://www.ycombinator.com/companies/porter", "Porter")
    assert (found.listings_url, found.format, found.via) == (
        "https://api.ashbyhq.com/posting-api/job-board/porter",
        "ashby",
        "company site",
    )
    assert found.url == "https://www.ycombinator.com/companies/porter"


def test_a_yc_company_with_no_board_of_its_own_is_read_on_yc(web):
    pages, asked = web
    yc = "https://www.ycombinator.com/companies/porter/jobs"
    pages[yc] = _yc_page("porter", "https://porter.run", [_YC_POSTING])
    # The site links only its YC page back: it names no board of its own,
    # and the YC page is not taken as one from there.
    pages["https://porter.run"] = Page(f'<a href="{yc}">We are hiring</a>')
    found = resolve_board(yc, "")
    assert (found.listings_url, found.format, found.via, found.postings) == (
        yc,
        "ycombinator",
        "reader",
        1,
    )
    assert found.titles == ("Founding Security Engineer",)
    assert "https://porter.run" in asked


def test_a_platform_link_whose_tenant_only_its_page_names_is_followed(web):
    pages, _ = web
    site = "b7275efc-9cca-0714-50de-696bb4c81e2d"
    # musco.com links its HRMDirect host, which redirects to the ClearCompany
    # page that names the site id (2026-11-28).
    pages["https://www.musco.com/careers/"] = Page(
        '<a href="https://musco.hrmdirect.com/employment/job-openings.php">Openings</a>'
    )
    pages["https://musco.hrmdirect.com/employment/job-openings.php"] = Page(
        '<script src="https://careers-content.clearcompany.com/js/v1/career-site.js?hosted=true" '
        f'data-site-id="{site}"></script>',
        url="https://apply.clearcompany.com/musco",
    )
    pages[f"https://careers-api.clearcompany.com/v1/{site}"] = _json(
        {"results": [], "totalCount": 0}
    )
    found = resolve_board("https://www.musco.com/careers/", "Musco")
    assert (found.listings_url, found.format, found.via) == (
        f"https://careers-api.clearcompany.com/v1/{site}",
        "clearcompany",
        "linked page",
    )


def test_a_link_that_lands_on_a_platforms_own_site_names_no_board(web):
    pages, _ = web
    # citrine.io carries a bare ats.rippling.com link, which redirects to
    # Rippling's marketing pages; those link Rippling's own YC board.
    pages["https://acme.com/careers"] = Page(
        '<link rel="preconnect" href="https://ats.rippling.com">'
    )
    pages["https://ats.rippling.com"] = Page(
        '<a href="https://www.ycombinator.com/companies/rippling/jobs">Careers</a>',
        url="https://www.rippling.com/products/hr/recruiting",
    )
    pages["https://www.ycombinator.com/companies/rippling/jobs"] = Page("unused")
    found = resolve_board("https://acme.com/careers", "Acme")
    assert (found.listings_url, found.reason) == (None, Reason.NO_ATS)


_ORACLE_HOST = "https://egug.fa.us2.oraclecloud.com"
_ORACLE_SEARCH = "/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
_ORACLE_REQUISITIONS = {
    "items": [
        {
            "TotalJobsCount": 1,
            "requisitionList": [
                {
                    "Id": "25025473",
                    "Title": "Engineer",
                    "PrimaryLocation": "New York, NY",
                    "PostedDate": "2026-12-01",
                }
            ],
        }
    ]
}


def test_an_oracle_tenants_bare_host_is_read_as_its_default_site(web):
    pages, asked = web
    # The bare host lands on the Fusion sign-in page, which names no site;
    # the candidate experience root redirects to the default one (American
    # Express's CX_1, 2026-12-14), whose page and URL name it.
    pages[f"{_ORACLE_HOST}/"] = Page(
        "<html>sign in</html>", url=f"{_ORACLE_HOST}/fscmUI/faces/AtkHomePageWelcome"
    )
    pages[f"{_ORACLE_HOST}/hcmUI/CandidateExperience/"] = Page(
        '<base href="/hcmUI/CandidateExperience/en/sites/CX_1" data-sitenumber="CX_1"/>',
        url=f"{_ORACLE_HOST}/hcmUI/CandidateExperience/en/sites/CX_1",
    )
    pages[f"{_ORACLE_HOST}{_ORACLE_SEARCH}"] = _json(_ORACLE_REQUISITIONS)
    found = resolve_board(f"{_ORACLE_HOST}/", "American Express")
    assert (found.listings_url, found.format, found.postings) == (
        f"{_ORACLE_HOST}{_ORACLE_SEARCH}?siteNumber=CX_1",
        "oracle",
        1,
    )
    assert found.url == f"{_ORACLE_HOST}/"
    assert asked[0] == f"{_ORACLE_HOST}/hcmUI/CandidateExperience/"


def test_an_oracle_site_under_its_own_name_is_read_as_its_number(web):
    pages, _ = web
    carnival = "https://eicl.fa.em5.oraclecloud.com"
    pages[f"{carnival}/hcmUI/CandidateExperience/en/sites/CORP"] = Page(
        '<base href="/hcmUI/CandidateExperience/en/sites/CORP" data-sitenumber="CX_4001"/>'
    )
    pages[f"{carnival}{_ORACLE_SEARCH}"] = _json(_ORACLE_REQUISITIONS)
    found = resolve_board(f"{carnival}/hcmUI/CandidateExperience/en/sites/CORP", "Carnival")
    assert (found.listings_url, found.via) == (
        f"{carnival}{_ORACLE_SEARCH}?siteNumber=CX_4001",
        "page",
    )


# Jack Henry's search page, 2026-12-14, trimmed to its portal, its count and
# one result.
_AVATURE_SEARCH = """<html><head><meta content="12" name="avature.portal.id"/></head><body>
<div class="list-controls__legend">1-6 of 1 results</div>
<article class="article article--result"><div class="article__header">
<div class="article__header__text"><h3 class="article__header__text__title">
<a href="https://jackhenry.avature.net/careers/JobDetail/Accounts-Payable-Coordinator-II/17479">
Accounts Payable Coordinator II</a></h3>
<div class="article__header__text__subtitle"><span>Posted 28-Sep-2026</span></div>
</div></div></article></body></html>"""


def test_an_avature_sign_in_page_is_read_as_its_portals_search(web):
    pages, asked = web
    # The sign-in page carries the portal's tag and no results, so read as
    # it is it would pass as an empty board.
    pages["https://jackhenry.avature.net/careers/Login"] = Page(
        '<html><head><meta content="12" name="avature.portal.id"/></head></html>'
    )
    pages["https://jackhenry.avature.net/careers/SearchJobs"] = Page(_AVATURE_SEARCH)
    found = resolve_board("https://jackhenry.avature.net/careers/Login", "Jack Henry")
    assert (found.listings_url, found.via, found.postings) == (
        "https://jackhenry.avature.net/careers/SearchJobs",
        "url",
        1,
    )
    assert asked == ["https://jackhenry.avature.net/careers/SearchJobs"]


def test_a_filtered_avature_search_is_read_whole(web):
    pages, asked = web
    pages["https://jackhenry.avature.net/careers/SearchJobs"] = Page(_AVATURE_SEARCH)
    found = resolve_board(
        "https://jackhenry.avature.net/careers/SearchJobs/?1331=4732336&listFilterMode=1",
        "Jack Henry",
    )
    assert found.listings_url == "https://jackhenry.avature.net/careers/SearchJobs"
    assert asked == ["https://jackhenry.avature.net/careers/SearchJobs"]


def test_a_partial_pull_that_read_no_posting_is_not_a_board(web):
    pages, _ = web
    # Delta's talent communities, 2026-12-14: rows that join a pipeline,
    # with no posting to read, so the reader's pull is partial and empty.
    pages["https://delta.avature.net/talentcommunities/SearchJobs"] = Page(
        '<html><head><meta content="92" name="avature.portal.id"/></head><body>'
        '<article class="article article--result"><h3><a>Aircraft Operations</a></h3>'
        '<a class="button" href="https://delta.avature.net/talentcommunities/Login?jobId=28030">'
        "Join</a></article></body></html>"
    )
    found = resolve_board("https://delta.avature.net/talentcommunities/", "Delta")
    assert found.listings_url is None
    assert found.reason == Reason.NOT_VERIFIED
    assert "read no posting" in (found.detail or "")


def test_a_page_on_a_paradox_career_site_is_its_list(web):
    pages, _ = web
    pages["https://careers.fedex.com/"] = Page(
        '<link rel="stylesheet" href="https://cdn.sites.fedex.paradox.ai/'
        'fedex-prod-careersites/63532af707/main.css">'
    )
    state = {"jobSearch": {"params": {"page_size": 100}, "totalJob": 0, "jobs": []}}
    pages["https://careers.fedex.com/jobs/page/1"] = Page(
        f"<script>\nwindow.__PRELOAD_STATE__ = {json.dumps(state)};\n</script>"
    )
    found = resolve_board("https://careers.fedex.com/", "FedEx")
    assert (found.listings_url, found.format, found.slug) == (
        "https://careers.fedex.com/jobs/page/1",
        "paradox",
        "fedex",
    )


def test_a_teamtailor_widget_names_its_career_site_once_rendered(web, shown):
    pages, _ = web
    rendered_pages, _ = shown
    widget = (
        '<script src="https://scripts.teamtailor-cdn.com/widgets/eu-pink/jobs.js"></script>'
        '<div class="teamtailor-jobs-widget" data-teamtailor-api-key="k"></div>'
    )
    pages["https://www.linaro.org/careers"] = Page(widget)
    # Linaro's page as rendered, 2026-12-14: the widget lists the postings
    # of the career site it reads.
    rendered_pages["https://www.linaro.org/careers"] = Rendered(
        "https://www.linaro.org/careers",
        widget.replace(
            "></div>",
            '><a href="https://careers.linaro.org/jobs/6900428-senior-engineer">Senior</a></div>',
        ),
        ("https://api.teamtailor.com/v1/jobs",),
    )
    pages["https://careers.linaro.org/jobs.rss"] = Page(
        '<?xml version="1.0"?>\n<rss version="2.0" xmlns:tt="https://teamtailor.com/locations">'
        "<channel><title>Linaro</title></channel></rss>",
        kind="application/rss+xml",
    )
    found = resolve_board("https://www.linaro.org/careers", "Linaro")
    assert (found.listings_url, found.format, found.via) == (
        "https://careers.linaro.org/jobs.rss",
        "teamtailor",
        "rendered page",
    )
