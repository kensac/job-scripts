"""The instance's URL: one variable, read one way, and nothing guessed."""

from __future__ import annotations

import pytest

from api import instance


def test_the_url_is_kept_without_a_trailing_slash():
    assert instance.parse_public_url(" https://jobs.example.test/tracker/ ") == (
        "https://jobs.example.test/tracker"
    )


def test_unset_is_no_url_not_a_guess():
    assert instance.read_public_url({}) is None
    assert instance.read_public_url({"JOBTRACKER_PUBLIC_URL": ""}) is None


@pytest.mark.parametrize(
    "raw",
    ["jobs.example.test", "/tracker", "ftp://jobs.example.test", "https://jobs.example.test/?a=1"],
)
def test_a_url_links_cannot_be_built_from_is_refused(raw):
    with pytest.raises(ValueError, match="JOBTRACKER_PUBLIC_URL"):
        instance.parse_public_url(raw)


def test_the_old_name_is_read_only_when_the_new_one_is_unset():
    old = {"JOBTRACKER_APP_URL": "https://old.example.test/app"}
    assert instance.read_public_url(old) == "https://old.example.test/app"
    both = {**old, "JOBTRACKER_PUBLIC_URL": "https://new.example.test"}
    assert instance.read_public_url(both) == "https://new.example.test"


def test_links_are_paths_under_the_url(monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://jobs.example.test/tracker")
    assert instance.link(instance.BOARD) == "https://jobs.example.test/tracker"
    assert instance.link(instance.GMAIL_CALLBACK) == (
        "https://jobs.example.test/tracker/settings/gmail/callback"
    )
    monkeypatch.setattr(instance, "PUBLIC_URL", None)
    assert instance.link(instance.UNSUBSCRIBE) is None
