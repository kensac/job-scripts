"""Personio board behavior over feeds served on 2026-12-14: one position of
Silverflow's /xml (its sections shortened), one of planqc's, which publishes
its positions without sections, and 4401's, which was empty."""

from __future__ import annotations

import datetime

import pytest
import requests

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound
from tests.fetching.boards.responses import BoardResponse

_SILVERFLOW = "https://silverflow.jobs.personio.com/xml"
_PLANQC = "https://planqc-gmbh.jobs.personio.de/xml"

_HEAD = b'<?xml version="1.0" encoding="UTF-8"?>\n\n<workzag-jobs>\n\n'
_TAIL = b"\n</workzag-jobs>\n"
_SILVERFLOW_POSITION = """<position>
    <id>2504366</id>
    <office>NL</office>
    <additionalOffices>
        <office>Remote (EU)</office>
    </additionalOffices>
    <department>Card Schemes &amp; Product</department>
    <recruitingCategory>Product / Cards</recruitingCategory>
    <name>Operations Analyst</name>
    <jobDescriptions>
        <jobDescription>
            <name>Who is Silverflow?</name>
            <value>
                <![CDATA[Silverflow is a cloud-native payment processing platform.<br><br>The company was founded in 2019.]]>
            </value>
        </jobDescription>
        <jobDescription>
            <name>What you&#039;ll do</name>
            <value>
                <![CDATA[<p><span style="font-size:14px;">Monitor card scheme operations.</span></p>]]>
            </value>
        </jobDescription>
    </jobDescriptions>
    <jobDescriptionCombined>
        <![CDATA[<h1>Who is Silverflow?</h1>Silverflow is a cloud-native payment processing platform.]]>
    </jobDescriptionCombined>
    <employmentType>permanent</employmentType>
    <seniority>entry-level</seniority>
    <schedule>full-time</schedule>
    <yearsOfExperience>1-2</yearsOfExperience>
    <occupation>business_analysis_and_research</occupation>
    <occupationCategory>business_and_strategic_development</occupationCategory>
    <createdAt>2026-01-23T16:44:26+00:00</createdAt>
    <salaryInformation>
        <min>39981.60</min>
        <max>46980.00</max>
        <currencySymbol>€</currencySymbol>
        <currencyCode>EUR</currencyCode>
        <type>yearly</type>
    </salaryInformation>
    <applyUrl>https://silverflow.jobs.personio.com/job/2504366</applyUrl>
</position>
""".encode()
_PLANQC_POSITION = b"""<position>
    <id>1327268</id>
    <subcompany>PlanQC GmbH</subcompany>
    <office>Garching b. M\xc3\xbcnchen (DE)</office>
    <department>Software</department>
    <recruitingCategory>Software NEW</recruitingCategory>
    <name>(Senior) Quantum Software Engineer - Control System</name>
    <jobDescriptions></jobDescriptions>
    <employmentType>permanent</employmentType>
    <seniority>experienced</seniority>
    <schedule>full-time</schedule>
    <occupation>software_and_system_architecture</occupation>
    <occupationCategory>it_software</occupationCategory>
    <createdAt>2023-11-15T11:34:49+00:00</createdAt>
    <applyUrl>https://planqc-gmbh.jobs.personio.de/job/1327268</applyUrl>
</position>
"""


def _serve(monkeypatch, body: bytes):
    asked: list[str] = []
    monkeypatch.setattr(
        client.session, "get", lambda url, **kw: asked.append(url) or BoardResponse(body)
    )
    return asked


def test_personio_reads_every_position_with_its_text_in_one_call(monkeypatch):
    asked = _serve(monkeypatch, _HEAD + _SILVERFLOW_POSITION + _TAIL)
    (p,) = formats.fetch_listings(_SILVERFLOW, "Silverflow")
    assert asked == [_SILVERFLOW]
    assert formats.kind(_SILVERFLOW) == "personio"
    assert p.company == "Silverflow"
    assert p.title == "Operations Analyst"
    assert p.url == "https://silverflow.jobs.personio.com/job/2504366"
    assert p.locations == ["NL", "Remote (EU)"]
    assert p.date_posted == int(
        datetime.datetime(2026, 1, 23, 16, 44, 26, tzinfo=datetime.UTC).timestamp()
    )
    # Each section under its own heading; the combined copy is not read twice.
    assert p.description == (
        "Operations Analyst\n\nNL; Remote (EU)\n\nWho is Silverflow?\n\n"
        "Silverflow is a cloud-native payment processing platform.\n"
        "The company was founded in 2019.\n\nWhat you'll do\n\nMonitor card scheme operations."
    )
    assert p.raw == {
        "id": "2504366",
        "department": "Card Schemes & Product",
        "recruitingCategory": "Product / Cards",
        "employmentType": "permanent",
        "seniority": "entry-level",
        "schedule": "full-time",
        "yearsOfExperience": "1-2",
        "occupation": "business_analysis_and_research",
        "occupationCategory": "business_and_strategic_development",
        "createdAt": "2026-01-23T16:44:26+00:00",
        "salaryInformation": {
            "min": "39981.60",
            "max": "46980.00",
            "currencySymbol": "€",
            "currencyCode": "EUR",
            "type": "yearly",
        },
    }


def test_a_position_published_without_sections_carries_no_text(monkeypatch):
    # Its title and place alone would read as the posting's text and keep the
    # page, which holds the description, from ever being fetched.
    _serve(monkeypatch, _HEAD + _PLANQC_POSITION + _SILVERFLOW_POSITION + _TAIL)
    planqc, silverflow = formats.fetch_listings(_PLANQC, "planqc")
    assert planqc.title == "(Senior) Quantum Software Engineer - Control System"
    assert planqc.locations == ["Garching b. München (DE)"]
    assert planqc.description == ""
    assert silverflow.description.startswith("Operations Analyst")


def test_a_position_without_its_link_is_found_on_the_host_asked(monkeypatch):
    position = _PLANQC_POSITION.replace(
        b"    <applyUrl>https://planqc-gmbh.jobs.personio.de/job/1327268</applyUrl>\n", b""
    )
    assert b"applyUrl" not in position
    _serve(monkeypatch, _HEAD + position + _TAIL)
    (p,) = formats.fetch_listings(_PLANQC, "planqc")
    assert p.url == "https://planqc-gmbh.jobs.personio.de/job/1327268"


def test_a_personio_board_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, _HEAD + _TAIL)
    assert formats.fetch_listings("https://4401.jobs.personio.de/xml", "44.01") == []


def test_a_personio_tenant_that_does_not_exist_is_not_found(monkeypatch):
    def missing(url, **kw):
        resp = requests.Response()
        resp.status_code, resp.url = 404, url
        resp._content = b"<!DOCTYPE html><html><title>Page Not Found</title></html>"
        return resp

    monkeypatch.setattr(client.session, "get", missing)
    with pytest.raises(BoardNotFound):
        formats.fetch_listings("https://projectholi.jobs.personio.de/xml", "holi")


def test_a_page_that_is_not_the_feed_fails_the_pull(monkeypatch):
    _serve(monkeypatch, b"<html><head><title>Jobs</title></head><body></body></html>")
    with pytest.raises(ValueError, match="not a <workzag-jobs> document"):
        formats.fetch_listings(_SILVERFLOW, "Silverflow")


@pytest.mark.parametrize(
    "url",
    [
        "https://silverflow.jobs.personio.com/",
        "https://silverflow.jobs.personio.com/job/2504366",
        "https://www.personio.com/xml",
    ],
)
def test_a_personio_page_is_not_the_feed(url):
    assert formats.kind(url) == "sheet_era"
