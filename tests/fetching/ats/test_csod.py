"""core.fetching.ats: the csod resolver, over Linde's replies of 2026-12-13:
the career site's page trimmed to its context, and the job ad call trimmed
to the keys read and a few of the ad's paragraphs."""

from __future__ import annotations

from core.fetching.ats import resolvers
from core.fetching.ats.common import Status
from core.fetching.ats.csod import Csod
from tests.fetching.ats.responses import AtsResponse

_TOKEN = "site-token"
_POSTING = "https://linde.csod.com/ux/ats/careersite/23/home/requisition/35186?c=linde"
_SITE = "https://linde.csod.com/ux/ats/careersite/23/home?c=linde"
_AD = "https://linde.csod.com/Services/API/ATS/CareerSite/23/JobRequisitions/35186"
_PAGE = (
    '<script type="text/javascript">if(!csod.context  || !csod.context.token)  '
    'csod.context={"corp":"linde","cultureID":1,"cultureName":"en-US",'
    '"endpoints":{"cloud":"https://eu-fra.api.csod.com/","api":"/"},'
    f'"token":"{_TOKEN}","officeUser":null}};</script>'
)
_FIELDS = {
    "id": 35186,
    "reqId": "req35186",
    "title": "Superintendent - Maintenance",
    "location": "UT0765-Garfield UT Plant 765",
    "ad": (
        "<!-- EXTERNAL Linde Job Ad for US LG&E and LGUS. English -->\r\n"
        "<style>\r\n\th1 {\r\n\t  font-size: 2em;\r\n\t}\r\n</style>\r\n"
        '<p class="small">Linde Inc.</p><h1>Superintendent - Maintenance</h1>'
        "<h2>What you will enjoy doing*</h2><ul><li>You will lead the maintenance "
        "execution team</li></ul><h2>What makes you great</h2><ul><li>You bring "
        "experience as a maintenance and reliability professional</li></ul>"
    ),
    "description": "<ul><li>You will lead the maintenance execution team</li></ul>",
}


def _ad(fields=_FIELDS, status=200):
    if status != 200:
        return AtsResponse({"status": status, "timeStamp": "2026-12-14T02:34:02+0000"})
    return AtsResponse(
        {
            "status": 200,
            "totalRecords": 1,
            "data": [{"actions": [], "items": [{"fields": fields, "actions": []}]}],
        }
    )


def _serve(monkeypatch, ad, page: str = _PAGE):
    asked = []

    def get(url, **kw):
        asked.append((url, kw))
        if url == _SITE:
            return AtsResponse(text=page)
        return ad

    res = Csod()
    monkeypatch.setattr(res, "get", get)
    return res, asked


def test_csod_canonical_is_the_career_sites_posting_page():
    assert resolvers.canonicalize(_POSTING) == _POSTING
    assert (
        resolvers.canonicalize(
            "https://Linde.csod.com/ux/ats/careersite/23/home/requisition/35186?c=linde&utm_source=x"
        )
        == _POSTING
    )
    assert (
        resolvers.canonicalize(
            "https://linde.csod.com/ats/careersite/JobDetails.aspx?id=35186&site=23"
        )
        == _POSTING
    )
    assert resolvers.canonicalize(_SITE) is None


def test_csod_reads_the_job_ad_with_the_sites_token(monkeypatch):
    res, asked = _serve(monkeypatch, _ad())
    out = res.fetch(_POSTING)
    assert out.ok and out.source == "csod"
    assert out.text == (
        "Linde Inc.\nSuperintendent - Maintenance\nWhat you will enjoy doing*\n"
        "You will lead the maintenance execution team\nWhat makes you great\n"
        "You bring experience as a maintenance and reliability professional"
    )
    assert asked == [
        (_SITE, {}),
        (
            _AD,
            {
                "params": {"useMobileAd": "false", "cultureId": 1},
                "headers": {"Authorization": f"Bearer {_TOKEN}"},
            },
        ),
    ]


def test_csod_without_an_ad_reads_the_title_and_description(monkeypatch):
    res, _ = _serve(monkeypatch, _ad({**_FIELDS, "ad": ""}))
    assert res.fetch(_POSTING).text == (
        "Superintendent - Maintenance\n\nYou will lead the maintenance execution team"
    )


def test_csod_never_calls_a_posting_closed(monkeypatch):
    """A requisition the site does not show answers status 400 inside a 200,
    closed or made up alike."""
    for ad in (_ad(status=400), AtsResponse({}, 401), AtsResponse({}, 404)):
        res, _ = _serve(monkeypatch, ad)
        assert res.fetch(_POSTING).status is Status.ERROR
    res, asked = _serve(monkeypatch, None, page="<html>An error occurred</html>")
    assert res.fetch(_POSTING).status is Status.ERROR
    assert len(asked) == 1
    res, _ = _serve(monkeypatch, AtsResponse({}, 429))
    assert res.fetch(_POSTING).status is Status.REFUSED
