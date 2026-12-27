"""The bulk source import (api.sources.bulk_import and POST
/admin/sources/import): each row goes through the single create's checks,
a board already read is a duplicate of its keeper, a preview keeps nothing
and reports what applying does, a named bundle gets every created source
and keeper, and named followers follow it (also from python -m
api.source_import --follower)."""

from __future__ import annotations

import json
import sys

import pytest

from api import db, source_import
from api.problem import refusal_of
from api.sources import bulk_import, selection
from api.sources.bulk_import import ImportRow, Unresolved
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.sources import make_source
from tests.factories.users import make_user

GH = "https://boards-api.greenhouse.io/v1/boards/{}/jobs"
LEVER = "https://api.lever.co/v0/postings/{}?mode=json"
PATTERN = r"\b(software|engineer)\b"


def _sources() -> dict[str, dict]:
    return {
        r["name"]: r
        for r in db.query(
            "SELECT name, listings_url, active, company, description, title_pattern, "
            "pull_cap_hours FROM sources"
        )
    }


def _members(bundle: str) -> list[str] | None:
    row = db.query_one("SELECT members FROM source_groups WHERE name = %s", (bundle,))
    return None if row is None else list(row["members"])


def _existing() -> None:
    """A switched-on reader of `kept`, a switched-off reader of `off`, and a
    source named `taken` that reads a board of its own."""
    db.execute(
        "INSERT INTO sources (name, listings_url, active) VALUES "
        "('kept_reader', %s, true), ('off_reader', %s, false), ('taken', %s, true)",
        (GH.format("kept"), GH.format("off"), GH.format("taken")),
    )


def _rows() -> list[ImportRow | Unresolved]:
    return [
        # 0: a new board, with an interval and no pattern of its own.
        ImportRow(name="gh_new", listings_url=GH.format("new"), ingest_interval_hours=6),
        # 1: the same board in another case: a duplicate of row 0.
        ImportRow(name="gh_new_again", listings_url=GH.format("NEW")),
        # 2: a board a switched-on source reads, spelled in upper case.
        ImportRow(name="gh_kept", listings_url=GH.format("kept").upper()),
        # 3: a board only a switched-off source reads.
        ImportRow(name="gh_off", listings_url=GH.format("off")),
        # 4: Lever never names its company.
        ImportRow(name="lever_nameless", listings_url=LEVER.format("acme")),
        # 5: the same Lever board with its company: row 4 created nothing,
        # so this one is not its duplicate.
        ImportRow(name="lever_acme", listings_url=LEVER.format("acme"), company="Acme"),
        # 6: a pattern that does not compile.
        ImportRow(name="gh_bad", listings_url=GH.format("bad"), title_pattern="(software"),
        # 7: a pattern past the length a new write may have.
        ImportRow(name="gh_long", listings_url=GH.format("long"), title_pattern="a" * 501),
        # 8: a name another board's source holds.
        ImportRow(name="taken", listings_url=GH.format("elsewhere")),
        # 9: a row's own pattern wins over the import's; empty admits all.
        ImportRow(name="gh_all", listings_url=GH.format("all"), title_pattern=""),
        # 10: the resolver found no board.
        Unresolved("Nowhere Inc", "no ATS board found"),
    ]


def _outcomes(result) -> list[tuple[str, str | None, str | None]]:
    return [(r.outcome, r.source, r.code) for r in result.rows]


def _expected(create: str) -> list[tuple[str, str | None, str | None]]:
    return [
        (create, "gh_new", None),
        ("duplicate", "gh_new", None),
        ("duplicate", "kept_reader", None),
        ("duplicate", "off_reader", None),
        ("refused", None, "COMPANY_REQUIRED"),
        (create, "lever_acme", None),
        ("refused", None, "BAD_TITLE_PATTERN"),
        ("refused", None, "TITLE_PATTERN_TOO_LONG"),
        ("refused", None, "DUPLICATE_NAME"),
        (create, "gh_all", None),
        ("refused", None, "UNRESOLVED"),
    ]


