"""Keka board behavior over replies served on 2026-12-14: Jupiter's careers
page (the shell that names its portal id), and jobs from its and Snoonu's
jobs calls (text shortened)."""

from __future__ import annotations

import datetime

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound
from tests.fetching.boards.responses import BoardResponse

_URL = "https://jupiter.keka.com/careers/"
_PORTAL = "b5279857-cf81-4dde-a215-fc48957ee2b5"
_JOBS = f"https://jupiter.keka.com/careers/api/embedjobs/default/active/{_PORTAL}"
# Jupiter's careers page as served, its script that loads the portal by id.
_PAGE = """    <!DOCTYPE html>
    <html>
    <head><link rel="preconnect" href="https://cdn.keka.com/careers/v/2026/" />
        <meta charset="utf-8" />
        		<link rel="icon" type="image/png" href="https://cdn.keka.com/careers/v/2026/content/images/favicon.ico" />
	<title>Careers at Jupiter Money</title>
	<meta name="description" content="Join forces with our company to reshape the future. Your talents can change the world. Explore opportunities and be part of a transformative team today!">
	<meta property="og:type" content="webpage" />
	<meta property="og:title" content="Careers at Jupiter Money" />
	<meta property="og:description" content="Join forces with our company to reshape the future. Your talents can change the world. Explore opportunities and be part of a transformative team today!" />
		<meta property="og:image" content="https://jupiter.keka.com/careers/content/images/linkedin-thumbnail.png" />

        


        <script>
            window.isCareersPage = true;
        </script>
    </head>
    <body>
        <div id="content-container"></div>
        <script>
            fetch('/ats/documents/b5279857-cf81-4dde-a215-fc48957ee2b5/careerportal/18096d20247d4ecfa4efcf04875cbda6.html')
                .then(response => response.text())
                .then(data => {
                    var parser = new DOMParser();
                    var htmlDoc = parser.parseFromString(data, 'text/html');
                    var bodyContent = htmlDoc.body.innerHTML;
                    document.getElementById('content-container').innerHTML = bodyContent;

                    htmlDoc.head.childNodes.forEach(node => {
                        if (node.tagName === 'SCRIPT') {
                            var script = document.createElement('script');
                            script.innerHTML = node.innerHTML; // Set the script content

                            for (var i = 0; i < node.attributes.length; i++) {
                                script.setAttribute(node.attributes[i].name, node.attributes[i].value);
                            }

                            document.head.appendChild(script);
                        } else {
                            document.head.appendChild(node.cloneNode(true));
                        }
                    });
                });
        </script>
    </body>
    </html>
"""
_DIRECTOR = {
    "id": 148286,
    "title": "Director - Legal &amp; Compliance",
    "description": "<div><strong>About the Company</strong></div><div><span>Jupiter is a consumer "
    "financial services platform.</span></div>",
    "departmentIdentifier": "808a3e94-73d2-46d2-bcf8-8b477dd40b1e",
    "departmentName": "Legal",
    "excerpt": "About the CompanyJupiter is a consumer financial s",
    "jobLocations": [],
    "jobType": 2,
    "experience": "13-15 Years",
    "salaryRange": {"currency": "INR", "salaryPeriod": 0, "cultureInfo": "en-IN"},
    "salaryRangeFormat": "",
    "publishedOn": "2026-11-24T11:41:25.387Z",
    "publishedSinceDays": 20,
    "skillNames": [],
}
_TECH_LEAD = {
    "id": 6766,
    "title": "Tech Lead - Agent Tools",
    "description": "<div><strong>Welcome to Your Next Adventure!</strong></div>",
    "departmentName": "Tech",
    "excerpt": "Welcome to Your Next Adventure!",
    "jobLocations": [
        {
            "id": 1147,
            "name": "Remote Qatar",
            "city": "Doha",
            "state": "DA",
            "countryCode": "QA",
            "countryName": "Qatar",
        },
        {
            "id": 1273,
            "name": "Kazakhstan",
            "city": "Kazakhstan",
            "state": "Turkistan Region",
            "countryCode": "KZ",
            "countryName": "Kazakhstan",
        },
        {
            "id": 1272,
            "name": "Remote",
            "city": "Remote",
            "state": "Oregon",
            "countryCode": "US",
            "countryName": "United States",
        },
    ],
    "jobNumber": "S00802",
    "publishedOn": "2026-12-13T13:52:23.29Z",
}


class _Page(BoardResponse):
    """The careers page, at the URL it landed on."""

    def __init__(self, body, url: str):
        super().__init__(body)
        self.url = url


def _serve(monkeypatch, jobs: list[dict], page: str = _PAGE, landed: str = _URL):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return _Page(page, landed) if url == _URL else BoardResponse(jobs)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_keka_reads_the_portal_id_off_the_careers_page_then_every_job(monkeypatch):
    asked = _serve(monkeypatch, [_DIRECTOR])
    (p,) = formats.fetch_listings(_URL, "Jupiter")
    assert asked == [_URL, _JOBS]
    assert formats.kind(_URL) == "keka"
    assert p.title == "Director - Legal & Compliance"
    assert p.url == "https://jupiter.keka.com/careers/jobdetails/148286"
    assert p.locations == []
    assert p.date_posted == int(
        datetime.datetime(2026, 11, 24, 11, 41, 25, 387000, tzinfo=datetime.UTC).timestamp()
    )
    assert p.description == (
        "Director - Legal & Compliance\n\nAbout the Company\n"
        "Jupiter is a consumer financial services platform."
    )
    assert p.raw is not None
    assert "description" not in p.raw and "excerpt" not in p.raw
    assert p.raw["departmentName"] == "Legal"


def test_a_keka_job_is_in_each_place_it_names(monkeypatch):
    _serve(monkeypatch, [_TECH_LEAD])
    (p,) = formats.fetch_listings(_URL, "Snoonu")
    assert p.locations == ["Remote Qatar", "Kazakhstan", "Remote, United States"]


def test_a_keka_portal_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, [])
    assert formats.fetch_listings(_URL, "Jupiter") == []


def test_a_page_that_names_no_portal_fails_the_pull(monkeypatch):
    # The jobs call answers a portal id the tenant does not have with [], as
    # an empty board: without the page's id there is no board to read.
    asked = _serve(monkeypatch, [], page="<html><body>Careers</body></html>")
    with pytest.raises(ValueError, match="no Keka portal id"):
        formats.fetch_listings(_URL, "Jupiter")
    assert asked == [_URL]


def test_a_tenant_keka_does_not_have_is_not_found(monkeypatch):
    landed = "https://jupiter.keka.com/careers/Content/TenantNotFound.html"
    _serve(monkeypatch, [], page="<p>Oops! Requested site is not found</p>", landed=landed)
    with pytest.raises(BoardNotFound):
        formats.fetch_listings(_URL, "Jupiter")


@pytest.mark.parametrize(
    "url",
    [
        _JOBS,
        "https://jupiter.keka.com/careers/jobdetails/148286",
        "https://jupiter.keka.com/",
        "https://www.keka.com/careers/",
    ],
)
def test_only_the_careers_page_is_the_board(url):
    assert formats.kind(url) == "sheet_era"
