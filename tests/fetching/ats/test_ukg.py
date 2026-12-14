"""core.fetching.ats: the UKG Pro Recruiting resolver, over posting pages
shaped like the live ones on 2026-11-01 and trimmed to the script read."""

from __future__ import annotations

import datetime
import json

from core.fetching.ats import resolvers
from core.fetching.ats.common import Status
from core.fetching.ats.ukg import Ukg
from tests.fetching.ats.responses import AtsResponse

_POSTING = (
    "https://recruiting.ultipro.com/SEA1007SEACO/JobBoard/7851737e-66c7-908f-77e9-6d69f4eb0ead"
    "/OpportunityDetail?opportunityId=28745f89-de05-4f43-ac09-61693ca75353"
)


class _Page(AtsResponse):
    def __init__(self, text, status_code=200):
        super().__init__(None, status_code)
        self.text = text


def _page(opportunity):
    return _Page(
        "<script>var opportunity = new US.Opportunity.CandidateOpportunityDetail("
        + json.dumps(opportunity)
        + ", { jobBoardId: 'x' });</script>"
    )


_OPEN = {
    "Title": "Accounting Manager",
    "Locations": [
        {"Address": {"City": "Stuart", "State": {"Code": "FL"}, "Country": {"Code": "USA"}}}
    ],
    "PostedDate": "2026-10-30T21:34:44.561Z",
    "Description": "<p><strong>ESSENTIAL DUTIES</strong></p><p>Manage close.</p>",
    "OpportunityIsClosed": False,
}


def test_ukg_canonical_drops_tracking_parameters():
    assert resolvers.canonicalize(f"{_POSTING}&sourceId=9c79851a") == _POSTING
    tracked = _POSTING.replace("?opportunityId", "?sourceId=9c79851a&opportunityId")
    assert resolvers.canonicalize(tracked) == _POSTING
    assert resolvers.canonicalize(_POSTING.split("/OpportunityDetail")[0]) is None


def test_ukg_reads_the_embedded_opportunity(monkeypatch):
    asked = []
    res = Ukg()

    def get(url, **kw):
        asked.append(url)
        return _page(_OPEN)

    monkeypatch.setattr(res, "get", get)
    out = res.fetch(f"{_POSTING}&sourceId=x")
    assert out.ok and out.posted == datetime.date(2026, 10, 30)
    assert out.text == "Accounting Manager\n\nStuart, FL, USA\n\nESSENTIAL DUTIES\nManage close."
    assert asked == [_POSTING]


def test_ukg_gone_only_when_the_opportunity_says_closed(monkeypatch):
    res = Ukg()
    for reply, want in (
        (_page({**_OPEN, "OpportunityIsClosed": True}), Status.GONE),
        # A delisted posting and an unknown id both answer the shell alone.
        (_Page("<html>You are using an unsupported browser.</html>"), Status.ERROR),
        (_Page("CandidateOpportunityDetail({broken"), Status.ERROR),
        (_Page("Not Found", 404), Status.ERROR),
        (None, Status.ERROR),
    ):
        monkeypatch.setattr(res, "get", lambda u, r=reply, **kw: r)
        assert res.fetch(_POSTING).status is want


def test_ukg_resolves_a_tenant_on_rec_pro_ukg_net(monkeypatch):
    """Weyerhaeuser's board is on weyerhaeuser.rec.pro.ukg.net, where its
    posting page embeds the opportunity as on the ultipro hosts
    (2026-12-13); the posting is read on its own host."""
    posting = (
        "https://weyerhaeuser.rec.pro.ukg.net/WEY1001WEYE/JobBoard/"
        "29f87a50-a2b7-400b-9a35-308261dedb42/OpportunityDetail"
        "?opportunityId=6b49f306-fe49-4c24-9580-981ad31d3172"
    )
    assert resolvers.canonicalize(f"{posting}&sourceId=x") == posting
    asked = []
    res = Ukg()

    def get(url, **kw):
        asked.append(url)
        return _page(_OPEN)

    monkeypatch.setattr(res, "get", get)
    assert res.fetch(posting).ok
    assert asked == [posting]