def test_a_preview_reports_what_applying_does_and_keeps_nothing():
    _existing()
    before = _sources()

    preview = bulk_import.import_sources(
        _rows(), bundle="Imported", title_pattern=PATTERN, apply=False
    )

    assert _outcomes(preview) == _expected("would_create")
    assert preview.applied is False
    assert preview.counts.create == 3
    assert preview.counts.duplicate == 3
    assert preview.counts.refused == {
        "COMPANY_REQUIRED": 1,
        "BAD_TITLE_PATTERN": 1,
        "TITLE_PATTERN_TOO_LONG": 1,
        "DUPLICATE_NAME": 1,
        "UNRESOLVED": 1,
    }
    # Nothing written: no source, and no bundle.
    assert _sources() == before
    assert _members("Imported") is None
    assert preview.bundle is not None and preview.bundle.created is True

    applied = bulk_import.import_sources(
        _rows(), bundle="Imported", title_pattern=PATTERN, apply=True
    )

    assert _outcomes(applied) == _expected("created")
    assert applied.counts == preview.counts
    stored = _sources()
    assert set(stored) - set(before) == {"gh_new", "lever_acme", "gh_all"}
    assert stored["gh_new"]["active"] is True
    assert stored["gh_new"]["title_pattern"] == PATTERN
    assert stored["gh_new"]["pull_cap_hours"] == 6
    assert stored["lever_acme"]["company"] == "Acme"
    assert stored["gh_all"]["title_pattern"] is None
    # Created sources and every keeper, once each, in row order.
    assert _members("Imported") == ["gh_new", "kept_reader", "off_reader", "lever_acme", "gh_all"]
    assert applied.bundle is not None
    assert applied.bundle.added == _members("Imported")
    # A switched-off keeper says so: it reaches no follower until switched on.
    assert [r.source_active for r in applied.rows[2:4]] == [True, False]


def test_importing_again_finds_every_board_read_and_adds_nothing():
    _existing()
    bulk_import.import_sources(_rows(), bundle="Imported", title_pattern=None, apply=True)
    stored = _sources()

    again = bulk_import.import_sources(_rows(), bundle="Imported", title_pattern=None, apply=True)

    assert again.counts.create == 0
    assert [r.source for r in again.rows if r.outcome == "duplicate"] == [
        "gh_new",
        "gh_new",
        "kept_reader",
        "off_reader",
        # Row 4's board is read now, by the source row 5 created.
        "lever_acme",
        "lever_acme",
        "gh_all",
    ]
    assert _sources() == stored
    assert again.bundle is not None
    assert again.bundle.created is False
    assert again.bundle.added == []


def test_an_existing_bundle_keeps_its_members_and_gains_the_new_ones():
    _existing()
    db.execute(
        "INSERT INTO source_groups (name, members, description) "
        "VALUES ('Imported', ARRAY['taken', 'kept_reader'], 'kept as it was')"
    )

    result = bulk_import.import_sources(
        [
            ImportRow(name="gh_new", listings_url=GH.format("new")),
            ImportRow(name="gh_kept", listings_url=GH.format("kept")),
        ],
        bundle="Imported",
        title_pattern=None,
        apply=True,
    )

    assert _members("Imported") == ["taken", "kept_reader", "gh_new"]
    assert result.bundle is not None
    assert result.bundle.added == ["gh_new"]
    row = db.query_one("SELECT description FROM source_groups WHERE name = 'Imported'")
    assert row is not None and row["description"] == "kept as it was"


def test_without_a_bundle_no_bundle_is_written():
    bundles = db.query("SELECT name, members FROM source_groups")
    result = bulk_import.import_sources(
        [ImportRow(name="gh_new", listings_url=GH.format("new"))],
        bundle=None,
        title_pattern=None,
        apply=True,
    )

    assert result.bundle is None
    assert db.query("SELECT name, members FROM source_groups") == bundles
    assert "gh_new" in _sources()


