"""Stream tickets: how a page on another origin opens a live feed.

A browser's EventSource sends no Authorization header, and a page on another
site has no session cookie for this API, so it cannot open /v1/events as it
is. Its own server, which can authenticate (the service token, a session),
asks for a ticket at POST /v1/stream/tickets and hands it to the page, which
opens GET /v1/stream?ticket=... straight from the API (api.routers.live).

A ticket is a signed statement: this person may read this feed, until this
time. Nothing is stored. It is signed with a key derived from
APP_ENCRYPTION_KEY, so it is good on every API process of the instance, and
it says what it is for (`SCOPE`), so a value signed for any other purpose
under the same key is never taken for one.

A ticket only opens a stream. It is short-lived because it travels in a URL,
which proxies and browsers may log; the API's own request log and traces
never carry it (api.telemetry.guard_access_log, instrument_app). A
connection it opened lives on after it expires, as a session's does after
its cookie is gone. A client reconnects with a new ticket.
"""

from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Literal

Feed = Literal["own", "admin"]

SCOPE = "stream:read"

# Long enough for a server to mint one and its page to connect with it, over
# a slow network; short enough that one read from a log is useless soon.
LIFETIME_SECONDS = 60

# The key's purpose, so the ticket key is not APP_ENCRYPTION_KEY itself and
# a ticket signature is no use for anything else derived from it.
_KEY_LABEL = b"jobtracker stream tickets v1"


@dataclass(frozen=True)
class Ticket:
    user_id: int
    feed: Feed
    # Whether the person administered when the ticket was minted. The admin
    # feed needs it; it is decided by the minting request's own credentials.
    admin: bool
    expires_at: int


def _key() -> bytes:
    return hmac.new(os.environ["APP_ENCRYPTION_KEY"].encode(), _KEY_LABEL, hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str) -> str:
    return _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())


def mint(
    user_id: int, feed: Feed, *, admin: bool, now: float | None = None
) -> tuple[str, datetime.datetime]:
    """A ticket for this person and feed, and when it expires."""
    expires_at = int(now if now is not None else time.time()) + LIFETIME_SECONDS
    claims = {"s": SCOPE, "u": user_id, "f": feed, "a": admin, "e": expires_at}
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    return f"{body}.{_sign(body)}", datetime.datetime.fromtimestamp(expires_at, datetime.UTC)


def redeem(ticket: str, *, now: float | None = None) -> Ticket | None:
    """What a ticket grants, or None for one that is malformed, signed with
    another key, for another purpose, or expired."""
    body, dot, signature = ticket.partition(".")
    if not dot or not hmac.compare_digest(signature.encode(), _sign(body).encode()):
        return None
    try:
        claims = json.loads(_unb64(body))
    except binascii.Error, ValueError:
        return None
    if not isinstance(claims, dict) or claims.get("s") != SCOPE:
        return None
    user_id, feed, admin, expires_at = (claims.get(k) for k in ("u", "f", "a", "e"))
    if (
        not isinstance(user_id, int)
        or feed not in ("own", "admin")
        or not isinstance(admin, bool)
        or not isinstance(expires_at, int)
    ):
        return None
    if (now if now is not None else time.time()) >= expires_at:
        return None
    return Ticket(user_id=user_id, feed=feed, admin=admin, expires_at=expires_at)
