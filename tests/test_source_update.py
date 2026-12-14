"""The bulk source update (api.sources.bulk_update and python -m
api.source_update): each row goes through the single edit's checks, in
order against the catalog the rows before it left, an unchanged row writes
nothing, and a preview keeps nothing and reports what applying does."""

from __future__ import annotations

import json
import sys

import pytest
from pydantic import ValidationError

from api import db, source_update
from api.sources import bulk_update
from api.sources.bulk_update import UpdateRow

GH = "https://boards-api.greenhouse.io/v1/boards/{}/jobs"
LEVER = "https://api.lever.co/v0/postings/{}?mode=json"


def _sources() -> dict[str, dict]:
    return {
        r["name"]: r
        for r in db.query(
            "SELECT name, listings_url, active, company, title_pattern, xmin::text AS version "
            "FROM sources"
        )
    }


def _existing() -> None:
    """Sources in the states a bulk update meets: switched off on a dead
    board, switched on, a stored copy of a board an active source reads, two
    switched-off copies of one board, and a Lever board with its company."""
    db.execute(
        "INSERT INTO sources (name, listings_url, active, company, title_pattern) VALUES "
        "('moved', %(dead)s, false, NULL, NULL), "
        "('running', %(running)s, true, 'Running', NULL), "
        "('reader', %(read)s, true, NULL, NULL), "
        "('copy', %(read)s, false, NULL, NULL), "
        "('twin_a', %(twin)s, false, NULL, NULL), "
        "('twin_b', %(twin)s, false, NULL, NULL), "
        "('lever_acme', %(lever)s, true, 'Acme', 'engineer')",
        {
            "dead": GH.format("dead"),
            "running": GH.format("running"),
            "read": GH.format("read"),
            "twin": GH.format("twin"),
            "lever": LEVER.format("acme"),
        },
    )


def _rows() -> list[UpdateRow]:
    return [
        # 0: repointed at the board's new home, on a format that never names
        # its company, with the company, and switched back on.
        UpdateRow(name="moved", listings_url=LEVER.format("moved"), company="Moved", active=True),
        # 1: switched off.
        UpdateRow(name="running", active=False),
        # 2: what is stored already, the company spelt with spaces round it.
        UpdateRow(name="lever_acme", company=" Acme ", active=True),
        # 3: no such source.
        UpdateRow(name="ghost", active=True),
        # 4: a Lever board without the company it needs.
        UpdateRow(name="running", listings_url=LEVER.format("nameless"), company=None),
        # 5: a second active reader of a board.
        UpdateRow(name="copy", active=True),
        # 6 and 7: two copies of one board switched on: the first passes,
        # and the second clashes with it.
        UpdateRow(name="twin_a", active=True),
        UpdateRow(name="twin_b", active=True),
        # 8: a pattern that does not compile, and 9: one past the limit.
        UpdateRow(name="running", title_pattern="(engineer"),
        UpdateRow(name="running", title_pattern="a" * 501),
        # 10: nothing to set.
        UpdateRow(name="running"),
        # 11: a null company clears it.
        UpdateRow(name="running", company=None),
    ]


def _outcomes(result) -> list[tuple[str, str, list[str], str | None]]:
    return [(r.outcome, r.name, r.changed, r.code) for r in result.rows]


def _expected(update: str) -> list[tuple[str, str, list[str], str | None]]:
    return [
        (update, "moved", ["listings_url", "company", "active"], None),
        (update, "running", ["active"], None),
        ("unchanged", "lever_acme", [], None),
        ("not_found", "ghost", [], None),
        ("refused", "running", [], "COMPANY_REQUIRED"),
        ("refused", "copy", [], "DUPLICATE_BOARD"),
        (update, "twin_a", ["active"], None),
        ("refused", "twin_b", [], "DUPLICATE_BOARD"),
        ("refused", "running", [], "BAD_TITLE_PATTERN"),
        ("refused", "running", [], "TITLE_PATTERN_TOO_LONG"),
        ("refused", "running", [], "EMPTY_PATCH"),
        (update, "running", ["company"], None),
    ]


