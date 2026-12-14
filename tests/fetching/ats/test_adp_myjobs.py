"""core.fetching.ats: the ADP MyJobs resolver, over a detail body copied
from Sempra's site on 2026-12-13 and trimmed to the keys read."""

from __future__ import annotations

import datetime

from core.fetching.ats import resolvers
from core.fetching.ats.adp_myjobs import AdpMyJobs
from core.fetching.ats.common import Status
from tests.fetching.ats.responses import AtsResponse

_TOKEN = "site-token"
_POSTING = "https://myjobs.adp.com/sempra/cx/job-details?reqId=5001235893806"
_ADP_POSTING = (
    "https://myjobs.adp.com/apply/cx/job-details?c=1046545&d=External&reqId=5001243135406"
)
_DETAIL = (
    "https://my.adp.com/myadp_prefix/mycareer/public/staffing/v1/job-requisitions/"
    "search-meta/5001235893806"
)
_REQUISITION = {
    "requisitionTitle": "HRBP Senior I",
    "itemID": "5001235893806",
    "postingInstructions": [{"timestampLastPosted": "2026-12-10T23:15:26Z", "postDate": ""}],
    "requisitionDescription": "<p><strong>Sempra: Where opportunity powers impact&nbsp;</strong></p>",
    "screeningRequirements": [
        {"requirementDescription": "<p><strong>Education</strong></p><ul><li>A degree.</li></ul>"}
    ],
    "requisitionLocations": [
        {
            "address": {
                "country": {"codeValue": "USA", "longName": "United States"},
                "cityName": "San Diego",
                "countrySubdivisionLevel1": {"codeValue": "CA", "longName": "California"},
            }
        }
    ],
    "customFieldGroup": {
        "stringFields": [
            {
                "stringValue": "<p>Note: Sempra strives to pay equitably.</p>",
                "categoryCode": {"codeValue": "RTi2168707Req_zzreqTotalRewardsPhilosophy"},
            }
        ],
        "amountFields": [
            {
                "amountValue": 103500,
                "currencyCode": "USD",
                "categoryCode": {"codeValue": "RTiReqExtended_payTransparencyMinSalary"},
            },
            {
                "amountValue": 163500,
                "currencyCode": "USD",
                "categoryCode": {"codeValue": "RTiReqExtended_payTransparencyMaxSalary"},
            },
        ],
    },
}


def _serve(monkeypatch, detail, token: str | None = _TOKEN):
    asked = []

    def get(url, **kw):
        asked.append((url, kw))
        if "/career-site/" in url:
            return AtsResponse({"myJobsToken": token})
        return detail

    res = AdpMyJobs()
    monkeypatch.setattr(res, "get", get)
    return res, asked


def test_adp_myjobs_canonical_keeps_the_site_its_employer_and_the_requisition():
    assert resolvers.canonicalize(f"{_POSTING}&utm_source=x") == _POSTING
    assert (
        resolvers.canonicalize(
            "https://myjobs.adp.com/apply/cx/job-details?reqId=5001243135406&d=External&c=1046545"
        )
        == _ADP_POSTING
    )
    assert resolvers.canonicalize("https://myjobs.adp.com/sempra/cx/job-listing") is None


def test_adp_myjobs_reads_the_detail_call_with_the_sites_token(monkeypatch):
    res, asked = _serve(monkeypatch, AtsResponse({"jobRequisitions": [_REQUISITION]}))
    out = res.fetch(_POSTING)
    assert out.ok and out.posted == datetime.date(2026, 12, 10)
    assert out.text == (
        "HRBP Senior I\n\nSan Diego, CA, USA\n\nSempra: Where opportunity powers impact"
        "\n\nEducation\nA degree.\n\nPay range: 103,500 to 163,500 USD"
        "\n\nNote: Sempra strives to pay equitably."
    )
    assert asked == [
        (
            "https://myjobs.adp.com/public/staffing/v1/career-site/sempra",
            {"params": None},
        ),
        (
            _DETAIL,
            {"params": {"tz": "America/New_York"}, "headers": {"myJobsToken": _TOKEN}},
        ),
    ]


def test_adp_myjobs_asks_a_shared_site_with_its_employer(monkeypatch):
    res, asked = _serve(monkeypatch, AtsResponse({"jobRequisitions": [_REQUISITION]}))
    assert res.fetch(_ADP_POSTING).ok
    assert asked[0][1] == {"params": {"c": "1046545", "d": "External"}}


def test_adp_myjobs_never_calls_a_posting_closed(monkeypatch):
    """A posting off its board answers 400, as a bad token does."""
    for detail in (AtsResponse({"message": "Bad Request"}, 400), AtsResponse({}, 404)):
        res, _ = _serve(monkeypatch, detail)
        assert res.fetch(_POSTING).status is Status.ERROR
    res, asked = _serve(monkeypatch, None, token=None)
    assert res.fetch(_POSTING).status is Status.ERROR
    assert len(asked) == 1
