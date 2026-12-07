"""Renamed and removed environment variables, checked at start
(core.environment)."""

from __future__ import annotations

import logging
import os

import pytest
from cryptography.fernet import Fernet

from core import environment, secret_env
from core.environment import REMOVED, RENAMED, Removed, Renamed
from tests.test_env_example import _listed, _read

KEY = Fernet.generate_key().decode()


@pytest.fixture
def table(monkeypatch):
    """Renames and a removal of names no code reads, so these tests hold
    whatever the real table lists. NEW_SECRET is made a secret, so its
    _FILE form counts."""
    monkeypatch.setattr(
        environment,
        "RENAMED",
        (Renamed("OLD_NAME", "NEW_NAME"), Renamed("OLD_SECRET", "NEW_SECRET")),
    )
    monkeypatch.setattr(
        environment,
        "REMOVED",
        (
            Removed("GONE_NAME", "Set it on the settings page instead."),
            Removed("GONE_SECRET", "Nothing replaces it.", secret=True),
        ),
    )
    monkeypatch.setattr(secret_env, "SECRETS", (*secret_env.SECRETS, "NEW_SECRET"))


def test_an_old_name_reaches_the_new_one(table):
    environ = {"OLD_NAME": "value"}
    said = environment.apply_renames(environ)
    assert environ["NEW_NAME"] == "value"
    assert said == [
        "OLD_NAME was renamed NEW_NAME. It is read under its old name for this release "
        "only: set NEW_NAME instead and unset OLD_NAME."
    ]


@pytest.mark.parametrize(
    "environ",
    [
        {"OLD_NAME": "old", "NEW_NAME": "new"},
        # The same value: still the new name in force, not a copy.
        {"OLD_NAME": "same", "NEW_NAME": "same"},
    ],
)
def test_the_new_name_wins_when_both_are_set(table, environ):
    before = dict(environ)
    said = environment.apply_renames(environ)
    assert environ == before
    assert said == [
        "OLD_NAME is ignored: it was renamed NEW_NAME, and NEW_NAME is set. Unset OLD_NAME."
    ]


def test_a_secrets_old_file_form_reaches_its_new_file_form(table, tmp_path):
    (tmp_path / "secret").write_text("value\n")
    environ = {"OLD_SECRET_FILE": str(tmp_path / "secret")}
    environment.apply_renames(environ)
    secret_env.load_files(environ)
    assert environ["NEW_SECRET"] == "value"


def test_a_new_file_form_wins_over_an_old_value(table, tmp_path):
    """Copied, the old value would sit beside NEW_SECRET_FILE and load_files
    would refuse both, naming a variable the owner never set."""
    (tmp_path / "secret").write_text("new")
    environ = {"OLD_SECRET": "old", "NEW_SECRET_FILE": str(tmp_path / "secret")}
    said = environment.apply_renames(environ)
    secret_env.load_files(environ)
    assert environ["NEW_SECRET"] == "new"
    assert said[0].startswith("OLD_SECRET is ignored")


def test_an_old_file_form_is_ignored_beside_a_new_value(table):
    environ = {"OLD_SECRET_FILE": "/run/secrets/x", "NEW_SECRET": "new"}
    said = environment.apply_renames(environ)
    assert "NEW_SECRET_FILE" not in environ
    assert said[0].startswith("OLD_SECRET_FILE is ignored")


def test_a_file_form_means_nothing_for_a_variable_that_is_not_a_secret(table):
    """NAME_FILE beside anything but a secret is another variable, often a
    path (SSL_CERT_FILE)."""
    environ = {"OLD_NAME_FILE": "/etc/ssl/cert.pem", "GONE_NAME_FILE": "/etc/ssl/cert.pem"}
    assert environment.apply_renames(environ) == []
    assert "NEW_NAME_FILE" not in environ
    assert environment.problems(environ) == []


def test_a_removed_variable_is_a_problem_however_it_is_given(table):
    assert environment.problems({"GONE_NAME": "x"}) == [
        "GONE_NAME is no longer read. Set it on the settings page instead. Then unset GONE_NAME."
    ]
    assert environment.problems({"GONE_SECRET_FILE": "/run/secrets/x"}) == [
        "GONE_SECRET is no longer read. Nothing replaces it. Then unset GONE_SECRET."
    ]
    assert environment.problems({"GONE_NAME": ""}) == []


def test_the_start_refuses_a_removed_variable_with_the_secrets(table, caplog):
    environ = {"GONE_NAME": "x", "APP_ENCRYPTION_KEY": "replace-me"}
    with (
        caplog.at_level(logging.WARNING, logger="core.environment"),
        pytest.raises(SystemExit) as stopped,
    ):
        environment.refuse_unusable(environ, renamed=["OLD_NAME was renamed NEW_NAME."])
    message = str(stopped.value)
    assert message.startswith("Refusing to start:\n")
    assert "- GONE_NAME is no longer read." in message
    assert "- APP_ENCRYPTION_KEY is a placeholder." in message
    assert "OLD_NAME was renamed NEW_NAME" in caplog.text


def test_a_variable_nothing_reads_or_lists_is_ignored_at_start():
    """What an env file written for an older release may still hold: the
    settings of an integration the program dropped, a secret among them.
    The real table is used, and nothing in it or in the secrets names these."""
    environ = {
        "APP_ENCRYPTION_KEY": KEY,
        "RETIRED_SERVICE_URL": "http://retired:8000/api",
        "RETIRED_SERVICE_API_KEY": "changeme",
    }
    assert environment.problems(environ) == []
    environment.refuse_unusable(environ, renamed=[])


def test_what_the_import_carried_is_warned_at_start(table, monkeypatch, caplog):
    monkeypatch.setenv("OLD_NAME", "v")
    monkeypatch.delenv("NEW_NAME", raising=False)
    monkeypatch.setattr(environment, "carried", [])
    environment.carry_renames()
    assert os.environ["NEW_NAME"] == "v"
    with caplog.at_level(logging.WARNING, logger="core.environment"):
        environment.refuse_unusable({"APP_ENCRYPTION_KEY": KEY})
    assert "OLD_NAME was renamed NEW_NAME" in caplog.text


def _names() -> list[str]:
    return [r.old for r in RENAMED] + [r.new for r in RENAMED] + [r.name for r in REMOVED]


def test_each_variable_is_listed_once():
    names = _names()
    assert len(names) == len(set(names))


def test_the_code_no_longer_reads_an_old_or_removed_name():
    """An old name is read only by this table, which copies it to the new
    one; a removed name is read by nothing. The code reading either would be
    a variable both in force and refused."""
    retired = {r.old for r in RENAMED} | {r.name for r in REMOVED}
    assert retired & _read() == set()
    assert retired & _listed() == set()


def test_the_code_reads_every_new_name():
    assert {r.new for r in RENAMED} - _read() == set()


def test_the_worker_refuses_to_start_with_a_removed_variable_set():
    """End to end, through the worker's own start: the table is the real
    one, so this needs a removed variable to exist."""
    from tests.test_secret_env import KEY as A_KEY
    from tests.test_secret_env import _run

    result = _run(
        "from api import worker; worker.main()",
        {
            "DATABASE_URL": os.environ["DATABASE_URL"],
            "APP_ENCRYPTION_KEY": A_KEY,
            "JOBTRACKER_IMPROVE_MODEL": "some-model",
        },
    )
    assert result.returncode == 1
    assert "Refusing to start" in result.stderr
    assert "JOBTRACKER_IMPROVE_MODEL is no longer read." in result.stderr
