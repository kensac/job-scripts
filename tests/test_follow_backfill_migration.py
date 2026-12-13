"""c3e8a1f05d72 follows exactly the bundles a person holds whole, and leaves
every person's set of sources as it was."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from api import db
from api.sources import selection
from tests.factories.sources import make_source
from tests.factories.users import make_user

_PATH = (
    Path(__file__).parents[1] / "alembic" / "versions" / "c3e8a1f05d72_follow_fully_held_bundles.py"
)


def _upgrade() -> None:
    spec = importlib.util.spec_from_file_location("follow_backfill", _PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = sa.create_engine(
        os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://")
    )
    try:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
    finally:
        engine.dispose()


def test_follows_bundles_held_whole_only():
    uid, other = make_user(), make_user()
    for name, active in (("a", True), ("b", True), ("c", True), ("off", False)):
        make_source(name, active=active)
    # Held whole (the switched-off member is not on offer), held in part,
    # and held by nobody.
    selection.save_group("whole", ["a", "off"], "", None)
    selection.save_group("part", ["a", "b"], "", None)
    selection.save_group("none", ["c"], "", None)
    selection.replace(uid, ["a"])
    selection.replace(other, ["b", "c"])
    before = (selection.held(uid), selection.held(other))

    _upgrade()
    _upgrade()

    assert selection.followed(uid) == {"whole"}
    assert selection.followed(other) == {"none"}
    assert (selection.held(uid), selection.held(other)) == before
    assert db.query_one("SELECT count(*) AS n FROM user_source_groups") == {"n": 2}
