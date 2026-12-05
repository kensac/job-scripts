"""api.database_requirements: what a database must offer before the
application migrates it. The refusals are judged on fabricated catalog
answers; the test database itself must pass."""

from __future__ import annotations

import psycopg
import pytest

from api import database_requirements as req
from api.database_requirements import Extension, Facts
from core.pool import DATABASE_URL


def _facts(**overrides) -> Facts:
    good = {
        "server_version_num": 180001,
        "database": "app",
        "schema": "public",
        "can_create_in_schema": True,
        "extensions": (
            Extension("vector", "0.8.0", "0.8.0", False, None),
            Extension("pg_trgm", "1.6", "1.6", True, None),
        ),
        "backend_pids": (41, 41, 41),
    }
    return Facts(**{**good, **overrides})


def _with_vector(ext: Extension) -> tuple[Extension, ...]:
    return (ext, Extension("pg_trgm", "1.6", "1.6", True, None))


def test_a_database_with_everything_has_no_problems():
    assert req.problems(_facts()) == []


def test_an_old_server_is_refused_with_the_minimum():
    (problem,) = req.problems(_facts(server_version_num=130015))
    assert "PostgreSQL 13 is older than the minimum, 14" in problem


def test_the_minimum_major_itself_is_accepted():
    assert req.problems(_facts(server_version_num=req.MIN_SERVER_MAJOR * 10000)) == []


def test_a_role_without_create_on_its_schema_is_told_the_grant():
    (problem,) = req.problems(_facts(can_create_in_schema=False))
    assert 'GRANT CREATE ON SCHEMA "public"' in problem


def test_no_schema_on_the_search_path_is_refused():
    (problem,) = req.problems(_facts(schema=None, can_create_in_schema=False))
    assert "search_path" in problem


def test_an_extension_the_server_does_not_offer_is_named():
    (problem,) = req.problems(
        _facts(extensions=_with_vector(Extension("vector", None, None, False, None)))
    )
    assert "install the vector package 0.7.0 or newer" in problem


def test_an_installed_vector_without_halfvec_is_refused():
    (problem,) = req.problems(
        _facts(extensions=_with_vector(Extension("vector", "0.6.2", "0.8.0", False, None)))
    )
    assert "ALTER EXTENSION vector UPDATE" in problem


def test_an_offered_vector_too_old_is_refused():
    (problem,) = req.problems(
        _facts(extensions=_with_vector(Extension("vector", None, "0.5.1", False, None)))
    )
    assert "offered only at 0.5.1" in problem


def test_an_extension_this_role_cannot_create_names_the_cause():
    denied = Extension(
        "vector", None, "0.8.0", False, 'permission denied to create extension "vector"'
    )
    (problem,) = req.problems(_facts(extensions=_with_vector(denied)))
    assert "permission denied" in problem and "CREATE EXTENSION vector" in problem
    assert "superuser" in problem


def test_a_trusted_extension_this_role_cannot_create_names_the_database_grant():
    denied = Extension("pg_trgm", None, "1.6", True, "permission denied to create extension")
    (problem,) = req.problems(
        _facts(extensions=(Extension("vector", "0.8.0", "0.8.0", False, None), denied))
    )
    assert 'GRANT CREATE ON DATABASE "app"' in problem


def test_an_offered_extension_this_role_can_create_is_fine():
    assert (
        req.problems(
            _facts(extensions=_with_vector(Extension("vector", None, "0.8.0", False, None)))
        )
        == []
    )


def test_a_transaction_mode_pooler_is_refused_on_differing_pids():
    (problem,) = req.problems(_facts(backend_pids=(41, 57, 41)))
    assert "session mode" in problem and "41, 57" in problem


def test_every_problem_is_reported_at_once():
    found = req.problems(
        _facts(server_version_num=120000, can_create_in_schema=False, backend_pids=(1, 2, 3))
    )
    assert len(found) == 3


def test_the_test_database_meets_the_requirements():
    req.check(DATABASE_URL)


def test_the_extension_probe_creates_nothing():
    """The probe of an extension this database offers but has not installed
    succeeds and leaves it uninstalled."""
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        row = conn.execute(
            "SELECT name FROM pg_available_extensions WHERE installed_version IS NULL "
            "AND name IN ('citext', 'unaccent', 'hstore', 'pgcrypto') ORDER BY name LIMIT 1"
        ).fetchone()
        if row is None:
            pytest.skip("no uninstalled contrib extension to probe on this server")
        assert req._probe_create(conn, row[0]) is None
        installed = conn.execute(
            "SELECT 1 FROM pg_extension WHERE extname = %s", (row[0],)
        ).fetchone()
    assert installed is None


def test_a_direct_connection_is_one_server_process():
    with (
        psycopg.connect(DATABASE_URL, autocommit=True) as conn,
        psycopg.connect(DATABASE_URL, autocommit=True) as other,
    ):
        pids = req._server_pids(conn, other)
    assert len(pids) == 3 and len(set(pids)) == 1


def test_a_refused_database_stops_startup_with_one_message(monkeypatch):
    monkeypatch.setattr(req, "inspect", lambda conn, other: _facts(server_version_num=130000))
    with pytest.raises(req.DatabaseRequirementsError, match="older than the minimum"):
        req.check(DATABASE_URL)
