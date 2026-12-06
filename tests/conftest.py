"""Session bootstrap and the fixtures every test can ask for.

At import, before any test module loads: pick and validate a disposable
database, set DATABASE_URL, claim the database for this process, and migrate
it. Then the autouse fixtures give each test an empty database (or the corpus,
for corpus-marked tests), in-memory object storage, and no network or browser.
Row builders live in tests/factories.py, reached through the `f` fixture.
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
# The admin group is the default one (api.admin_groups); the suite's internal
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

from api import db  # noqa: E402  (import only after DATABASE_URL is set)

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
# string rather than picked, so it cannot collide with db.py's schema lock.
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
        db.init_schema()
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


from tests.auth_support import auth_headers  # noqa: E402
from tests.config_support import write_config  # noqa: E402
from tests.database_reset import reset_to_empty  # noqa: E402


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
def _payload_storage(monkeypatch, tmp_path):
    """Every paid request is frozen in payload storage before submission, so
    any test that submits needs a store. Each test gets an empty directory
    store behind the real configuration path, and never a configured real
    bucket. A test of storage itself passes its own store or replaces this
    one (tests.payload_store_support)."""
    import os

    import core.payloads.objects
    import core.payloads.stores

    core.payloads.stores.forget_moves()
    for name in [n for n in os.environ if n.startswith("JOBTRACKER_S3_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "payloads"))
    core.payloads.objects.forget_shared_stores()
    yield
    core.payloads.objects.forget_shared_stores()


@pytest.fixture(autouse=True)
def _one_machine_with_every_secret(monkeypatch):
    """Each test's worker holds every secret, as one machine does, and a task
    that reads a secret its kind does not declare fails the test that runs
    it (core.needs). A test of a worker without a secret sets its own."""
    from api.worker_lifecycle import capabilities
    from core import needs

    monkeypatch.setattr(capabilities, "_held", frozenset(needs.Need))
    monkeypatch.setattr(capabilities, "_cache", None)
    monkeypatch.setattr(needs, "strict", True)


@pytest.fixture(autouse=True)
def _cold_stale_caches():
    """Admin totals are cached per process (api.stale_cache); each test reads
    its own rows, not the previous test's totals."""
    from api import stale_cache

    stale_cache.clear_all()


@pytest.fixture(autouse=True)
def _no_browser(monkeypatch):
    """Fail if a test unexpectedly launches the browser tier.

    A measured suite run had zero browser calls across 1,353 tests. Tests
    that need this tier replace the stub explicitly. Raising identifies an
    accidental call instead of returning empty content.
    """
    import core.fetching.scrape

    def refuse(url):
        raise RuntimeError(f"tests do not launch a browser (asked for {url})")

    monkeypatch.setattr(core.fetching.scrape, "extract_url_content_ex", refuse)


@pytest.fixture(autouse=True)
def _clean_db(request):
    """Prepare the database population selected by each test marker.

    Unmarked tests start empty. Corpus tests share generated data and rebuild
    it after an unmarked reset.
    """
    if request.node.get_closest_marker("corpus"):
        from tests import corpus

        if not corpus.is_present():
            corpus.build()
        yield
        return

    reset_to_empty()
    yield


@pytest.fixture
def client(request):
    """The API, with the board's membership recomputed before any board or
    per-object read. In production a worker recomputes a person's board
    within a minute of a preference write and every board_refresh_minutes;
    the tests assert what the predicate admits, not the worker's timing, so
    the read itself triggers the recompute. A test that is ABOUT the timing
    opts out with the no_board_recompute marker."""
    from fastapi.testclient import TestClient

    from api.app import app
    from api.board import visibility

    tc = TestClient(app)
    if request.node.get_closest_marker("no_board_recompute"):
        return tc
    original = tc.request

    def recomputing(method, url, *args, **kwargs):
        headers = kwargs.get("headers") or {}
        path = str(url)
        sub = headers.get("X-User-Sub")
        if sub and path.startswith(("/v1/user/jobs", "/v1/requirements", "/v1/jobs/")):
            row = db.query_one("SELECT id FROM users WHERE sub = %s", (sub,))
            if row:
                visibility.recompute(row["id"])
        return original(method, url, *args, **kwargs)

    tc.request = recomputing  # type: ignore[method-assign]
    return tc


def _signed_in(client, sub: str, email: str, groups: list[str]) -> dict[str, str]:
    """Headers for a person whose user row the bootstrap route has created."""
    headers = auth_headers(sub, email, groups)
    resp = client.post("/v1/users/bootstrap", headers=headers)
    assert resp.status_code == 200, resp.text
    return headers


@pytest.fixture
def user_headers(client) -> dict:
    return _signed_in(client, "test-user", "user@example.com", ["internal-testers"])


@pytest.fixture
def other_user_headers(client) -> dict:
    """A second, unrelated signed-in user. Every object-level authorization
    test needs one, and the suite had none - which is why four cross-user
    holes sat open behind fully-correct route-level gating."""
    return _signed_in(client, "test-user-2", "user2@example.com", ["internal-testers"])


@pytest.fixture
def admin_headers(client) -> dict:
    return _signed_in(client, "test-admin", "admin@example.com", ["jobtracker-admins"])


@pytest.fixture
def openai_key(monkeypatch):
    """An instance holding the key its tasks' sanctioned models need. A fleet
    sweep runs on a provider the instance holds a key for, so a test of a
    sweep without one is a test of an instance that cannot run it
    (tests/test_task_model_keys.py)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")


@pytest.fixture
def f():
    """The row builders, as a fixture so a test reads `f.make_ready_job(...)`
    and does not need an import line per helper."""
    from tests import factories

    return factories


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
    """Write one app_config row for this test. The per-test reset reseeds the
    defaults, so nothing needs putting back."""
    return write_config


@pytest.fixture
def embeddings_on(monkeypatch):
    """Postings can be embedded: the endpoint's model is `m`, served at a url,
    and a live worker claims every kind. Returns the model's name."""
    from api import db, embedding_settings

    write_config("embedding_endpoint", {"url": "http://emb.test/v1", "model": "m"})
    monkeypatch.setattr(embedding_settings, "_url_read", None)
    db.execute("INSERT INTO worker_status (name, last_seen) VALUES ('embedder', now())")
    return "m"
