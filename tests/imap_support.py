"""A real IMAP server for the IMAP tests: Dovecot, started beside Postgres.

CI starts `dovecot/dovecot` (.github/workflows/test-run.yml) and names it in
IMAP_TEST_ADDRESS. Locally, start one the same way and export the same
variable; without it the tests that need a server skip, and in CI they fail
instead, so a lane that lost its server cannot pass by skipping.

The image accepts any username with the password in USER_PASSWORD and gives
each username its own mailbox, so every test logs in as a new name and no
test sees another's mail, across shards as well.

Two things are swapped for the server, and nothing else: the address a
host resolves to (the server is on loopback, which the SSRF rules refuse,
as the tests in test_imap_client check), and the certificates trusted (the
image's own self-signed one for `localhost`). TLS is still verified against
the host's name, through the same code a real server meets.
"""

from __future__ import annotations

import imaplib
import os
import ssl
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

from api.mail import imap

PASSWORD = "imap-test-password"
# The image's certificate names localhost; the tests connect by that name.
HOST = "localhost"
TLS_PORT = int(os.environ.get("IMAP_TEST_TLS_PORT", "31993"))
STARTTLS_PORT = int(os.environ.get("IMAP_TEST_STARTTLS_PORT", "31143"))


def _address() -> str:
    address = os.environ.get("IMAP_TEST_ADDRESS")
    if address:
        return address
    if os.environ.get("CI"):
        pytest.fail("IMAP_TEST_ADDRESS is not set: CI starts a Dovecot server for these tests")
    pytest.skip("no IMAP test server (set IMAP_TEST_ADDRESS)")


@dataclass
class Mailbox:
    """One fresh account on the test server, and a direct line to it for
    putting mail in and moving folders about as another client would."""

    username: str
    password: str
    address: str
    context: ssl.SSLContext

    def server(self, security: imap.Security = "tls") -> imap.Server:
        return imap.Server(
            host=HOST, port=TLS_PORT if security == "tls" else STARTTLS_PORT, security=security
        )

    def credentials(self, security: imap.Security = "tls", **extra) -> dict:
        server = self.server(security)
        return {
            "host": server.host,
            "port": server.port,
            "security": security,
            "username": self.username,
            "password": self.password,
            **extra,
        }

    def _admin(self) -> imaplib.IMAP4_SSL:
        conn = imaplib.IMAP4_SSL(self.address, TLS_PORT, ssl_context=_unverified())
        conn.login(self.username, self.password)
        return conn

    def deliver(self, folder: str, *messages: bytes) -> None:
        conn = self._admin()
        try:
            for raw in messages:
                typ, data = conn.append(_quoted(folder), None, None, raw)
                assert typ == "OK", data
        finally:
            conn.logout()

    def create(self, folder: str) -> None:
        conn = self._admin()
        try:
            typ, data = conn.create(_quoted(folder))
            assert typ == "OK", data
        finally:
            conn.logout()

    def delete(self, folder: str) -> None:
        conn = self._admin()
        try:
            typ, data = conn.delete(_quoted(folder))
            assert typ == "OK", data
        finally:
            conn.logout()

    def uidvalidity(self, folder: str) -> int:
        conn = self._admin()
        try:
            typ, data = conn.status(_quoted(folder), "(UIDVALIDITY)")
            assert typ == "OK", data
            return int(data[0].split(b"UIDVALIDITY ")[1].rstrip(b")"))
        finally:
            conn.logout()


def _quoted(folder: str) -> str:
    return f'"{folder}"'


def _unverified() -> ssl.SSLContext:
    """For the test's own side door only: putting mail in is not under test."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def message(
    n: int, *, message_id: str | None = "default", subject: str | None = None, body: str = "hello"
) -> bytes:
    """A message as a sender would write it. `message_id=None` leaves the
    header out, as some senders do."""
    mid = f"<imap-test-{n}@example.test>" if message_id == "default" else message_id
    lines = [
        "From: Recruiter <recruiter@example.test>",
        "To: person@example.test",
        f"Subject: {subject or f'Your application {n}'}",
        f"Date: Mon, {1 + n % 27} Dec 2026 10:00:00 +0000",
    ]
    if mid is not None:
        lines.append(f"Message-ID: {mid}")
    lines += ["Content-Type: text/plain; charset=utf-8", "", body, ""]
    return "\r\n".join(lines).encode()


@pytest.fixture
def mailbox(monkeypatch) -> Iterator[Mailbox]:
    address = _address()
    pem = ssl.get_server_certificate((address, TLS_PORT))
    context = ssl.create_default_context(cadata=pem)
    monkeypatch.setattr(imap, "tls_context", lambda: context)
    monkeypatch.setattr(imap, "_resolve", lambda host: [address])
    yield Mailbox(
        username=f"u{uuid.uuid4().hex[:12]}", password=PASSWORD, address=address, context=context
    )