def _report() -> list[dict]:
    """Rows as core.fetching.boards.resolve.report_row writes them."""

    def row(name, label, status, new_url, reason=None):
        return {
            "name": name,
            "label": label,
            "old_url": "https://example.test/careers",
            "status": status,
            "new_url": new_url,
            "format": None,
            "slug": None,
            "postings": 3,
            "partial": False,
            "sample_titles": [],
            "via": "page",
            "reason": reason,
            "detail": None,
            "rejected": [],
        }

    return [
        row("Acme Robotics", "vc:a16z", "resolved", GH.format("acmerobotics")),
        row("Acme Robotics (EU)", "vc:a16z", "resolved", GH.format("AcmeRobotics")),
        row("Nameless Co", "yc:W25", "unchanged", LEVER.format("nameless")),
        row("Nowhere", "yc:W25", "unresolved", None, "no ATS board found"),
    ]


def test_the_route_takes_the_resolver_report_previews_then_applies(client, admin_headers):
    body = {"report": _report(), "bundle": "  VC a16z  ", "dry_run": True}

    preview = client.post("/v1/admin/sources/import", json=body, headers=admin_headers)

    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["applied"] is False
    assert [(r["name"], r["outcome"], r["source"], r["code"]) for r in data["rows"]] == [
        ("greenhouse_acme_robotics", "would_create", "greenhouse_acme_robotics", None),
        ("greenhouse_acme_robotics_eu", "duplicate", "greenhouse_acme_robotics", None),
        # The report's name is the company, which a Lever board needs: it has one.
        ("lever_nameless_co", "would_create", "lever_nameless_co", None),
        ("Nowhere", "refused", None, "UNRESOLVED"),
    ]
    assert data["rows"][3]["message"] == "no ATS board found"
    assert data["counts"] == {"create": 2, "duplicate": 1, "refused": {"UNRESOLVED": 1}}
    assert _sources() == {}

    applied = client.post(
        "/v1/admin/sources/import", json={**body, "dry_run": False}, headers=admin_headers
    )

    assert applied.status_code == 200, applied.text
    assert [r["outcome"] for r in applied.json()["rows"]] == [
        "created",
        "duplicate",
        "created",
        "refused",
    ]
    stored = _sources()
    assert stored["greenhouse_acme_robotics"]["company"] == "Acme Robotics"
    assert stored["greenhouse_acme_robotics"]["description"] == "vc:a16z"
    assert stored["lever_nameless_co"]["company"] == "Nameless Co"
    assert _members("VC a16z") == ["greenhouse_acme_robotics", "lever_nameless_co"]


def test_the_route_takes_rows_and_refuses_both_inputs_or_neither(client, admin_headers):
    rows = [{"name": "gh_new", "listings_url": GH.format("new"), "company": "New"}]

    both = client.post(
        "/v1/admin/sources/import",
        json={"rows": rows, "report": _report(), "dry_run": True},
        headers=admin_headers,
    )
    neither = client.post("/v1/admin/sources/import", json={"dry_run": True}, headers=admin_headers)
    taken = client.post(
        "/v1/admin/sources/import", json={"rows": rows, "dry_run": False}, headers=admin_headers
    )

    assert both.status_code == 400 and both.json()["detail"]["code"] == "ONE_INPUT"
    assert neither.status_code == 400 and neither.json()["detail"]["code"] == "ONE_INPUT"
    assert taken.status_code == 200, taken.text
    assert [r["outcome"] for r in taken.json()["rows"]] == ["created"]
    assert taken.json()["bundle"] is None
    assert set(_sources()) == {"gh_new"}


def test_the_route_is_for_administrators(client, user_headers):
    refused = client.post(
        "/v1/admin/sources/import",
        json={"report": _report(), "dry_run": False},
        headers=user_headers,
    )

    assert refused.status_code == 403
    assert _sources() == {}


ICIMS = "https://careers-{}.icims.com/jobs/search"


