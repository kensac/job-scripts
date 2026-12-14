"""HiBob board behavior over job ads served on 2026-12-14: Diraq's ad for
Santa Monica, whose site is Palo Alto, and Helcim's, which names its own
section headings and no posting location (text shortened)."""

from __future__ import annotations

import datetime

import pytest
import requests

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound
from tests.fetching.boards.responses import BoardResponse

_DIRAQ = "https://diraq-2022.careers.hibob.com/api/job-ad"
_HELCIM = "https://helcim.careers.hibob.com/api/job-ad"

_SANTA_MONICA = {
    "id": "feeaaecf-0a32-4635-b5d2-182c65de4136",
    "title": "Head of Legal & Compliance",
    "departmentId": "263250642",
    "department": "Finance & Governance",
    "employmentTypeId": "263333370",
    "employmentType": "EOR/PEO",
    "siteId": 2547571,
    "site": "Palo Alto - USA",
    "country": "United States",
    "language": "en",
    "description": "Diraq is building toward utility-scale quantum computing.",
    "requirements": "<ul><li>Active membership in good standing with a US state bar.</li></ul>",
    "responsibilities": "<ul><li>Lead Diraq\u2019s legal, compliance, risk and governance function.</li></ul>",
    "benefits": "<ul><li>Comprehensive health cover plan.</li></ul>",
    "sectionLabels": {},
    "publishedAt": "2026-11-26T00:49:00.753840Z",
    "workspaceTypeId": "hybrid",
    "workspaceType": "Hybrid",
    "payTransparencyMinSalary": 250000,
    "payTransparencyMaxSalary": 300000,
    "payTransparencySalaryCurrency": "USD",
    "payTransparencySalaryPayPeriod": "Annual",
    "payTransparencySalaryAdditionalInfo": None,
    "hideLocationInformation": None,
    "postingLocations": [
        {
            "sourceType": "site",
            "locationId": 2587038,
            "name": "Santa Monica - USA",
            "country": "United States",
            "region": "CA",
            "city": "Santa Monica",
            "displayFormat": "name",
            "displayValue": "Santa Monica - USA",
            "showCity": True,
            "showRegion": True,
        }
    ],
}
_CALGARY = {
    "id": "446c36ce-d53f-4007-97c6-748b9a62e3c6",
    "title": "Data Platform Engineer",
    "department": "Data and Analytics",
    "site": "Calgary",
    "country": "Canada",
    "description": "Helcim is searching for a Data Platform Engineer.",
    "requirements": "You are an experienced data professional.",
    "responsibilities": None,
    "benefits": None,
    "sectionLabels": {
        "benefits": "Helcim: The Big Picture",
        "description": "What We're Building",
        "requirements": "Are You Our Next Builder?",
        "responsibilities": "The Role: What You\u2019ll Own",
    },
    "publishedAt": "2026-05-28T16:56:30.733603Z",
    "postingLocations": [],
}


def _reply(*ads: dict) -> dict:
    return {"filterGroups": {}, "jobAdDetails": list(ads), "jobOpeningMetadata": []}


def _serve(monkeypatch, body):
    asked: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        client.session,
        "get",
        lambda url, headers=None, **kw: asked.append((url, headers)) or BoardResponse(body),
    )
    return asked


def test_hibob_reads_every_ad_naming_its_tenant_as_the_page_does(monkeypatch):
    asked = _serve(monkeypatch, _reply(_SANTA_MONICA))
    (p,) = formats.fetch_listings(_DIRAQ, "Diraq")
    assert asked == [(_DIRAQ, {"companyIdentifier": "diraq-2022"})]
    assert formats.kind(_DIRAQ) == "hibob"
    assert p.title == "Head of Legal & Compliance"
    assert p.url == (
        "https://diraq-2022.careers.hibob.com/jobs/feeaaecf-0a32-4635-b5d2-182c65de4136"
    )
    # The posting location the page shows, not the ad's site (Palo Alto).
    assert p.locations == ["Santa Monica - USA, United States"]
    assert p.date_posted == int(
        datetime.datetime(2026, 11, 26, 0, 49, 0, 753840, tzinfo=datetime.UTC).timestamp()
    )
    assert p.description == (
        "Head of Legal & Compliance\n\nSanta Monica - USA, United States\n\n"
        "Diraq is building toward utility-scale quantum computing.\n\n"
        "Lead Diraq's legal, compliance, risk and governance function.\n\n"
        "Active membership in good standing with a US state bar.\n\n"
        "Comprehensive health cover plan."
    )
    assert p.raw is not None
    for text in ("description", "requirements", "responsibilities", "benefits", "sectionLabels"):
        assert text not in p.raw
    assert p.raw["payTransparencyMinSalary"] == 250000
    assert p.raw["postingLocations"][0]["city"] == "Santa Monica"


def test_an_ad_reads_under_the_headings_its_tenant_gave_it(monkeypatch):
    _serve(monkeypatch, _reply(_CALGARY))
    (p,) = formats.fetch_listings(_HELCIM, "Helcim")
    # No posting location: the site, with its country.
    assert p.locations == ["Calgary, Canada"]
    assert p.description == (
        "Data Platform Engineer\n\nCalgary, Canada\n\n"
        "What We're Building\n\nHelcim is searching for a Data Platform Engineer.\n\n"
        "Are You Our Next Builder?\n\nYou are an experienced data professional."
    )


def test_an_ad_with_no_sections_carries_no_text(monkeypatch):
    _serve(monkeypatch, _reply(_CALGARY | {"description": None, "requirements": ""}))
    (p,) = formats.fetch_listings(_HELCIM, "Helcim")
    assert p.description == ""


def test_a_hibob_site_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, _reply())
    assert formats.fetch_listings("https://siren.careers.hibob.com/api/job-ad", "Siren") == []


@pytest.mark.parametrize("status", [401, 404])
def test_a_tenant_with_no_careers_site_is_not_found(monkeypatch, status):
    # 404: a HiBob customer with no careers site (Newcore). 401: a name HiBob
    # has no tenant for.
    def answer(url, **kw):
        resp = requests.Response()
        resp.status_code, resp.url, resp._content = status, url, b"{}"
        return resp

    monkeypatch.setattr(client.session, "get", answer)
    with pytest.raises(BoardNotFound, match=f"answered {status}"):
        formats.fetch_listings("https://newcore-identity.careers.hibob.com/api/job-ad", "Newcore")


def test_any_other_refusal_fails_the_pull(monkeypatch):
    def answer(url, **kw):
        resp = requests.Response()
        resp.status_code, resp.url, resp._content = 503, url, b""
        return resp

    monkeypatch.setattr(client.session, "get", answer)
    with pytest.raises(requests.HTTPError) as raised:
        formats.fetch_listings(_DIRAQ, "Diraq")
    assert not isinstance(raised.value, BoardNotFound)


@pytest.mark.parametrize(
    "url",
    [
        "https://diraq-2022.careers.hibob.com/",
        "https://diraq-2022.careers.hibob.com/jobs",
        "https://diraq-2022.careers.hibob.com/api/toggles",
    ],
)
def test_a_hibob_page_is_not_the_job_ads(url):
    assert formats.kind(url) == "sheet_era"
