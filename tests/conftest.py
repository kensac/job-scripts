"""Session bootstrap and the fixtures every test can ask for.

At import, before any test module loads: pick and validate a disposable
database, set DATABASE_URL, claim the database for this process, and migrate
it. Then the autouse fixtures give each test an empty database (or the corpus,
for corpus-marked tests), in-memory object storage, and no network or browser.

Every test depends on what this file imports, so it imports only what every
test needs. A fixture that needs more lives beside what it provides, and a
test module imports it by name (`from tests.client_support import client as
client`): the API client and signed-in headers in tests/client_support.py,
the generated corpus in tests/corpus.py. A test that does not use the app
then does not import it. The guards over what only some tests load (the
browser fetch, payload storage, a worker's capabilities) name their modules
by string and apply where a test loaded them (tests/module_guards.py).
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# Must be set before api.auth / api.crypto are imported anywhere.
os.environ.setdefault("JOBTRACKER_SERVICE_TOKEN", "test-service-token")
os.environ.setdefault("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
# The admin group is the default one (api.identity); the suite's internal
# tier is named here, because an instance has none by default.
os.environ.setdefault("JOBTRACKER_INTERNAL_GROUPS", "internal-testers")

from core.disposable_db import require_disposable_dsn  # noqa: E402
from tests import database_bootstrap  # noqa: E402

# gw0, gw1 ... under xdist; unset in a serial run. A scratch server is already
# one per process, so only a shared TEST_DATABASE_URL needs splitting.
_XDIST_WORKER = os.environ.get("PYTEST_XDIST_WORKER")

if os.environ.get("TEST_DATABASE_URL"):
    # The per-test reset empties tables, so validate before opening the pool.
    _dsn = os.environ["TEST_DATABASE_URL"]
    require_disposable_dsn(_dsn)
    os.environ["DATABASE_URL"] = (
        database_bootstrap.worker_database(_dsn, _XDIST_WORKER) if _XDIST_WORKER else _dsn
    )
else:
    os.environ["DATABASE_URL"] = database_bootstrap.start_scratch_postgres()

# Imported only once DATABASE_URL is set.
from api import db, schema, stale_cache  # noqa: E402

# One pytest process per database, enforced rather than assumed.
#
# The autouse fixture below empties every mutable table between tests. Two
# runs sharing a database therefore delete each other's rows mid-test, and the
# symptom is never a reset error - it is a foreign key violation on an id
# that existed when the row was read and did not when it was written, with the
# id varying run to run. Reproduced deterministically: two concurrent runs of
# tests/test_mail_match_*.py against one database produced 1 and 3 failures
# with "Key (user_id)=(4) is not present in table users" and "Key (job_id)=(5)
# is not present in table jobs". Each run passes alone.
#
# That looks exactly like a bug in whatever code the losing test happened to
# be exercising, which is what makes it expensive: the reader debugs their own
# change. The container's PORT is already derived from the checkout so
# parallel worktrees cannot collide, but two runs in ONE checkout still can -
# a second terminal, or a full-suite run started while another is going.
#
# An advisory lock is the cheapest thing that converts silent corruption into
# a sentence. It is per-database and released when this connection closes, so
# a crashed run does not wedge the next one. The key is derived from a fixed
# string rather than picked, so it cannot collide with api.schema's lock.
_EXCLUSIVE_KEY = int.from_bytes(
    hashlib.sha256(b"jobtracker-pytest-exclusive").digest()[:8], "big", signed=True
)


def _claim_database_exclusively() -> None:
    conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
    row = conn.execute("SELECT pg_try_advisory_lock(%s) AS got", (_EXCLUSIVE_KEY,)).fetchone()
    if not (row and row[0]):
        conn.close()
        raise RuntimeError(
            "another pytest run is already using this database "
            f"({urlparse(os.environ['DATABASE_URL']).path.lstrip('/')}).\n"
            "Two runs sharing one database empty each other's tables between "
            "tests, which surfaces as foreign key violations on ids that "
            "vanished mid-test - in whichever test happened to lose the race, "
            "not in the one that caused it.\n"
            "Wait for the other run, or point TEST_DATABASE_URL at a different "
            "database."
        )
    # Held for the life of the process; never closed explicitly, so the lock
    # outlives every fixture and is released only when this process exits.
    globals()["_exclusive_conn"] = conn


_claim_database_exclusively()


_PGVECTOR_HELP = (
    "This Postgres has no pgvector, and a migration needs it.\n"
    "Point the suite at one that does:\n"
    "    make testdb-up\n"
    # Not restated here. The container's port is derived from the checkout path
    # so that parallel worktrees cannot share one database, which means this
    # file cannot know it - and a second hardcoded copy would be wrong for
    # every checkout but one.
    '    # then export the line it prints, or: eval "$(make testdb-url)"\n'
    "Prod and CI both run pgvector; a local install without it is the odd one out."
)


def _provision() -> None:
    """Migrate the test database and explain a missing pgvector extension.

    Alembic and SQLAlchemy wrap the database error. Search its cause chain
    for the extension name rather than catching only psycopg's exception.
    Check after migration fails, since some schemas may not need pgvector.
    """
    try:
        schema.init_schema()
    except Exception as exc:
        text = " ".join(str(e) for e in _exception_chain(exc))
        if "vector.control" not in text and 'extension "vector"' not in text:
            raise
        raise RuntimeError(_PGVECTOR_HELP) from exc


def _exception_chain(exc: BaseException) -> list[BaseException]:
    chain, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        chain.append(exc)
        exc = exc.__cause__ or exc.__context__  # type: ignore[assignment]
    return chain


_provision()


def pytest_sessionfinish(session, exitstatus) -> None:
    database_bootstrap.stop_scratch_postgres()


def pytest_configure(config) -> None:
    """Keep the corpus tests together when the run is parallel.

    xdist's default `load` hands the next test to whichever worker is free,
    which would scatter the corpus tests across all of them and have each
    worker build the corpus for itself. `loadgroup` honours the xdist_group
    marker applied below, so they land on one worker and it is built once.
    """
    if getattr(config.option, "numprocesses", None) and config.option.dist == "load":
        config.option.dist = "loadgroup"


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items) -> None:
    """Run corpus tests together after tests that reset the database.

    Interleaving once caused four corpus builds of about six seconds each.
    This hook runs before CI shard assignment so each shard keeps its corpus
    tests at the end.
    """
    corpus = [item for item in items if item.get_closest_marker("corpus")]
    if not corpus:
        return
    for item in corpus:
        item.add_marker(pytest.mark.xdist_group("corpus"))
    items[:] = [item for item in items if not item.get_closest_marker("corpus")] + corpus


from tests.config_support import write_config  # noqa: E402
from tests.database_reset import reset_to_empty  # noqa: E402
from tests.module_guards import guard_late_imports, loaded  # noqa: E402


@pytest.fixture(autouse=True)
def _late_imports_refused(request):
    """The guards below apply to the product modules this process has
    loaded, so a guarded module first imported during the test would go
    unguarded; it raises instead (tests.module_guards). Every guard asks for
    this fixture, so the refusal is on before any of them looks."""
    with guard_late_imports(request.node.nodeid):
        yield


@pytest.fixture(autouse=True)
def _no_network_static_fetch(monkeypatch):
    """The browserless fetch tier is seeded on, and it is a real HTTP client.
    A test that stubs the browser and lets the tier run would fetch the
    posting for real (one did, and got a real page). Every test starts with
    the tier failing closed, so the browser stub is reached exactly as before;
    a test of the tier itself replaces this with its own stub."""
    import curl_cffi.requests as cffi_requests

    def refuse(url, **kw):
        raise RuntimeError("tests do not reach the network")

    monkeypatch.setattr(cffi_requests, "get", refuse)


@pytest.fixture(autouse=True)
def _payload_storage(monkeypatch, tmp_path, _late_imports_refused):
    """Every paid request is frozen in payload storage before submission, so
    any test that submits needs a store. Each test gets an empty directory
    store behind the real configuration path, and never a configured real
    bucket. A test of storage itself passes its own store or replaces this
    one (tests.payload_store_support).

    The configuration is the environment, set for every test. What the
    payload modules cached from an earlier test's is dropped only where they
    are loaded: unloaded, they hold nothing."""
    if stores := loaded("core.payloads.stores"):
        stores.forget_moves()
    for name in [n for n in os.environ if n.startswith("JOBTRACKER_S3_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "payloads"))
    objects = loaded("core.payloads.objects")
    if objects:
        objects.forget_shared_stores()
    yield
    if objects:
        objects.forget_shared_stores()


@pytest.fixture(autouse=True)
def _one_machine_with_every_secret(monkeypatch, _late_imports_refused):
    """Each test's worker holds every secret, as one machine does, and a task
    that reads a secret its kind does not declare fails the test that runs
    it (core.needs). A test of a worker without a secret sets its own."""
    if capabilities := loaded("api.worker_lifecycle.capabilities"):
        monkeypatch.setattr(capabilities, "_held", frozenset(capabilities.Need))
        monkeypatch.setattr(capabilities, "_cache", None)
    if needs := loaded("core.needs"):
        monkeypatch.setattr(needs, "strict", True)


@pytest.fixture(autouse=True)
def _holding_nothing(_late_imports_refused):
    """A test that claims by hand (api.worker._claim_task) holds the task as
    the worker does until a run of it ends; the next test holds none."""
    yield
    if worker := loaded("api.worker"):
        with worker._in_flight_lock:
            worker._in_flight.clear()


@pytest.fixture(autouse=True)
def _cold_stale_caches():
    """Admin totals are cached per process (api.stale_cache); each test reads
    its own rows, not the previous test's totals."""
    stale_cache.clear_all()


