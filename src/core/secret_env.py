"""Secrets in the process environment: read from files, and refused when
missing or left at a placeholder.

Every secret NAME may instead be given as NAME_FILE, a path whose content is
the value (Docker and Compose secrets mount them under /run/secrets). The
files are read into the environment when `core` is first imported, which is
before any module reads a secret: several read theirs at import
(core.pool.DATABASE_URL, api.auth.SERVICE_TOKEN), and every process imports
`core` before them, the api (`uvicorn api.app:app`), the worker
(`python -m api.worker`) and the healthcheck alike, in the image or out of
it. An image entrypoint script would cover only containers, and would change
the entrypoint every deployment's compose file relies on for its init.

Only the names in SECRETS are read from files. A generic rule over every
*_FILE variable would also act on variables that mean a path, such as
SSL_CERT_FILE or AWS_SHARED_CREDENTIALS_FILE. tests/test_secret_env.py fails
when the code reads a variable that looks like a secret and is not listed.

`problems` says why the secrets cannot run a process. core.environment's
`refuse_unusable`, at process start (api.app's _StartCheck, api.worker's
main), stops a process with them, with the command that generates a missing
one, rather than letting it fail later at the first request that needs it.
"""

from __future__ import annotations

import os
import re

# Every secret the application reads.
SECRETS = (
    "DATABASE_URL",
    "JOBTRACKER_LISTEN_DATABASE_URL",
    "APP_ENCRYPTION_KEY",
    "JOBTRACKER_SERVICE_TOKEN",
    "JOBTRACKER_ADMIN_PASSWORD",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
    "GEMINI_API_KEY",
    "XAI_API_KEY",
    "JOBTRACKER_EMBEDDING_API_KEY",
    "OPENAI_ADMIN_KEY",
    "ANTHROPIC_ADMIN_KEY",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "SMTP_PASS",
    "CENTRIFUGO_API_KEY",
    "POSTHOG_API_KEY",
    "AUTHENTIK_INVITE_TOKEN",
    "JOBTRACKER_S3_ACCESS_KEY_ID",
    "JOBTRACKER_S3_SECRET_ACCESS_KEY",
)

# A Fernet key is 32 random bytes in URL-safe base64 (cryptography.fernet);
# openssl prints standard base64, whose + and / Fernet refuses.
FERNET_KEY_COMMAND = "openssl rand -base64 32 | tr '+/' '-_'"

# What an example file, a tutorial or a template leaves in place of a value.
_PLACEHOLDERS = frozenset(
    {
        "changeme",
        "change-me",
        "change_me",
        "changethis",
        "replaceme",
        "replace-me",
        "replace_me",
        "secret",
        "password",
        "xxx",
        "todo",
        "none",
        "null",
    }
)
_PLACEHOLDER_SHAPES = (re.compile(r"<.*>"), re.compile(r"\$\{.*\}"), re.compile(r"your[-_ ].*"))


class SecretFileError(RuntimeError):
    pass


def load_files(environ: dict[str, str] | os._Environ[str] = os.environ) -> None:
    """Set each secret given as NAME_FILE from its file. The content is the
    value, less one trailing newline (what `echo` and editors leave)."""
    for name in SECRETS:
        path = environ.get(name + "_FILE")
        if not path:
            continue
        if environ.get(name):
            raise SecretFileError(f"{name} and {name}_FILE are both set; set one of them")
        try:
            with open(path, encoding="utf-8") as f:
                value = f.read()
        except OSError as exc:
            raise SecretFileError(f"{name}_FILE names {path}, which cannot be read: {exc}") from exc
        environ[name] = value.removesuffix("\n").removesuffix("\r")


def is_placeholder(value: str) -> bool:
    folded = value.strip().lower()
    return folded in _PLACEHOLDERS or any(p.fullmatch(folded) for p in _PLACEHOLDER_SHAPES)


def problems(
    environ: dict[str, str] | os._Environ[str] = os.environ, *, worker: bool = False
) -> list[str]:
    """Why the secrets in `environ` cannot run the api (or, with `worker`, a
    worker), one line each, or none.

    APP_ENCRYPTION_KEY is the one secret the api needs that has no default:
    it encrypts a person's own model key when saved and signs Gmail's OAuth
    state. A worker needs it only to decrypt what a person stored, so a
    worker may run without it and leaves the work that decrypts to a worker
    that holds it (core.needs); one given a key that is not one is refused
    all the same. DATABASE_URL is required too, and its absence already stops
    the process at import (core.pool). Every other secret is optional, and
    enables what it names; a placeholder in one is refused all the same,
    because a value someone meant to replace is never the value they meant."""
    found = []
    key = environ.get("APP_ENCRYPTION_KEY", "").strip()
    fix = (
        f"Generate one with `{FERNET_KEY_COMMAND}` and set APP_ENCRYPTION_KEY "
        "(or APP_ENCRYPTION_KEY_FILE). Keep it: values encrypted under one key "
        "cannot be read under another."
    )
    if not key:
        if not worker:
            found.append(f"APP_ENCRYPTION_KEY is not set. {fix}")
    elif is_placeholder(key):
        found.append(f"APP_ENCRYPTION_KEY is a placeholder. {fix}")
    else:
        from cryptography.fernet import Fernet

        try:
            Fernet(key)
        except ValueError:
            found.append(
                f"APP_ENCRYPTION_KEY is not a key: it must be 32 bytes in URL-safe base64. {fix}"
            )
    for name in SECRETS:
        value = environ.get(name, "")
        if name != "APP_ENCRYPTION_KEY" and value.strip() and is_placeholder(value):
            found.append(f"{name} is a placeholder. Set its real value, or leave it unset.")
    return found
