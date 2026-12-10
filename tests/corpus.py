"""Build synthetic rows from measured production shapes.

`tests/production_profile.json` supplies value distributions, null rates,
string lengths and timestamp ranges. Schema foreign keys and LINKS in
corpus_generator/config.py supply relationships. The corpus contains no
production rows and supports multiple users in pull request tests.

Do not encode writer invariants into generated rows: the fixture would make
the assertions about them true by construction. Whether production holds such
an invariant is a health detector's question (api.health). A corpus-marked
test's module imports `built_corpus`, which conftest's reset asks for in
place of emptying the database.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from api import db
from api.mail import current as mail_current
from api.schema import seed_defaults
from core.disposable_db import require_disposable_dsn
from tests.corpus_generator.config import (
    LINKS,
    PROFILE_PATH,
    SEED,
    SEEDED,
    SKIP,
    TARGET_JOBS,
    USERS,
)
from tests.corpus_generator.relationships import specialise
from tests.corpus_generator.rows import RowGenerator
from tests.corpus_generator.schema import Schema, insertion_order


def _copy_insert(table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    names = list(rows[0])
    collist = ", ".join(f'"{c}"' for c in names)
    # COPY into a constraint-free copy of the columns, then one INSERT that
    # keeps ON CONFLICT DO NOTHING. A statement per row was most of the
    # build: about 120,000 of them.
    with db.pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            db._as_query(
                f"CREATE TEMP TABLE corpus_rows ON COMMIT DROP AS "
                f"SELECT {collist} FROM {table} WITH NO DATA"
            )
        )
        with cur.copy(db._as_query(f"COPY corpus_rows ({collist}) FROM STDIN")) as copy:
            for row in rows:
                copy.write_row([row[c] for c in names])
        cur.execute(
            db._as_query(
                f"INSERT INTO {table} ({collist}) SELECT {collist} FROM corpus_rows "
                "ON CONFLICT DO NOTHING"
            )
        )


def _parent_columns(schema: Schema) -> dict[str, set[str]]:
    """For each parent table, the columns its children draw values from."""
    wanted: dict[str, set[str]] = {}
    for parent, column in list(schema.fks.values()) + list(LINKS.values()):
        wanted.setdefault(parent, set()).add(column)
    return wanted


def build(*, target_jobs: int = TARGET_JOBS) -> dict[str, int]:
    """Fill the current database with a corpus. Returns rows written per table.

    Destructive: everything is truncated first. The caller is the test suite,
    against a database whose name conftest has already refused to accept
    unless it is disposable.
    """
    _refuse_to_destroy_anything_that_matters()
    profile = json.loads(PROFILE_PATH.read_text())
    schema = Schema()

    tables = [
        t for t in profile["tables"] if t not in SKIP and t in schema.columns and t not in SEEDED
    ]
    scale = target_jobs / max(1, profile["tables"]["jobs"]["rows"])
    gen = RowGenerator(profile, schema, scale)
    wanted = _parent_columns(schema)

    everything = [t for t in schema.columns if t not in SKIP]
    db.execute(f"TRUNCATE TABLE {', '.join(everything)} RESTART IDENTITY CASCADE")
    seed_defaults()  # the TRUNCATE emptied app_config and group_budgets

    for table in SEEDED:
        for column in wanted.get(table, set()):
            gen.load_pool(table, column)

    written: dict[str, int] = {}
    for table in insertion_order(schema, tables):
        n = USERS if table == "users" else gen.row_count(table)
        rows = gen.rows(table, n)
        specialise(table, rows, gen)
        _copy_insert(table, rows)
        for column in wanted.get(table, set()):
            gen.load_pool(table, column)
        count = db.query_one(f"SELECT count(*) AS c FROM {table}")
        written[table] = int(count["c"]) if count else 0

    _materialise_boards()
    # The mail logs were drawn row by row, not appended through their writers,
    # so each message's current pointers are set here to what the writers
    # would have left: the newest row of each log. Assigned, not GREATEST, in
    # case the generator drew a value for the columns themselves.
    db.execute(
        f"""
        UPDATE email_messages m SET current_event_id = n.event_id, current_match_id = n.match_id
        FROM ({mail_current.NEWEST_IDS}) n WHERE m.id = n.message_id
        """
    )
    db.execute(
        "INSERT INTO app_config (key, value) VALUES ('testdb_corpus_seed', %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (
            db.jsonb(
                {
                    "seed": SEED,
                    "profile_measured_at": profile["measured_at"],
                    "fingerprint": fingerprint(),
                }
            ),
        ),
    )
    return written


def _refuse_to_destroy_anything_that_matters() -> None:
    """Reject a non-disposable database before truncating it. `make corpus`
    runs outside conftest's database-name guard."""
    require_disposable_dsn(os.environ["DATABASE_URL"])


def _materialise_boards() -> None:
    """Fill each user's working set through the application's own write
    (tasks.board.materialize_passing), not a hand-written INSERT, so a corpus
    test reads the working set the worker would have written rather than the
    corpus's idea of it."""
    from tasks.board import materialize_passing

    for row in db.query("SELECT id FROM users ORDER BY id"):
        materialize_passing(row["id"])


def fingerprint() -> str:
    """This generator plus the profile it reads, hashed.

    Presence alone is not enough to reuse a corpus. Editing the generator or
    re-measuring the profile leaves a database that still LOOKS built, so the
    suite reuses it and the change appears to have had no effect - which is a
    test that silently stopped being able to fail. Reproduced while checking
    exactly that: four deliberate breakages of the generator all still passed,
    against a corpus built before them.
    """
    generator_files = (
        Path(__file__),
        *sorted((Path(__file__).parent / "corpus_generator").glob("*.py")),
    )
    digest = hashlib.sha256()
    for path in (*generator_files, PROFILE_PATH):
        digest.update(path.relative_to(Path(__file__).parent).as_posix().encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]


def is_present() -> bool:
    """Whether the database holds a corpus built by this generator and profile."""
    row = db.query_one("SELECT value FROM app_config WHERE key = 'testdb_corpus_seed'")
    return bool(row) and row["value"].get("fingerprint") == fingerprint()


@pytest.fixture
def built_corpus() -> None:
    """The corpus in the database, built only when it is absent or stale.

    Requested by conftest's reset for a test marked `corpus`, not by the test:
    the module imports it (`from tests.corpus import built_corpus as
    built_corpus`) so that pytest can find it and the generator is a
    dependency of that module alone."""
    if not is_present():
        build()