def _resolved(name: str, new_url: str, slug: str | None = None) -> bulk_import.ResolvedBoard:
    return bulk_import.ResolvedBoard(name=name, status="resolved", new_url=new_url, slug=slug)


def _import_report(boards: list[bulk_import.ResolvedBoard], *, apply: bool):
    return bulk_import.import_sources(
        [bulk_import.from_report(board) for board in boards],
        bundle=None,
        title_pattern=None,
        apply=apply,
    )


def test_a_report_row_over_a_sources_limits_is_refused_and_the_others_are_added():
    long_label = _resolved("Labelled", GH.format("labelled")).model_copy(
        update={"label": "x" * 501}
    )
    applied = _import_report(
        [
            _resolved("A" * 201, GH.format("long")),
            long_label,
            _resolved("Fine", GH.format("fine")),
        ],
        apply=True,
    )

    assert _outcomes(applied) == [
        ("refused", None, "INVALID_ROW"),
        ("refused", None, "INVALID_ROW"),
        ("created", "greenhouse_fine", None),
    ]
    assert [(r.message or "").split(":")[0] for r in applied.rows] == ["company", "description", ""]
    assert set(_sources()) == {"greenhouse_fine"}


def test_a_name_another_board_holds_takes_the_board_after_it():
    """A second iCIMS tenant of a company a source already reads is a new
    board: it is named after its tenant, not refused."""
    db.execute(
        "INSERT INTO sources (name, listings_url, active, company) VALUES "
        "('icims_daifuku', %s, true, 'Daifuku')",
        (ICIMS.format("wyn"),),
    )
    before = _sources()
    boards = [_resolved("Daifuku", ICIMS.format("jbw"))]

    preview = _import_report(boards, apply=False)

    assert _outcomes(preview) == [("would_create", "icims_daifuku_careers_jbw", None)]
    assert preview.rows[0].name == "icims_daifuku_careers_jbw"
    assert _sources() == before

    applied = _import_report(boards, apply=True)

    assert _outcomes(applied) == [("created", "icims_daifuku_careers_jbw", None)]
    stored = _sources()
    assert stored["icims_daifuku_careers_jbw"]["listings_url"] == ICIMS.format("jbw")
    assert stored["icims_daifuku"]["listings_url"] == ICIMS.format("wyn")


def test_a_name_an_earlier_row_took_takes_the_board_after_it():
    """Two boards of one company in one import: the second is named after
    its board, the resolver's slug first; when that name is taken too, the
    row is refused."""
    db.execute(
        "INSERT INTO sources (name, listings_url, active) VALUES "
        "('greenhouse_beta', %s, true), ('greenhouse_beta_betaeu', %s, true)",
        (GH.format("beta"), GH.format("elsewhere")),
    )
    boards = [
        _resolved("Acme", GH.format("acme"), "acme"),
        _resolved("Acme", GH.format("acmeeu"), "acmeeu"),
        _resolved("Beta", GH.format("betaeu"), "betaeu"),
    ]
    expected = [
        ("greenhouse_acme", "greenhouse_acme", None),
        ("greenhouse_acme_acmeeu", "greenhouse_acme_acmeeu", None),
        ("greenhouse_beta_betaeu", None, "DUPLICATE_NAME"),
    ]

    preview = _import_report(boards, apply=False)
    applied = _import_report(boards, apply=True)

    assert [(r.name, r.source, r.code) for r in preview.rows] == expected
    assert [(r.name, r.source, r.code) for r in applied.rows] == expected
    assert applied.counts == preview.counts
    stored = _sources()
    assert stored["greenhouse_acme_acmeeu"]["listings_url"] == GH.format("acmeeu")
    assert stored["greenhouse_beta_betaeu"]["listings_url"] == GH.format("elsewhere")


