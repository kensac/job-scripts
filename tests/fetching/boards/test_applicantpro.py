"""ApplicantPro board behavior over the list call and careers page Cipher Tech
Solutions served on 2026-11-28, trimmed to two rows and the script that hands
the list component its domain id."""

from __future__ import annotations

import json

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.applicantpro import applicantpro_board_of, applicantpro_board_on_page
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_URL = "https://ciphertechsolutions.applicantpro.com/core/jobs/1978"


def _row(job_id: int, title: str, place: str, workplace: str = "Onsite") -> dict:
    return {
        "id": job_id,
        "title": title,
        "city": place.split(",")[0],
        "subdomain": "ciphertechsolutions",
        "siteId": 1978,
        "startDateRef": "Aug 31, 2026",
        "endDateRef": "Nov 30, 2026",
        "orgTitle": "Talent Network",
        "domainName": "applicantpro.com",
        "workplaceType": workplace,
        "employmentType": "Full Time",
        "payType": "Hourly",
        "minSalary": "36.06",
        "maxSalary": "144.23",
        "jobLocation": place,
        "jobUrl": f"https://ciphertechsolutions.applicantpro.com/jobs/{job_id}",
    }


def _reply(
    rows: list[dict], count: int, message: str = "This is where the full jobs list will show"
):
    return {
        "success": True,
        "message": message,
        "data": {"jobs": rows, "jobCount": count, "searchResultText": f"Number of Jobs: {count}"},
    }


_ROWS = [
    _row(4192652, "Talent Network - Polygraph Required", "Vienna, VA, USA"),
    _row(4194062, "Forensic Software Developer", "Fayetteville, NC, USA, 28306", "Remote"),
]

# The careers page's script that mounts the list component, as served.
_PAGE = """<script type="text/javascript">
	$(function() {
		window.bootstrapVue(
			"#job_listings",
			[ 'JobListings' ],
			{ componentData: { organizationId : 1651, domainId : 1978, getParams : {"isInternal":0},
			  domainName : "applicantpro.com", subdomainName : "ciphertechsolutions", }}
		);
	});
</script>"""


def _serve(monkeypatch, body):
    asked: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        client.session, "get", lambda url, **kw: asked.append((url, kw)) or BoardResponse(body)
    )
    return asked


def test_applicantpro_reads_every_public_posting_in_one_call(monkeypatch):
    asked = _serve(monkeypatch, _reply(_ROWS, 2))
    polygraph, forensic = formats.fetch_listings(_URL, "Cipher Tech Solutions")
    assert formats.kind(_URL) == "applicantpro"
    assert [url for url, _ in asked] == [_URL]
    assert json.loads(asked[0][1]["params"]["getParams"]) == {"isInternal": 0}
    assert polygraph.url == "https://ciphertechsolutions.applicantpro.com/jobs/4192652"
    assert polygraph.title == "Talent Network - Polygraph Required"
    assert polygraph.locations == ["Vienna, VA, USA"]
    assert polygraph.date_posted == 1788134400
    assert forensic.locations == ["Fayetteville, NC, USA, 28306", "Remote"]
    # The list carries no text; the posting page is server rendered.
    assert polygraph.description == ""


def test_applicantpro_short_of_its_count_is_partial(monkeypatch):
    _serve(monkeypatch, _reply(_ROWS, 3))
    with pytest.raises(PartialPull):
        formats.fetch_listings(_URL, "Cipher Tech Solutions")


def test_applicantpro_refusal_fails_the_pull(monkeypatch):
    _serve(monkeypatch, {"success": False, "message": "Unable to process request"})
    with pytest.raises(ValueError, match="refused"):
        formats.fetch_listings(_URL, "Cipher Tech Solutions")


def test_the_careers_page_names_its_domain_id():
    (board,) = applicantpro_board_on_page(
        "https://ciphertechsolutions.applicantpro.com/jobs/", _PAGE
    )
    assert board.listings_url == _URL
    assert board.slug == "ciphertechsolutions"
    assert formats.kind(board.listings_url) == "applicantpro"
    # isolved serves the same platform under its own domain.
    (isolved,) = applicantpro_board_on_page(
        "https://laballey.isolvedhire.com/jobs/", _PAGE.replace("1978", "7871")
    )
    assert isolved.listings_url == "https://laballey.isolvedhire.com/core/jobs/7871"


def test_no_url_of_the_site_names_its_domain_id():
    # An id no site has answers an empty success, so it is never guessed.
    assert applicantpro_board_of("https://ciphertechsolutions.applicantpro.com/jobs/") == ()
    assert applicantpro_board_of("https://www.applicantpro.com/") == ()
    assert applicantpro_board_on_page("https://www.applicantpro.com/", _PAGE) == ()
    assert applicantpro_board_of(_URL)[0].listings_url == _URL
