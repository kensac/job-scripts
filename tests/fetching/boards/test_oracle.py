"""Oracle board behavior over producer-shaped feed excerpts."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from core.fetching.boards.oracle import oracle_board_of, oracle_board_on_page, oracle_board_page
from tests.fetching.boards.responses import BoardResponse as _Resp


def test_oracle_reads_the_site_off_the_url_and_pages_by_offset(monkeypatch):
    asked = []

    def get(url, **kw):
        asked.append(url)
        offset = int(url.split("offset=")[1].split(",")[0])
        rows = {
            0: [
                {
                    "Id": "40082",
                    "Title": "Firmware Development Engineer",
                    "PostedDate": "2026-09-05",
                    "PrimaryLocation": "India",
                    "secondaryLocations": [{"Name": "Bangalore, India"}],
                    "ShortDescriptionStr": "Join us.",
                }
            ],
            1: [
                {
                    "Id": "40083",
                    "Title": "Test Engineer",
                    "PostedDate": None,
                    "PrimaryLocation": "Espoo, Finland",
                    "secondaryLocations": [],
                }
            ],
        }[offset]
        return _Resp({"items": [{"TotalJobsCount": 2, "requisitionList": rows}]})

    monkeypatch.setattr(client.session, "get", get)
    out = formats.fetch_listings(
        "https://fa-evmr-saasfaprod1.fa.ocs.oraclecloud.com/hcmRestApi/resources/latest/"
        "recruitingCEJobRequisitions?siteNumber=CX_7",
        "Nokia",
    )
    assert [(p.title, p.locations, p.date_posted) for p in out] == [
        ("Firmware Development Engineer", ["India", "Bangalore, India"], 1788566400),
        ("Test Engineer", ["Espoo, Finland"], 0),
    ]
    assert out[0].url == (
        "https://fa-evmr-saasfaprod1.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/"
        "CX_7/job/40082"
    )
    assert all(p.company == "Nokia" for p in out)
    # The finder rides on the URL unencoded, site and offset inside it.
    assert asked[0].endswith(
        "finder=findReqs;siteNumber=CX_7,limit=200,offset=0,sortBy=POSTING_DATES_DESC"
    )
    # The next page starts where the last ended, not at the page size.
    assert "offset=1," in asked[1]


def test_an_oracle_search_past_its_window_is_a_partial_pull(monkeypatch):
    """AutoZone on 2026-10-05: TotalJobsCount 10,788, and at offset 10,000 the
    page is empty and the count reads 0. Returning what arrived as the whole
    board retired the rest on every pull."""

    def get(url, **kw):
        offset = int(url.split("offset=")[1].split(",")[0])
        if offset >= 2:
            return _Resp({"items": [{"TotalJobsCount": 0, "requisitionList": []}]})
        row = {"Id": str(offset), "Title": f"Role {offset}", "PrimaryLocation": "US"}
        return _Resp({"items": [{"TotalJobsCount": 3, "requisitionList": [row]}]})

    monkeypatch.setattr(client.session, "get", get)
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(
            "https://x.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/"
            "recruitingCEJobRequisitions?siteNumber=CX_1",
            "AutoZone",
        )
    assert [p.title for p in raised.value.postings] == ["Role 0", "Role 1"]


def test_an_oracle_walk_that_reads_a_row_twice_is_a_partial_pull(monkeypatch):
    """Newest first, a requisition posted mid-pull moves every row down one:
    the second page starts on the first page's last row, the walk reaches the
    count in rows, and never sees the fourth."""

    def get(url, **kw):
        offset = int(url.split("offset=")[1].split(",")[0])
        ids = {0: ["1", "2"], 2: ["2", "3"]}[offset]
        rows = [{"Id": i, "Title": f"Role {i}", "PrimaryLocation": "US"} for i in ids]
        return _Resp({"items": [{"TotalJobsCount": 4, "requisitionList": rows}]})

    monkeypatch.setattr(client.session, "get", get)
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(
            "https://x.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/"
            "recruitingCEJobRequisitions?siteNumber=CX_1",
            "Acme",
        )
    assert [p.title for p in raised.value.postings] == ["Role 1", "Role 2", "Role 3"]


# The <base> of Carnival's careers site, 2026-12-14: its URL names the site
# CORP, the tenant's own name for site number CX_4001.
_CARNIVAL = "https://eicl.fa.em5.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CORP"
_CARNIVAL_PAGE = (
    '<base href="/hcmUI/CandidateExperience/en/sites/CORP"  '
    'data-apibaseurl="https://eicl.fa.em5.oraclecloud.com:443" data-fahosturl="" '
    'data-vanitybaseurl="" data-sitenumber="CX_4001" '
    'data-shorturl=\'{"challengeFlag":null,"url":null}\'/>'
)


def test_a_site_under_the_tenants_own_name_is_read_off_its_page():
    assert oracle_board_of(_CARNIVAL) == ()
    (board,) = oracle_board_on_page(_CARNIVAL, _CARNIVAL_PAGE)
    assert board.listings_url == (
        "https://eicl.fa.em5.oraclecloud.com/hcmRestApi/resources/latest/"
        "recruitingCEJobRequisitions?siteNumber=CX_4001"
    )
    assert board.slug == "eicl/CX_4001"
    assert formats.kind(board.listings_url) == "oracle"


def test_a_page_off_an_oracle_tenant_names_no_site():
    assert oracle_board_on_page("https://careers.acme.com/", _CARNIVAL_PAGE) == ()


def test_a_bare_tenant_host_is_read_through_its_candidate_experience_root():
    # egug's root lands on the Fusion sign-in page; its candidate experience
    # root redirects to the default site (CX_1, 2026-12-14).
    assert oracle_board_of("https://egug.fa.us2.oraclecloud.com/") == ()
    assert (
        oracle_board_page("https://egug.fa.us2.oraclecloud.com/")
        == "https://egug.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/"
    )
    # A URL that names its site, by number or by name, is read as it is.
    assert oracle_board_page(_CARNIVAL) is None
    assert oracle_board_page(f"{_CARNIVAL.removesuffix('CORP')}CX_1/job/1") is None
    assert oracle_board_page("https://acme.com/") is None
