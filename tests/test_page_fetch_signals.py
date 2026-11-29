"""What a fetched posting page says about the posting: a page that looks
like a block or challenge, and a redirect that means the posting is gone
(api.fetching)."""

from __future__ import annotations

from api import fetching


def test_looks_blocked_none_content():
    assert fetching.looks_blocked(None) is False


def test_looks_blocked_short_page():
    assert fetching.looks_blocked("short") is True


def test_looks_blocked_short_page_with_markers():
    for marker in ("just a moment", "access denied", "service unavailable"):
        page = f"{marker} " * 30
        assert 300 < len(page) < 6000
        assert fetching.looks_blocked(page) is True


def test_looks_blocked_long_real_posting_with_cloudflare_word():
    page = "We use cloudflare for our website. " + ("Great engineering culture. " * 300)
    assert len(page) > 6000
    assert fetching.looks_blocked(page) is False


def test_canonicalising_redirects_are_not_treated_as_closures():
    """Real boards rewrite a posting URL without moving the posting, and
    reading that as a closure marked 74 live jobs dead in production.

    Both examples are the actual redirects those sites serve.
    """
    from api.fetching import redirected_away

    # jobs.apple.com appends a title slug to the id.
    assert (
        redirected_away(
            "https://jobs.apple.com/en-us/details/200681316",
            "https://jobs.apple.com/en-us/details/200681316/cellular-layer-1-control",
        )
        is False
    )
    # careers.amd.com rewrites the path prefix but keeps the id.
    assert (
        redirected_away(
            "https://careers.amd.com/jobs/90297?icims=1",
            "https://careers.amd.com/careers-home/jobs/90297?icims=1",
        )
        is False
    )
    # An ATS migration that keeps the id is still the same posting.
    assert redirected_away("https://a.test/jobs/90297", "https://b.test/jobs/90297") is False
    # Losing the id is what actually signals the posting is gone.
    assert redirected_away("https://a.test/jobs/90297", "https://a.test/jobs") is True
    assert redirected_away("https://a.test/jobs/90297", "https://a.test/careers") is True


def test_redirected_away_detects_board_index_bounce():
    from api.fetching import redirected_away

    job = "https://job-boards.greenhouse.io/hpiq/jobs/6173700004"
    # The real failure: expired posting bounces to the board index.
    assert redirected_away(job, "https://job-boards.greenhouse.io/hpiq?error=true") is True
    assert redirected_away(job, "https://example.com/careers") is True
    # Benign variations must not read as a redirect.
    assert redirected_away(job, job) is False
    assert redirected_away(job, job + "/") is False
    assert redirected_away(job, job + "?utm_source=x") is False
    assert redirected_away(job, None) is False
