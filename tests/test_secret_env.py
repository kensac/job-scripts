"""Secrets given as files, and the refusal to start on a missing or
placeholder secret (core.secret_env)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from core import secret_env
from core.secret_env import SECRETS, SecretFileError, load_files, problems
from tests.test_env_example import READ_ELSEWHERE, _read

ROOT = Path(__file__).absolute().parents[1]
KEY = Fernet.generate_key().decode()


def test_a_secret_is_read_from_its_file_less_one_newline(tmp_path):
    (tmp_path / "key").write_text(KEY + "\n")
    environ = {"APP_ENCRYPTION_KEY_FILE": str(tmp_path / "key")}
    load_files(environ)
    assert environ["APP_ENCRYPTION_KEY"] == KEY
    # Only one newline goes: a value that ends in whitespace keeps the rest.
    (tmp_path / "token").write_text("abc \n\n")
    environ = {"JOBTRACKER_SERVICE_TOKEN_FILE": str(tmp_path / "token")}
    load_files(environ)
    assert environ["JOBTRACKER_SERVICE_TOKEN"] == "abc \n"


def test_a_secret_set_both_ways_is_refused(tmp_path):
    (tmp_path / "key").write_text(KEY)
    environ = {"APP_ENCRYPTION_KEY": KEY, "APP_ENCRYPTION_KEY_FILE": str(tmp_path / "key")}
    with pytest.raises(SecretFileError, match="both set"):
        load_files(environ)


def test_an_unreadable_file_is_refused_by_name(tmp_path):
    environ = {"SMTP_PASS_FILE": str(tmp_path / "missing")}
    with pytest.raises(SecretFileError, match="SMTP_PASS_FILE"):
        load_files(environ)


def test_a_variable_that_means_a_path_is_left_alone(tmp_path):
    (tmp_path / "cert").write_text("PEM")
    environ = {"SSL_CERT_FILE": str(tmp_path / "cert")}
    load_files(environ)
    assert environ == {"SSL_CERT_FILE": str(tmp_path / "cert")}


@pytest.mark.parametrize(
    "value, complaint",
    [
        ("", "is not set"),
        ("changeme", "placeholder"),
        ("<generate me>", "placeholder"),
        ("${APP_ENCRYPTION_KEY}", "placeholder"),
        ("not-a-fernet-key", "is not a key"),
    ],
)
def test_the_encryption_key_must_be_a_real_key(value, complaint):
    [problem] = problems({"APP_ENCRYPTION_KEY": value})
    assert complaint in problem
    assert secret_env.FERNET_KEY_COMMAND in problem


def test_a_real_key_and_unset_optional_secrets_start():
    assert problems({"APP_ENCRYPTION_KEY": KEY, "OPENAI_API_KEY": ""}) == []


def test_an_optional_secret_left_at_a_placeholder_is_refused():
    found = problems({"APP_ENCRYPTION_KEY": KEY, "JOBTRACKER_SERVICE_TOKEN": "change-me"})
    assert found == [
        "JOBTRACKER_SERVICE_TOKEN is a placeholder. Set its real value, or leave it unset."
    ]


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")
def test_the_documented_command_makes_a_key_fernet_accepts():
    for _ in range(20):
        key = subprocess.run(
            ["sh", "-c", secret_env.FERNET_KEY_COMMAND], capture_output=True, text=True, check=True
        ).stdout.strip()
        assert problems({"APP_ENCRYPTION_KEY": key}) == []


def test_every_secret_the_code_reads_can_be_given_as_a_file():
    looks_secret = re.compile(r"KEY$|SECRET|TOKEN$|PASS$|PASSWORD|^DATABASE_URL$")
    # Names a model list or a key id, not a secret.
    not_secret = {"JOBTRACKER_OWNER_KEY_MODELS"}
    read = {name for name in _read() if looks_secret.search(name)} - not_secret
    assert read - set(SECRETS) == set()
    assert set(SECRETS) - _read() - READ_ELSEWHERE == set()


def _run(code: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if k not in SECRETS}
    return subprocess.run(
        [sys.executable, "-c", code],
        env={**base, "PYTHONPATH": str(ROOT / "src"), **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_a_secret_read_at_import_comes_from_its_file(tmp_path):
    """core.pool reads DATABASE_URL at import, the earliest any module reads
    a secret; entered through the api package as every process is."""
    (tmp_path / "dsn").write_text(os.environ["DATABASE_URL"] + "\n")
    result = _run(
        "import api.db, core.pool; print(core.pool.DATABASE_URL)",
        {"DATABASE_URL_FILE": str(tmp_path / "dsn")},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == os.environ["DATABASE_URL"]


def test_the_worker_refuses_to_start_without_a_key():
    result = _run(
        "from api import worker; worker.main()",
        {"DATABASE_URL": os.environ["DATABASE_URL"], "APP_ENCRYPTION_KEY": "replace-me"},
    )
    assert result.returncode == 1
    assert "Refusing to start" in result.stderr
    assert "APP_ENCRYPTION_KEY is a placeholder" in result.stderr


def test_the_api_refuses_to_start_with_the_refusal_alone():
    """Through the server the api runs under. The refusal is what it logs,
    not a traceback around it, and the server exits non-zero rather than
    serving."""
    result = _run(
        "import uvicorn; uvicorn.run('api.app:app', port=0)",
        {"DATABASE_URL": os.environ["DATABASE_URL"], "APP_ENCRYPTION_KEY": "changeme"},
    )
    assert result.returncode != 0
    assert "Refusing to start:\n- APP_ENCRYPTION_KEY is a placeholder" in result.stderr
    assert "Traceback" not in result.stderr
    assert "Application startup complete" not in result.stderr


def test_a_worker_may_start_without_the_encryption_key():
    """It leaves the work that decrypts to a worker that holds it (core.needs);
    the api cannot run without one."""
    assert problems({}, worker=True) == []
    assert any("APP_ENCRYPTION_KEY is not set" in p for p in problems({}))


def test_a_worker_given_a_key_that_is_not_one_is_refused():
    [problem] = problems({"APP_ENCRYPTION_KEY": "not-a-fernet-key"}, worker=True)
    assert "is not a key" in problem