def test_a_preview_reports_what_applying_does_and_keeps_nothing():
    _existing()
    before = _sources()

    preview = bulk_update.update_sources(_rows(), apply=False)

    assert _outcomes(preview) == _expected("would_update")
    assert preview.applied is False
    assert preview.counts.update == 4
    assert preview.counts.unchanged == 1
    assert preview.counts.not_found == 1
    assert preview.counts.refused == {
        "COMPANY_REQUIRED": 1,
        "DUPLICATE_BOARD": 2,
        "BAD_TITLE_PATTERN": 1,
        "TITLE_PATTERN_TOO_LONG": 1,
        "EMPTY_PATCH": 1,
    }
    assert _sources() == before

    applied = bulk_update.update_sources(_rows(), apply=True)

    assert _outcomes(applied) == _expected("updated")
    assert applied.counts == preview.counts
    stored = _sources()
    assert stored["moved"]["listings_url"] == LEVER.format("moved")
    assert stored["moved"]["company"] == "Moved"
    assert stored["moved"]["active"] is True
    assert stored["running"]["active"] is False
    assert stored["running"]["company"] is None
    assert stored["running"]["listings_url"] == GH.format("running")
    assert stored["running"]["title_pattern"] is None
    assert [stored[n]["active"] for n in ("reader", "copy", "twin_a", "twin_b")] == [
        True,
        False,
        True,
        False,
    ]


def test_an_unchanged_row_writes_nothing():
    _existing()
    before = _sources()

    result = bulk_update.update_sources(
        [UpdateRow(name="lever_acme", company="Acme", active=True, title_pattern="engineer")],
        apply=True,
    )

    assert _outcomes(result) == [("unchanged", "lever_acme", [], None)]
    # The row version moves on any write, a same-value one included.
    assert _sources() == before


def test_a_row_is_checked_against_the_catalog_the_rows_before_it_left():
    _existing()

    result = bulk_update.update_sources(
        [UpdateRow(name="reader", active=False), UpdateRow(name="copy", active=True)],
        apply=True,
    )

    assert _outcomes(result) == [
        ("updated", "reader", ["active"], None),
        ("updated", "copy", ["active"], None),
    ]
    stored = _sources()
    assert (stored["reader"]["active"], stored["copy"]["active"]) == (False, True)


def test_a_misspelt_field_is_refused_rather_than_dropped():
    with pytest.raises(ValidationError):
        UpdateRow.model_validate({"name": "moved", "listing_url": GH.format("new")})
    with pytest.raises(ValidationError):
        UpdateRow.model_validate({"name": "moved", "active": None})


def _run(monkeypatch, tmp_path, rows: list[dict], *flags: str) -> None:
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows))
    monkeypatch.setattr(sys, "argv", ["source_update", "--file", str(path), *flags])
    # The command closes the pool it ran on; the suite still needs it.
    monkeypatch.setattr(db.pool, "close", lambda: None)
    assert source_update.main() == 0


def test_the_command_previews_then_applies_one_line_per_row(monkeypatch, tmp_path, capsys):
    _existing()
    before = _sources()
    rows = [
        {"name": "moved", "listings_url": GH.format("moved"), "active": True},
        {"name": "copy", "active": True},
        {"name": "ghost", "active": False},
    ]

    _run(monkeypatch, tmp_path, rows, "--dry-run")
    *lines, counts = capsys.readouterr().out.splitlines()

    assert [line.split("\t")[:3] for line in lines] == [
        ["would_update", "moved", "listings_url,active"],
        ["refused:DUPLICATE_BOARD", "copy", ""],
        ["not_found", "ghost", ""],
    ]
    assert json.loads(counts) == {
        "applied": False,
        "counts": {"update": 1, "unchanged": 0, "not_found": 1, "refused": {"DUPLICATE_BOARD": 1}},
    }
    assert _sources() == before

    _run(monkeypatch, tmp_path, rows)
    *lines, counts = capsys.readouterr().out.splitlines()

    assert [line.split("\t")[0] for line in lines] == [
        "updated",
        "refused:DUPLICATE_BOARD",
        "not_found",
    ]
    assert json.loads(counts)["applied"] is True
    assert _sources()["moved"]["listings_url"] == GH.format("moved")