def test_the_same_board_under_a_name_it_holds_is_still_a_duplicate():
    db.execute(
        "INSERT INTO sources (name, listings_url, active, company) VALUES "
        "('icims_daifuku', %s, true, 'Daifuku')",
        (ICIMS.format("wyn"),),
    )
    before = _sources()

    applied = _import_report([_resolved("Daifuku", ICIMS.format("WYN"))], apply=True)

    assert _outcomes(applied) == [("duplicate", "icims_daifuku", None)]
    assert _sources() == before


def test_followers_follow_the_bundle_in_the_same_transaction():
    follower, already = make_user(), make_user()
    make_source("held_elsewhere")
    selection.save_group("Imported", ["held_elsewhere"], "", None)
    selection.join_group(already, "Imported", only=False)
    rows = [ImportRow(name="gh_new", listings_url=GH.format("new"), company="New")]

    preview = bulk_import.import_sources(
        rows, bundle="Imported", title_pattern=None, apply=False, followers=[follower, already]
    )

    assert preview.bundle is not None
    assert preview.bundle.followed_by == [follower]
    assert selection.followed(follower) == set()
    assert "gh_new" not in _sources()

    applied = bulk_import.import_sources(
        rows, bundle="Imported", title_pattern=None, apply=True, followers=[follower, already]
    )

    assert applied.bundle is not None
    assert applied.bundle.followed_by == [follower]
    assert selection.followed(follower) == {"Imported"}
    assert selection.held(follower) == ["gh_new", "held_elsewhere"]


def test_following_a_switched_off_bundle_refuses_the_whole_import():
    follower = make_user()
    selection.save_group("Hidden", [], "", False)

    with pytest.raises(Exception) as refused:
        bulk_import.import_sources(
            [ImportRow(name="gh_new", listings_url=GH.format("new"))],
            bundle="Hidden",
            title_pattern=None,
            apply=True,
            followers=[follower],
        )

    problem = refusal_of(refused.value)
    assert problem is not None and problem.code == "NOT_FOUND"
    assert "gh_new" not in _sources()
    assert _members("Hidden") == []
    assert selection.followed(follower) == set()


def _run_cli(monkeypatch, tmp_path, *flags: str) -> int:
    path = tmp_path / "report.json"
    path.write_text(json.dumps(_report()))
    monkeypatch.setattr(sys, "argv", ["source_import", "--report", str(path), *flags])
    # The command closes the pool it ran on; the suite still needs it.
    monkeypatch.setattr(db.pool, "close", lambda: None)
    return source_import.main()


def test_the_command_makes_followers_follow_the_bundle(monkeypatch, tmp_path, capsys):
    follower = make_user(email="reader@example.test")
    flags = ("--bundle", "VC a16z", "--follower", "Reader@example.test")

    assert _run_cli(monkeypatch, tmp_path, *flags, "--dry-run") == 0

    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["applied"] is False
    assert summary["bundle"]["followed_by"] == [follower]
    assert selection.followed(follower) == set()
    assert _sources() == {}

    assert _run_cli(monkeypatch, tmp_path, *flags) == 0

    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["bundle"]["followed_by"] == [follower]
    assert selection.followed(follower) == {"VC a16z"}
    assert selection.held(follower) == ["greenhouse_acme_robotics", "lever_nameless_co"]
    recompute = db.query_one(
        "SELECT count(*) AS n FROM tasks WHERE kind = 'recompute_board' "
        "AND (payload->>'user_id')::bigint = %s",
        (follower,),
    )
    assert recompute == {"n": 1}


def test_the_command_refuses_an_unknown_follower_before_importing(monkeypatch, tmp_path, capsys):
    flags = ("--bundle", "VC a16z", "--follower", "nobody@example.test")

    assert _run_cli(monkeypatch, tmp_path, *flags) == 1

    assert "no account has the id or email 'nobody@example.test'" in capsys.readouterr().err
    assert _sources() == {}
    assert _members("VC a16z") is None


def test_the_command_refuses_followers_without_a_bundle(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as usage:
        _run_cli(monkeypatch, tmp_path, "--follower", "1")
    assert usage.value.code == 2
    assert _sources() == {}
