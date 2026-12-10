"""The update check: off unless an administrator turns it on, and then one
`release_available` alert while a newer release than this one is out.

Off by default because the instance contacts nothing it was not configured
to. These tests pin that it asks nothing while off, flags only a newer
release, never flags a build of main, and survives GitHub being away.
"""

from __future__ import annotations

import httpx
import pytest

from api import db
from api.health import detectors, releases
from core import build


def _turn(on: bool) -> None:
    db.execute(
        "INSERT INTO app_config (key, value) VALUES ('update_check', %s::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        ("true" if on else "false",),
    )


@pytest.fixture
def github(monkeypatch):
    """GitHub's answer for releases/latest, and how often it was asked."""
    asked = []
    answer = {"status": 200, "tag": "v1.5.0"}

    def get(url, **kwargs):
        asked.append(url)
        if answer["status"] is None:
            raise httpx.ConnectError("unreachable")
        request = httpx.Request("GET", url)
        return httpx.Response(answer["status"], json={"tag_name": answer["tag"]}, request=request)

    monkeypatch.setattr(releases.httpx, "get", get)
    monkeypatch.setattr(releases, "_last", None)
    monkeypatch.setattr(build, "RELEASE", "1.4.0")
    return answer, asked


def test_off_by_default_and_asks_nothing(github):
    _, asked = github
    assert releases._detect_release() == []
    assert asked == []


def test_a_newer_release_opens_one_alert(github):
    _turn(True)
    [finding] = releases._detect_release()
    assert finding["kind"] == "release_available"
    assert finding["subject"] == "v1.5.0"
    assert finding["detail"]["running"] == "1.4.0"
    assert "releases/tag/v1.5.0" in finding["message"]


def test_the_same_or_an_older_release_is_quiet(github):
    answer, _ = github
    _turn(True)
    for tag in ("v1.4.0", "v1.3.9", "not-a-version"):
        answer["tag"] = tag
        releases._last = None
        assert releases._detect_release() == [], tag


def test_a_build_of_main_is_never_flagged(github, monkeypatch):
    _, asked = github
    _turn(True)
    monkeypatch.setattr(build, "RELEASE", None)
    assert releases._detect_release() == []
    assert asked == []


def test_nothing_published_yet_is_quiet(github):
    answer, _ = github
    _turn(True)
    answer["status"] = 404
    assert releases._detect_release() == []


def test_github_is_asked_at_most_every_few_hours(github):
    _, asked = github
    _turn(True)
    releases._detect_release()
    releases._detect_release()
    assert len(asked) == 1


def test_github_away_keeps_the_last_answer(github, monkeypatch):
    answer, _ = github
    _turn(True)
    assert releases._detect_release()
    answer["status"] = None
    monkeypatch.setattr(releases, "_CHECK_EVERY", 0.0)
    assert releases._detect_release(), "an unreachable GitHub must not resolve the alert"
    monkeypatch.setattr(releases, "_last", None)
    assert releases._detect_release() == []


def test_the_detector_runs_in_the_health_run(github):
    _turn(True)
    run = detectors.detect()
    assert "_detect_release" in {o.name for o in run.outcomes}
    assert any(f["kind"] == "release_available" for f in run)


@pytest.mark.parametrize(
    ("candidate", "running", "newer"),
    [
        ("1.5.0", "1.4.0", True),
        ("1.10.0", "1.9.0", True),
        ("2.0.0", "1.99.99", True),
        ("1.4.0", "1.4.0-rc.1", True),
        ("1.4.0-rc.1", "1.4.0", False),
        ("1.4.0", "1.4.1", False),
        ("garbage", "1.4.0", False),
    ],
)
def test_is_newer(candidate, running, newer):
    assert releases.is_newer(candidate, running) is newer