@pytest.fixture(autouse=True)
def _no_browser(monkeypatch, _late_imports_refused):
    """Fail if a test unexpectedly launches the browser tier.

    A measured suite run had zero browser calls across 1,353 tests. Tests
    that need this tier replace the stub explicitly. Raising identifies an
    accidental call instead of returning empty content. A test that never
    loads the browser fetch has none to refuse.
    """
    scrape = loaded("core.fetching.scrape")
    if scrape is None:
        return

    def refuse(url):
        raise RuntimeError(f"tests do not launch a browser (asked for {url})")

    monkeypatch.setattr(scrape, "extract_url_content_ex", refuse)


@pytest.fixture(autouse=True)
def _clean_db(request):
    """Prepare the database population selected by each test marker.

    Unmarked tests start empty. Corpus tests share generated data and rebuild
    it after an unmarked reset, through tests.corpus.built_corpus, which each
    corpus test module imports so that only those modules depend on the
    generator.
    """
    if request.node.get_closest_marker("corpus"):
        try:
            request.getfixturevalue("built_corpus")
        except pytest.FixtureLookupError:
            pytest.fail(
                "A corpus test imports the corpus it reads: "
                "from tests.corpus import built_corpus as built_corpus"
            )
        yield
        return

    reset_to_empty()
    yield


@pytest.fixture
def openai_key(monkeypatch):
    """An instance holding the key its tasks' sanctioned models need. A fleet
    sweep runs on a provider the instance holds a key for, so a test of a
    sweep without one is a test of an instance that cannot run it
    (tests/test_task_model_keys.py)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")


@pytest.fixture
def runs_permitted():
    """Permit a non-admin test user to start a filter run.

    The default policy is admin-only because runs rejudge the catalog. Three
    filter edits cost $10.27 on 2026-09-08. Tests of run behavior temporarily
    open the app_config policy so permission does not mask their subject.
    """
    write_config("filter_run_groups", ["*"])
    yield
    db.execute("DELETE FROM app_config WHERE key = 'filter_run_groups'")


@pytest.fixture
def set_config():
    """Write one app_config row for this test. The per-test reset empties
    app_config, so nothing needs putting back."""
    return write_config
