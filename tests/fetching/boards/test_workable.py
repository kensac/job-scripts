"""Workable board behavior over producer-shaped feed excerpts."""

from __future__ import annotations

from core.fetching import client
from core.fetching.ats.workable import workable_text
from core.fetching.boards import formats
from tests.fetching.boards.responses import BoardResponse as _Resp

# One posting open in two places, as the widget feed lists it: a row per
# place, identical but for the place, each with the posting's whole text
# (the description, then requirements and benefits under their headings).
_AE = {
    "title": "Account Executive",
    "shortcode": "9F34C4E32C",
    "code": "AE-1",
    "employment_type": "Full-time",
    "telecommuting": False,
    "department": "Sales",
    "url": "https://apply.workable.com/j/9F34C4E32C",
    "published_on": "2026-09-23",
    "created_at": "2026-09-23",
    "description": "<p>Win new restaurant customers.</p><h3>Requirements</h3>"
    "<ul><li>Three years of field sales</li></ul><h3>Benefits</h3><p>Equity</p>",
}
_FEED = {
    "name": "Valsoft",
    "description": "<p>About us</p>",
    "jobs": [
        {
            **_AE,
            "city": "Calgary",
            "locations": [
                {"country": "Canada", "city": "Calgary", "region": "Alberta", "hidden": False}
            ],
        },
        {
            **_AE,
            "city": "Vancouver",
            "locations": [
                {
                    "country": "Canada",
                    "city": "Vancouver",
                    "region": "British Columbia",
                    "hidden": False,
                },
                {"country": "Canada", "city": "Toronto", "region": "Ontario", "hidden": True},
            ],
        },
        {
            "title": "Driver",
            "shortcode": "637F3B9521",
            "telecommuting": True,
            "published_on": "2026-08-30",
            "locations": [],
        },
    ],
}


def test_workable_reads_every_posting_and_its_text_in_one_request(monkeypatch):
    gets = []

    def get(url, **kw):
        gets.append(url)
        return _Resp(_FEED)

    def post(*args, **kw):
        raise AssertionError("the paged search is not asked")

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(client.session, "post", post)
    out = formats.fetch_listings(
        "https://apply.workable.com/api/v3/accounts/valsoft-corp/jobs", "Valsoft"
    )
    assert gets == ["https://apply.workable.com/api/v1/widget/accounts/valsoft-corp?details=true"]
    # The rows of one posting fold into one, with every place the employer shows.
    assert [(p.title, p.locations) for p in out] == [
        ("Account Executive", ["Calgary, Alberta, Canada", "Vancouver, British Columbia, Canada"]),
        ("Driver", []),
    ]
    assert [p.url for p in out] == [
        "https://apply.workable.com/valsoft-corp/j/9F34C4E32C/",
        "https://apply.workable.com/valsoft-corp/j/637F3B9521/",
    ]
    assert all(p.company == "Valsoft" for p in out)
    assert out[0].date_posted == 1790121600  # 2026-09-23T00:00Z
    # The text is what the resolver's detail call would have stored, so ingest
    # stores it and asks Workable nothing more for the posting.
    ae = out[0].description
    assert ae.startswith("Account Executive\n\nCalgary, Alberta, Canada\n\n")
    assert "Win new restaurant customers." in ae
    assert "Three years of field sales" in ae and "Equity" in ae
    # A row without text stores none, and the resolver reads it when asked.
    assert out[1].description == ""
    # Every place is kept in the raw record, hidden ones too; the text is not.
    raw = out[0].raw or {}
    assert len(raw["locations"]) == 3
    assert "description" not in raw


def test_workable_text_matches_the_resolvers_for_the_same_posting():
    detail = {
        "title": "Account Executive",
        "location": {"country": "Canada", "city": "Calgary", "region": "Alberta"},
        "description": "<p>Win new restaurant customers.</p>",
        "requirements": "<ul><li>Three years of field sales</li></ul>",
        "benefits": "<p>Equity</p>",
    }
    feed = {
        "title": "Account Executive",
        "location": _FEED["jobs"][0]["locations"][0],
        "description": _AE["description"],
    }
    resolver_lines = [line for line in workable_text(detail).splitlines() if line.strip()]
    feed_lines = [line for line in workable_text(feed).splitlines() if line.strip()]
    # The same lines, the feed's with the two section headings it adds.
    assert [line for line in feed_lines if line not in ("Requirements", "Benefits")] == (
        resolver_lines
    )


def test_workable_paces_its_requests(monkeypatch):
    slept = []
    monkeypatch.setattr(client.time, "sleep", lambda s: slept.append(round(s, 1)))
    monkeypatch.setattr(client.session, "get", lambda url, **kw: _Resp({"jobs": []}))
    client._last_call.clear()
    client.set_pace({"apply.workable.com": 6})
    formats.fetch_listings("https://apply.workable.com/api/v3/accounts/a/jobs", "A")
    formats.fetch_listings("https://apply.workable.com/api/v3/accounts/b/jobs", "B")
    # The first call goes straight out; the second waits out the six seconds.
    assert slept and 5.0 < slept[-1] <= 6.0
