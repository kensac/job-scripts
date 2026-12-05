"""The upgrade notes a release opens with (tools/release_notes.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "release_notes", Path(__file__).resolve().parents[1] / "tools" / "release_notes.py"
)
assert _spec and _spec.loader
release_notes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_notes)

TAGS = ["v0.9.0", "v1.0.0", "v1.2.0", "v1.10.0", "v2.0.0-rc.1", "v1.2.1", "not-a-release"]


@pytest.mark.parametrize(
    "tag, previous",
    [
        ("v1.10.1", "v1.10.0"),  # by version, not by text: 1.10 is after 1.2
        ("v1.2.1", "v1.2.0"),
        ("v2.0.0", "v1.10.0"),  # a prerelease is never what one upgrades from
        ("v2.0.0-rc.2", "v1.10.0"),
        ("v0.9.0", None),
    ],
)
def test_a_release_is_compared_with_the_newest_earlier_release(tag, previous):
    assert release_notes.previous_release(tag, TAGS) == previous


def test_a_tag_that_is_not_a_release_is_refused():
    with pytest.raises(ValueError):
        release_notes.previous_release("nightly", TAGS)


def test_the_notes_name_every_migration_and_setting_change():
    text = release_notes.notes(
        "v1.3.0", "v1.2.0", ["payload_stores: each store"], {"NEW_ONE"}, {"OLD_ONE"}
    )
    assert "compared here with v1.2.0" in text
    assert "- payload_stores: each store" in text
    assert "- `NEW_ONE`" in text and "- `OLD_ONE`" in text


def test_nothing_to_say_is_said():
    text = release_notes.notes("v1.3.0", "v1.2.0", [], set(), set())
    assert text.count(" none.") == 3
