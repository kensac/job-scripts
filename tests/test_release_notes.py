"""The upgrade notes a release opens with (tools/release_notes.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "release_notes", Path(__file__).absolute().parents[1] / "tools" / "release_notes.py"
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


LABELS = {
    1: ["changelog:fix"],
    2: ["changelog:breaking-change", "renovate"],
    3: ["changelog:skip"],
    4: ["changelog:feature"],
    5: [],
    6: ["changelog:fix", "changelog:docs"],
}


def test_changes_are_filed_by_label_with_breaking_changes_first():
    text = release_notes.changes(
        ["Fix a thing (#1)", "Rename a setting (#2)", "Bump boto3 (#3)", "Add a board (#4)"],
        LABELS.__getitem__,
    )
    assert text.index("### Breaking changes") < text.index("### Features") < text.index("### Fixes")
    assert "- Rename a setting (#2)" in text and "- Fix a thing (#1)" in text
    assert "Bump boto3" not in text


def test_a_commit_the_notes_cannot_file_stops_the_release():
    with pytest.raises(release_notes.Unfiled) as raised:
        release_notes.changes(
            ["Pushed straight to main", "Unlabelled (#5)", "Two labels (#6)", "Fine (#1)"],
            LABELS.__getitem__,
        )
    problems = str(raised.value).splitlines()
    assert len(problems) == 3
    assert "names no pull request" in problems[0]
    assert "#5" in problems[1] and "#6" in problems[2]


def test_only_skipped_changes_say_so():
    assert "None to describe." in release_notes.changes(["Bump (#3)"], LABELS.__getitem__)
