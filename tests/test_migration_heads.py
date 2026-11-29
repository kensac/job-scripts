"""The migration graph stays deployable."""

from __future__ import annotations


def test_alembic_has_exactly_one_head():
    """Two sessions wrote migrations against the same parent and merged within
    minutes. Neither was wrong and they touched different tables, but alembic
    cannot pick between two heads - `upgrade head` fails outright, so nothing
    migrates and every deploy stops.

    Parallel work makes this a recurring hazard rather than a one-off, and it
    is invisible until something tries to migrate."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config("alembic.ini"))
    heads = script.get_heads()
    assert len(heads) == 1, f"{len(heads)} alembic heads: {heads}; add a merge revision"
