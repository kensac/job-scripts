"""core.fetching.ats: the Recruiterflow resolver, over the JSON-LD of
recruiterflow.com/nile/jobs/170 on 2026-12-14, its text cut short."""

from __future__ import annotations

import datetime
import json

from core.fetching import client
from core.fetching.ats import resolvers
from core.fetching.ats.common import Status
from tests.fetching.ats.responses import AtsResponse

_LD = {
    "@context": "http://schema.org/",
    "@type": "JobPosting",
    "title": "Senior Switching & Routing Software Engineer - Santa Clara, CA - Onsite",
    "description": (
        '<div style="font-size: 16px;"><strong> Senior Switching &amp; Routing Software '
        "Engineer</strong></div>\n<p>We at Nile envision a world where the network just works.</p>"
    ),
    "identifier": {
        "@type": "PropertyValue",
        "name": "Nile Global Inc",
        "value": "db_9e3654ba337b6435d7ea5a88a873f6e1__170",
    },
    "datePosted": "2026-11-30",
    "employmentType": "FULL_TIME",
    "jobLocation": {
        "@type": "Place",
        "address": {
            "@type": "PostalAddress",
            "addressLocality": "Santa Clara",
            "addressRegion": "California",
            "postalCode": "95054",
            "addressCountry": "United States",
        },
    },
    "directApply": True,
}
# The page's rendered text is chrome only; the posting is in the JSON-LD.
PAGE = (
    '<html><head><script type="application/ld+json">'
    f'{json.dumps(_LD)}</script></head><body><div id="root"></div></body></html>'
)


def _serve(monkeypatch, resp: AtsResponse) -> list[str]:
    asked: list[str] = []
    monkeypatch.setattr(client.session, "get", lambda url, **kw: asked.append(url) or resp)
    return asked


def test_recruiterflow_reads_the_posting_from_its_json_ld(monkeypatch):
    asked = _serve(monkeypatch, AtsResponse(text=PAGE))
    res = resolvers.resolve("https://recruiterflow.com/nile/jobs/170?widget=1")
    assert asked == ["https://recruiterflow.com/nile/jobs/170"]
    assert res.ok and res.source == "recruiterflow"
    assert res.text == (
        "Senior Switching & Routing Software Engineer - Santa Clara, CA - Onsite\n\n"
        "Santa Clara, California, United States\n\n"
        "Senior Switching & Routing Software Engineer\n\n"
        "We at Nile envision a world where the network just works."
    )
    assert res.posted == datetime.date(2026, 11, 30)


def test_a_recruiterflow_job_the_board_does_not_have_is_gone(monkeypatch):
    _serve(monkeypatch, AtsResponse(text="<title>Not Found</title>", status_code=404))
    assert resolvers.resolve("https://recruiterflow.com/nile/jobs/99999").status is Status.GONE


def test_recruiterflow_spells_a_posting_one_way():
    assert (
        resolvers.canonicalize("https://www.recruiterflow.com/nile/jobs/170/?widget=1")
        == "https://recruiterflow.com/nile/jobs/170"
    )


def test_a_recruiterflow_careers_page_is_not_a_posting(monkeypatch):
    asked = _serve(monkeypatch, AtsResponse(text=PAGE))
    assert resolvers.resolve("https://recruiterflow.com/nile/jobs").status is Status.UNSUPPORTED
    assert asked == []
