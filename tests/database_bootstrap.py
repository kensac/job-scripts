"""Create the disposable databases a test session runs against.

conftest picks one of two: a scratch Postgres started here when no
TEST_DATABASE_URL is set, or a database derived from that URL for each process
that runs beside others (an xdist worker, or a Bazel test target). Nothing
here imports api.db, because api.db reads DATABASE_URL once at import and
conftest sets it from what these functions return.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from core.disposable_db import require_disposable_name

# Set once a scratch server is running; stop_scratch_postgres calls it.
_stop_scratch_server: Callable[[], None] | None = None


def _run_or_raise(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{result.stderr}")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _pg_bindir() -> str:
    if not shutil.which("pg_config"):
        raise RuntimeError(
            "pg_config not found on PATH; install postgresql or set TEST_DATABASE_URL"
        )
    out = subprocess.run(["pg_config", "--bindir"], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def start_scratch_postgres() -> str:
    """Start a throwaway Postgres on a free port and return its URL."""
    global _stop_scratch_server
    bindir = _pg_bindir()
    scratch_dir = Path(tempfile.mkdtemp(prefix="jobtracker-test-pg-"))
    data_dir = scratch_dir / "data"
    port = _free_port()
    _run_or_raise(
        [f"{bindir}/initdb", "-D", str(data_dir), "-U", "postgres", "--auth=trust", "-E", "UTF8"]
    )
    # -l redirects postgres's own stdout/stderr to a file; without it, the
    # daemonized postmaster inherits our pipe fds and subprocess.run() (which
    # waits for the pipes to close) hangs forever since postgres never exits.
    _run_or_raise(
        [
            f"{bindir}/pg_ctl",
            "-D",
            str(data_dir),
            "-w",
            "-l",
            str(scratch_dir / "postgres.log"),
            "-o",
            f"-p {port} -c unix_socket_directories=''",
            "start",
        ]
    )
    _run_or_raise(
        [
            f"{bindir}/createdb",
            "-h",
            "127.0.0.1",
            "-p",
            str(port),
            "-U",
            "postgres",
            "jobtracker_test",
        ]
    )

    def _stop() -> None:
        subprocess.run(
            [f"{bindir}/pg_ctl", "-D", str(data_dir), "-m", "fast", "stop"], capture_output=True
        )
        shutil.rmtree(scratch_dir, ignore_errors=True)

    _stop_scratch_server = _stop
    return f"postgresql://postgres@127.0.0.1:{port}/jobtracker_test"


def stop_scratch_postgres() -> None:
    """Stop the scratch server, if this session started one."""
    if _stop_scratch_server is not None:
        _stop_scratch_server()


def parallel_worker() -> str | None:
    """Name this process when others share its server, else None.

    xdist names its workers gw0, gw1 and so on. Bazel runs each test file as
    its own target, several at once, and names the target in TEST_TARGET; a
    digest of it is short and fits a database name, and it is stable, so a
    target reuses its database (already migrated) on the next run.
    """
    if worker := os.environ.get("PYTEST_XDIST_WORKER"):
        return worker
    if target := os.environ.get("TEST_TARGET"):
        return "bz" + hashlib.sha256(target.encode()).hexdigest()[:12]
    return None


def worker_database(dsn: str, worker: str) -> str:
    """Create a disposable database for each xdist worker.

    The advisory lock prevents concurrent runs from emptying each other's
    tables. Separate databases preserve that rule under parallel execution.
    An empty migration was measured at about 1.3 seconds. Derived names such
    as jobtracker_gw0_test satisfy the disposable database guard.
    """
    base = str(conninfo_to_dict(dsn).get("dbname") or "")
    for suffix in ("_test", "_ci"):
        if base.endswith(suffix):
            name = f"{base[: -len(suffix)]}_{worker}{suffix}"
            break
    else:
        name = f"{base}_{worker}_test"
    require_disposable_name(name)
    # CREATE DATABASE cannot run inside a transaction, and two workers reach
    # this at the same moment on the first parallel run, so the race is
    # expected rather than guarded against with a lock.
    with psycopg.connect(dsn, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            with contextlib.suppress(psycopg.errors.DuplicateDatabase):
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    # As a URL when it arrived as one: db.py hands this string to SQLAlchemy
    # for the migrations, and SQLAlchemy cannot parse libpq's keyword form.
    parsed = urlparse(dsn)
    if parsed.scheme:
        return urlunparse(parsed._replace(path=f"/{name}"))
    return make_conninfo(dsn, dbname=name)
