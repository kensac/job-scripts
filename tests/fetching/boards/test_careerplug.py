"""CareerPlug board behavior over the job lists Ellie Mental Health
(careerplug.com) and LegalEase (apscareerportal.com) served on 2026-11-28,
trimmed to two rows a page and the pager."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.careerplug import careerplug_board_of, read_careerplug
from core.fetching.boards.common import PartialPull

_HOST = "ellie-careers.careerplug.com"
_URL = f"https://{_HOST}/jobs"


def _row(job_id: str, title: str, label_place: str, column: str, posted: str | None) -> str:
    date = (
        '<div class="job-post-date col-md-2"><div>'
        "<span class='job-row-title hidden-md hidden-lg'>Post Date:</span>\n"
        f"          {posted}\n        </div></div>"
        if posted
        else ""
    )
    return (
        '<div style="background-color: #245970;">'
        f'<a aria-label="{title} in {label_place}" href="/jobs/{job_id}"><div class="row">'
        f'<div class="job-title col-sm-7"><span class="name">{title}</span></div>'
        '<div class="job-location col-md-3"><div>'
        "<span class='job-row-title hidden-md hidden-lg'>Location:</span>\n"
        f"          {column}\n        </div></div>{date}</div></a></div>"
    )


def _pager(current: int, last: int) -> str:
    links = " ".join(
        f'<em class="current" aria-current="page">{n}</em>'
        if n == current
        else f'<a data-remote="true" href="/jobs?page={n}">{n}</a>'
        for n in range(1, last + 1)
    )
    return f'<div class="job_pager"><div role="navigation" aria-label="Pagination" class="pagination">{links}</div></div>'


def _page(rows: list[str], pager: str = "") -> str:
    return (
        "<html><body><div id='job_table'>"
        + "".join(rows)
        + f"</div>{pager}"
        + '<a class="microsite-footer__powered-by" href="https://www.careerplug.com">Powered by</a>'
        + "</body></html>"
    )


_CLINIC = _row(
    "3555479",
    "Clinic Director - Mental Health Operations &amp; Clinical Leadership",
    "Portsmouth, NH",
    "NH-Portsmouth-03801",
    "11-27-26",
)
_LICSW = _row(
    "3708560",
    "LICSW Clinical Supervisor",
    "Washington, DC",
    "DC-Washington-20007 <br/><i>Hybrid - US</i>",
    "11-27-26",
)
_THERAPIST = _row(
    "3696604",
    "Licensed Mental Health Therapist",
    "Sherman Oaks, CA",
    "CA-Sherman Oaks-91423",
    "11-25-26",
)


class _Reply:
    status_code = 200

    def __init__(self, text: str, url: str):
        self.text = text
        self.url = url

    def raise_for_status(self):
        pass


def _serve(monkeypatch, *pages: str, landed: str | None = None):
    asked: list[dict] = []
    replies = iter(pages)

    def get(url, **kw):
        asked.append({"url": url, **kw})
        page = (kw.get("params") or {}).get("page", "1")
        return _Reply(next(replies), landed or (url if page == "1" else f"{url}?page={page}"))

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_careerplug_reads_every_page_the_pager_names(monkeypatch):
    asked = _serve(
        monkeypatch,
        _page([_CLINIC, _LICSW], _pager(1, 2)),
        _page([_THERAPIST], _pager(2, 2)),
    )
    clinic, licsw, therapist = read_careerplug(_URL, "Ellie Mental Health")
    assert [a.get("params") for a in asked] == [None, {"page": "2"}]
    assert clinic.url == f"https://{_HOST}/jobs/3555479"
    assert clinic.title == "Clinic Director - Mental Health Operations & Clinical Leadership"
    assert clinic.company == "Ellie Mental Health"
    # The row's label spells the place; the tenant's column spelling is raw.
    assert clinic.locations == ["Portsmouth, NH"]
    assert clinic.raw is not None and clinic.raw["location"] == "NH-Portsmouth-03801"
    assert licsw.raw is not None and licsw.raw["workplace"] == "Hybrid - US"
    assert clinic.date_posted == 1795737600
    assert therapist.url == f"https://{_HOST}/jobs/3696604"


def test_careerplug_list_of_one_page_has_no_pager(monkeypatch):
    # LegalEase's list: five rows, no pager, no date column on some tenants.
    host = "legaleaseplan.apscareerportal.com"
    row = _row("2665785", "Junior Software Developer", "Houston, TX", "Houston-TX", None)
    asked = _serve(monkeypatch, _page([row]))
    (posting,) = read_careerplug(f"https://{host}/jobs", "LegalEase")
    assert len(asked) == 1
    assert posting.url == f"https://{host}/jobs/2665785"
    assert posting.locations == ["Houston, TX"]
    assert posting.date_posted == 0


def test_careerplug_short_middle_page_is_partial(monkeypatch):
    _serve(
        monkeypatch,
        _page([_CLINIC, _LICSW], _pager(1, 3)),
        _page([_THERAPIST], _pager(2, 3)),
        _page([], _pager(3, 3)),
    )
    with pytest.raises(PartialPull) as pulled:
        read_careerplug(_URL, "Ellie Mental Health")
    assert len(pulled.value.postings) == 3


def test_careerplug_posting_seen_twice_is_partial(monkeypatch):
    # A sort that shifted mid-pull shows a posting on two pages.
    _serve(
        monkeypatch,
        _page([_CLINIC, _LICSW], _pager(1, 2)),
        _page([_LICSW], _pager(2, 2)),
    )
    with pytest.raises(PartialPull) as pulled:
        read_careerplug(_URL, "Ellie Mental Health")
    assert [p.url.rsplit("/", 1)[1] for p in pulled.value.postings] == ["3555479", "3708560"]


def test_careerplug_missing_tenant_fails(monkeypatch):
    # A tenant that does not exist redirects to the platform's sign in.
    _serve(monkeypatch, "<html>Sign in</html>", landed="https://app.careerplug.com/user/sign_in")
    with pytest.raises(ValueError, match="no CareerPlug tenant"):
        read_careerplug("https://no-such-tenant.careerplug.com/jobs", "Nobody")


@pytest.mark.parametrize(
    ("url", "listings_url", "slug"),
    [
        # The links the switched-off sources and their pages carried, 2026-11-28.
        ("https://ellie-careers.careerplug.com/jobs", _URL, "ellie-careers"),
        (
            "https://closets-by-design-wash-dc.careerplug.com/?embed=1",
            "https://closets-by-design-wash-dc.careerplug.com/jobs",
            "closets-by-design-wash-dc",
        ),
        (
            "https://ecotek-power-wash.careerplug.com/j/0oq7x8",
            "https://ecotek-power-wash.careerplug.com/jobs",
            "ecotek-power-wash",
        ),
        (
            "https://zingas-blinds-shutters-shades.careerplug.com/account?embed=1",
            "https://zingas-blinds-shutters-shades.careerplug.com/jobs",
            "zingas-blinds-shutters-shades",
        ),
        (
            "https://ellie-careers.careerplug.com/jobs/3671161/apps/new",
            _URL,
            "ellie-careers",
        ),
        (
            "https://ats.apscareerportal.com/jobs?subdomain=legaleaseplan",
            "https://legaleaseplan.apscareerportal.com/jobs",
            "legaleaseplan",
        ),
        (
            "https://FMMLA.apscareerportal.com/jobs",
            "https://fmmla.apscareerportal.com/jobs",
            "fmmla",
        ),
    ],
)
def test_every_careerplug_page_reduces_to_its_list(url, listings_url, slug):
    (board,) = careerplug_board_of(url)
    assert board.listings_url == listings_url
    assert board.slug == slug


@pytest.mark.parametrize(
    "url",
    [
        # The brand search spans every franchisee's tenant.
        "https://app.careerplug.com/jobs?brand=crunch",
        "https://www.careerplug.com/privacy/",
        "https://careerplug.com/",
        "https://ats.apscareerportal.com/jobs",
        "https://example.com/careerplug.com/jobs",
    ],
)
def test_a_careerplug_page_naming_no_tenant_names_no_board(url):
    assert careerplug_board_of(url) == ()
