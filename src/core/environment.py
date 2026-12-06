"""Environment variables this program has renamed or removed, checked when a
process starts.

An instance's environment outlives the release that wrote it: the compose
file and the env file an owner wrote for one release are still in place
after the next one. A variable the code stopped reading is then a setting
its owner believes is in force and is not, which is worse than any refusal.

- **Renamed**: the old name still works for one release. It is copied to the
  new name when `core` is first imported, before any module reads the new
  one (several read theirs at import, see core.secret_env), unless the new
  name is set too, which then wins. The start logs a warning naming the
  replacement. The release after, the entry moves to REMOVED.
- **Removed**: the process refuses to start, with what to do instead, until
  the variable is unset.

A variable goes in REMOVED when its owner has something to do instead: a
setting moved elsewhere, or one whose absence changes what the instance does
for them. A variable that only configured an integration the program dropped
entirely, with nothing taking its place, is left out: like any variable no
code reads, it is ignored, so an env file written for an older release still
starts.

A secret (core.secret_env.SECRETS) may be given as NAME_FILE, so for a
secret the _FILE form is renamed and refused with it. For anything else
NAME_FILE is a different variable, which may well mean a path.

`refuse_unusable` is the one start check: these, and the secrets
core.secret_env refuses. The api (api.app's _StartCheck, as its lifespan
starts) and the worker (api.worker's main), the processes an instance runs,
call it before anything else reads the database. A command run by hand (alembic, tools/)
applies the renames and skips the check: its person is watching it.

tests/test_environment.py fails when the code still reads a variable listed
here under its old or removed name, and when a variable is listed twice. An
entry goes in with the change that renames or removes the variable, which
takes its old line out of example.env.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Literal

from core import secret_env

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Renamed:
    old: str
    new: str


@dataclass(frozen=True)
class Removed:
    name: str
    # What to do instead, as a sentence; the refusal adds "then unset it".
    instead: str
    # Whether it was a secret, so NAME_FILE gave it too.
    secret: bool = False


RENAMED: tuple[Renamed, ...] = (
    # Every link the API writes is now a path under one URL (#1836).
    Renamed("JOBTRACKER_APP_URL", "JOBTRACKER_PUBLIC_URL"),
)

_TASK_MODELS = (
    "Its model is chosen on the admin Task models page, which keeps the choice "
    "in the database and changes it without a deploy."
)

REMOVED: tuple[Removed, ...] = (
    # The Gmail callback is derived from the instance's URL (#1836).
    Removed(
        "GMAIL_OAUTH_REDIRECT_URIS",
        "The Gmail OAuth callback is JOBTRACKER_PUBLIC_URL followed by "
        "/settings/gmail/callback; set JOBTRACKER_PUBLIC_URL and register that URI "
        "on the Google client.",
    ),
    # Removed with the task models page as the one place a task's model is
    # chosen (#1888).
    Removed(
        "JOBTRACKER_REQUIREMENTS_MODEL", f"The requirements task reads no variable. {_TASK_MODELS}"
    ),
    Removed(
        "JOBTRACKER_MAIL_BACKFILL_MODEL", f"Mail classification reads no variable. {_TASK_MODELS}"
    ),
    Removed(
        "JOBTRACKER_MAIL_ONGOING_MODEL", f"Mail classification reads no variable. {_TASK_MODELS}"
    ),
    Removed(
        "JOBTRACKER_IMPROVE_MODEL",
        "Improving a prompt on the shared key uses the model each release names; "
        "a person's own key still uses their own model.",
    ),
)

_Environ = dict[str, str] | os._Environ[str]

# What apply_renames said when core was imported, logged at start: by then
# the copy has been made, and a copy cannot be told from a coincidence.
carried: list[str] = []


def _forms(name: str, secret: bool) -> tuple[str, ...]:
    return (name, name + "_FILE") if secret else (name,)


def apply_renames(environ: _Environ = os.environ) -> list[str]:
    """Give each new name its old name's value where only the old one is
    set, and say what was done: one line for each rename still in use.

    For a secret the `_FILE` form goes with it, so `OLD_FILE` reaches `NEW`
    through core.secret_env.load_files, which runs after this."""
    found = []
    for rename in RENAMED:
        secret = rename.new in secret_env.SECRETS
        olds = [name for name in _forms(rename.old, secret) if environ.get(name)]
        if not olds:
            continue
        news = [name for name in _forms(rename.new, secret) if environ.get(name)]
        given = " and ".join(olds)
        if news:
            found.append(
                f"{given} is ignored: it was renamed {rename.new}, and {news[0]} is set. "
                f"Unset {given}."
            )
            continue
        for old in olds:
            environ[rename.new + old.removeprefix(rename.old)] = environ[old]
        found.append(
            f"{given} was renamed {rename.new}. It is read under its old name for this "
            f"release only: set {rename.new} instead and unset {given}."
        )
    return found


def carry_renames() -> None:
    """apply_renames on the process environment, keeping what it said for
    the start check. Called once, when core is imported."""
    carried.extend(apply_renames(os.environ))


def problems(environ: _Environ = os.environ) -> list[str]:
    """One line for each removed variable still set."""
    return [
        f"{removed.name} is no longer read. {removed.instead} Then unset {removed.name}."
        for removed in REMOVED
        if any(environ.get(name) for name in _forms(removed.name, removed.secret))
    ]


def refuse_unusable(
    environ: _Environ = os.environ,
    renamed: list[str] | None = None,
    *,
    process: Literal["api", "worker"] = "api",
) -> None:
    """Warn about every renamed variable (`carried` unless `renamed` is
    given), and stop the process when a removed variable is set or its
    secrets cannot run it (core.secret_env.problems)."""
    for line in carried if renamed is None else renamed:
        logger.warning(line)
    found = problems(environ) + secret_env.problems(environ, worker=process == "worker")
    if found:
        raise SystemExit("Refusing to start:\n" + "\n".join(f"- {p}" for p in found))
