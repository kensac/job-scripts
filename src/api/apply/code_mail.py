"""The mailbox hiring sites' verification emails land in, read over IMAP.

Applicant accounts are made at `<tenant>-apply@<domain>` (api.apply.accounts),
and the person's mail server delivers those addresses to one mailbox. The API
reads that mailbox, and nothing else, for the code or link a site sends while
the extension waits on its verification step. It selects the mailbox
read-only and fetches with BODY.PEEK, so nothing is marked read, moved or
stored.

The server and its credential are this deployment's environment: the host
and port are facts about where the API runs, the user and password a secret.
Unset, verification reports the mailbox as not configured and the panel keeps
waiting for the person to type the code.
"""

from __future__ import annotations

import contextlib
import datetime
import email
import email.policy
import email.utils
import imaplib
import logging
import os
import socket
import ssl
from dataclasses import dataclass

from core.mail.importer.text import html_to_text

logger = logging.getLogger(__name__)

IMAP_HOST = os.environ.get("JOBTRACKER_APPLY_IMAP_HOST", "")
IMAP_PORT = int(os.environ.get("JOBTRACKER_APPLY_IMAP_PORT", "993"))
IMAP_USER = os.environ.get("JOBTRACKER_APPLY_IMAP_USER", "")
IMAP_PASSWORD = os.environ.get("JOBTRACKER_APPLY_IMAP_PASSWORD", "")
IMAP_MAILBOX = os.environ.get("JOBTRACKER_APPLY_IMAP_MAILBOX", "INBOX")
# The name on the server's certificate when the API reaches it by another
# name (the docker network's `mailserver` serving mail.kanishksachdev.com's
# certificate). Blank means the host itself.
IMAP_TLS_NAME = os.environ.get("JOBTRACKER_APPLY_IMAP_TLS_NAME", "")

# Every IMAP exchange is bounded: the panel asks every few seconds, and a
# hung server must not hold an API worker.
TIMEOUT_SECONDS = 15
# The newest few messages to the address are enough: a site sends one per
# request, and a person asks again at most a few times.
NEWEST = 5


class MailboxUnavailable(Exception):
    """The mailbox could not be read. `reason` is what the API reports."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Message:
    sent_at: datetime.datetime | None
    subject: str
    text: str
    html: str | None


def configured() -> bool:
    return bool(IMAP_HOST and IMAP_USER and IMAP_PASSWORD)


class _Imap(imaplib.IMAP4_SSL):
    """IMAP over TLS that verifies the certificate against IMAP_TLS_NAME."""

    def _create_socket(self, timeout):
        sock = socket.create_connection((self.host, self.port), timeout)
        return self.ssl_context.wrap_socket(sock, server_hostname=IMAP_TLS_NAME or self.host)


def _connect() -> imaplib.IMAP4:
    return _Imap(
        IMAP_HOST, IMAP_PORT, ssl_context=ssl.create_default_context(), timeout=TIMEOUT_SECONDS
    )


def _parse(raw: bytes) -> Message:
    parsed = email.message_from_bytes(raw, policy=email.policy.default)
    sent_at = None
    if parsed["Date"]:
        try:
            sent_at = email.utils.parsedate_to_datetime(str(parsed["Date"]))
        except TypeError, ValueError:
            sent_at = None
    if sent_at and sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=datetime.UTC)
    plain = parsed.get_body(preferencelist=("plain",))
    markup = parsed.get_body(preferencelist=("html",))
    html_source = markup.get_content() if markup is not None else None
    text = plain.get_content() if plain is not None else html_to_text(html_source or "")
    return Message(
        sent_at=sent_at, subject=str(parsed["Subject"] or ""), text=text, html=html_source
    )


def messages_to(address: str, since: datetime.datetime) -> list[Message]:
    """The newest messages addressed to `address` sent at or after `since`,
    newest first. Raises MailboxUnavailable with the reason it could not read."""
    if not configured():
        raise MailboxUnavailable("MAILBOX_NOT_CONFIGURED")
    try:
        conn = _connect()
    except OSError, ssl.SSLError:
        logger.exception("verification mailbox unreachable")
        raise MailboxUnavailable("MAILBOX_UNREACHABLE") from None
    try:
        try:
            conn.login(IMAP_USER, IMAP_PASSWORD)
        except imaplib.IMAP4.error:
            raise MailboxUnavailable("MAILBOX_LOGIN_FAILED") from None
        conn.select(IMAP_MAILBOX, readonly=True)
        # SINCE is a calendar day on the server's clock; the exact moment is
        # checked against each message's own Date below.
        day = (since - datetime.timedelta(days=1)).strftime("%d-%b-%Y")
        _, found = conn.uid("SEARCH", "SINCE", day, "TO", f'"{address}"')
        uids = (found[0] or b"").split()[-NEWEST:]
        messages = []
        for uid in reversed(uids):
            _, parts = conn.uid("FETCH", uid.decode(), "(BODY.PEEK[])")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if raw:
                messages.append(_parse(raw))
        return [m for m in messages if m.sent_at is not None and m.sent_at >= since]
    except OSError, ssl.SSLError, imaplib.IMAP4.error:
        logger.exception("verification mailbox read failed")
        raise MailboxUnavailable("MAILBOX_UNREACHABLE") from None
    finally:
        with contextlib.suppress(OSError, imaplib.IMAP4.error):
            conn.logout()
