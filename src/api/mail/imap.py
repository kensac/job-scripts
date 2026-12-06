"""Reading a mailbox over IMAP, read-only and nothing else.

Every folder is opened with EXAMINE and every body is fetched with
BODY.PEEK, so reading mail neither marks it seen nor changes the mailbox.
There is no STORE, COPY, EXPUNGE or APPEND path here, by absence.

The host is the person's to choose, so it passes the same rules as any URL a
person supplies (`api.ssrf`): it must resolve only to public addresses, and
the connection goes to the address that was checked, with TLS verified
against the name, so a DNS answer cannot change between the check and the
connect. The password is never sent before TLS is up: implicit TLS, or
STARTTLS that the server must offer, and no plaintext mode at all.

Failures come out as three kinds the caller records differently: the server
could not be reached or would not speak TLS (`Unreachable`, retried), it
refused the credentials (`AuthFailed`, not retried until the person connects
again), or a folder could not be opened (`FolderMissing`, that folder only).
"""

from __future__ import annotations

import email
import imaplib
import logging
import re
import socket
import ssl
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from email import policy
from typing import Any, Literal

from api import ssrf
from core.mail.importer.text import clean_header

logger = logging.getLogger(__name__)

Security = Literal["tls", "starttls"]

# Every socket operation is bounded, as every Gmail call is
# (api.mail.gmail.HTTP_TIMEOUT): a sync of many mailboxes must not stall on
# one server that stops answering.
TIMEOUT = 30.0

# The bytes of message bodies one FETCH asks for, from the sizes the server
# reported. Gmail accepts a message of up to 50 MB, so one larger than this is
# still read, alone; the bound keeps a batch of large messages from holding
# hundreds of megabytes in a worker that may have a 400 MB cap.
FETCH_BYTES = 32 * 1024 * 1024

# UIDs per FETCH or SEARCH command line. A set of scattered UIDs is written
# out one by one, and servers bound the command line (Dovecot at 64 KB by
# default); 500 UIDs of up to 10 digits stays far below it.
UIDS_PER_COMMAND = 500

# A hostname or an IPv4 address: what a person types for a mail server. Kept
# narrow so nothing that could change how the name is read (a scheme, a port,
# credentials, a path) gets as far as the resolver.
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_HOSTNAME = re.compile(rf"^{_LABEL}(?:\.{_LABEL})+$")

# Response codes (RFC 5530) by which a server says a refused login was about
# the credentials. Any other code is the server's own trouble.
_CREDENTIAL_CODES = frozenset({"AUTHENTICATIONFAILED", "AUTHORIZATIONFAILED", "EXPIRED"})
_RESPONSE_CODE = re.compile(r"\[([A-Z][A-Z0-9-]*)")

_FETCH_UID = re.compile(rb"\bUID (\d+)")
_FETCH_SIZE = re.compile(rb"\bRFC822\.SIZE (\d+)")
_LIST_LINE = re.compile(rb'^\((?P<attrs>[^)]*)\) (?P<delim>"(?:[^"\\]|\\.)*"|NIL) (?P<name>.*)$')


class ImapError(Exception):
    """Base for failures a caller needs to tell apart."""


class HostRefused(ImapError):
    """The host is not a public mail server this instance may connect to."""


class Unreachable(ImapError):
    """The server could not be reached, or the conversation broke off."""


class CommandRefused(Unreachable):
    """The server answered a command with BAD."""


class TlsUnavailable(Unreachable):
    """The server does not offer STARTTLS, so the password cannot be sent."""


class AuthFailed(ImapError):
    """The server refused the username and password."""


class FolderMissing(ImapError):
    """The server would not open a folder."""


@dataclass(frozen=True)
class Server:
    host: str
    port: int
    security: Security


@dataclass(frozen=True)
class Folder:
    """A folder as LIST names it: `name` is what EXAMINE takes back, and
    `attributes` carries the special-use flags (RFC 6154) such as \\All."""

    name: str
    attributes: tuple[str, ...]


@dataclass(frozen=True)
class Header:
    """What a sync needs to decide whether to read a message's body."""

    uid: int
    message_id: str | None
    size: int


def host_error(host: str) -> str | None:
    """Static checks on a host a person typed. Returns an error or None."""
    if not _HOSTNAME.match(host):
        return "host must be a hostname such as imap.example.com"
    return ssrf.validate_public_url(f"https://{host}/")


def tls_context() -> ssl.SSLContext:
    """Certificates verified against the system's roots and the host's name."""
    return ssl.create_default_context()


def _resolve(host: str) -> list[str]:
    """Every address the host resolves to, all of them checked public."""
    error = host_error(host)
    if error:
        raise HostRefused(error)
    try:
        return ssrf.resolve_public_ips(host)
    except ssrf.NonPublicAddress as exc:
        raise HostRefused(str(exc)) from exc
    except ValueError as exc:
        raise Unreachable(str(exc)) from exc


def _dial(addresses: Sequence[str], port: int, timeout: float | None) -> socket.socket:
    """A socket to the first of the checked addresses that answers, in the
    resolver's order (IPv4 first), so a host without an IPv6 route still
    reaches a server that has both."""
    failure: OSError | None = None
    for address in addresses:
        try:
            return socket.create_connection((address, port), timeout)
        except OSError as exc:
            failure = exc
    raise failure or OSError("no address to connect to")


class _PinnedIMAP4(imaplib.IMAP4):
    """IMAP4 that connects only to the addresses already checked, keeping
    `host` as the name STARTTLS verifies the certificate against."""

    def __init__(self, host: str, port: int, addresses: list[str], timeout: float) -> None:
        self._addresses = addresses
        super().__init__(host, port, timeout)

    def _create_socket(self, timeout: float | None) -> socket.socket:
        return _dial(self._addresses, self.port, timeout)


class _PinnedIMAP4_SSL(imaplib.IMAP4_SSL):
    """IMAP4_SSL that connects only to the addresses already checked, with
    SNI and certificate verification on the host's name."""

    def __init__(self, host: str, port: int, addresses: list[str], timeout: float) -> None:
        self._addresses = addresses
        super().__init__(host, port, ssl_context=tls_context(), timeout=timeout)

    def _create_socket(self, timeout: float | None) -> socket.socket:
        sock = _dial(self._addresses, self.port, timeout)
        return self.ssl_context.wrap_socket(sock, server_hostname=self.host)


def _describe(exc: BaseException) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _open(server: Server) -> imaplib.IMAP4:
    addresses = _resolve(server.host)
    try:
        if server.security == "tls":
            return _PinnedIMAP4_SSL(server.host, server.port, addresses, TIMEOUT)
        conn = _PinnedIMAP4(server.host, server.port, addresses, TIMEOUT)
    except (OSError, imaplib.IMAP4.error) as exc:
        raise Unreachable(_describe(exc)) from exc
    if "STARTTLS" not in conn.capabilities:
        _close(conn)
        raise TlsUnavailable(
            "the server does not offer STARTTLS; the password is never sent in the clear"
        )
    try:
        conn.starttls(tls_context())
    except (OSError, imaplib.IMAP4.error) as exc:
        _close(conn)
        raise Unreachable(_describe(exc)) from exc
    return conn


def _close(conn: imaplib.IMAP4) -> None:
    try:
        conn.logout()
    except OSError, imaplib.IMAP4.error:
        logger.debug("imap logout failed", exc_info=True)


def _server_text(exc: BaseException) -> str:
    """What the server said, as text: imaplib passes LOGIN's reply on as
    bytes."""
    arg = exc.args[0] if exc.args else ""
    return arg.decode("utf-8", errors="replace") if isinstance(arg, bytes) else str(arg)


def _refused_credentials(text: str) -> bool:
    """Whether a refused login is about the credentials.

    Only then does a sync stop until the person reconnects, so anything else
    is the server's trouble and is retried: a BAD (imaplib words it "command
    error: BAD"), or a NO with a code that is not about credentials, such as
    Gmail's `[ALERT] Too many simultaneous connections`. A NO with no code at
    all is what servers without RFC 5530 send for a wrong password."""
    if "command error: BAD" in text:
        return False
    codes = set(_RESPONSE_CODE.findall(text))
    return not codes or bool(codes & _CREDENTIAL_CODES)


def _login(conn: imaplib.IMAP4, username: str, password: str) -> None:
    """AUTHENTICATE PLAIN where the server offers it, because it carries the
    credentials as UTF-8 (RFC 4616); LOGIN sends them as ASCII atoms, so a
    password with any other character cannot be sent that way at all."""
    plain = "AUTH=PLAIN" in conn.capabilities
    try:
        if plain:
            credentials = b"\0" + username.encode() + b"\0" + password.encode()
            conn.authenticate("PLAIN", lambda _challenge: credentials)
        else:
            conn.login(username, password)
    except imaplib.IMAP4.abort as exc:
        raise Unreachable(_describe(exc)) from exc
    except imaplib.IMAP4.error as exc:
        text = _server_text(exc)
        if _refused_credentials(text):
            raise AuthFailed(text or "login refused") from exc
        raise Unreachable(text or _describe(exc)) from exc
    except UnicodeEncodeError as exc:
        raise AuthFailed(
            "the server accepts only ASCII usernames and passwords (it does not offer "
            "AUTHENTICATE PLAIN)"
        ) from exc
    except OSError as exc:
        raise Unreachable(_describe(exc)) from exc


@contextmanager
def session(server: Server, username: str, password: str) -> Iterator[Session]:
    """A logged-in connection, logged out when the block ends."""
    conn = _open(server)
    try:
        _login(conn, username, password)
        yield Session(conn)
    finally:
        _close(conn)


def _quote(name: str) -> str:
    """A folder name as an IMAP quoted string. imaplib sends arguments as
    given, so a name with a space ("[Gmail]/All Mail") must be quoted here."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return re.sub(r"\\(.)", r"\1", text[1:-1])
    return text


def parse_list(lines: Sequence[Any]) -> list[Folder]:
    """LIST responses into folders. A name the server sent as a literal
    arrives from imaplib as a (line, literal) pair."""
    folders: list[Folder] = []
    for item in lines:
        if item is None:
            continue
        if isinstance(item, tuple):
            line, literal = item[0], item[1]
            match = _LIST_LINE.match(line.rstrip())
            if not match:
                continue
            name = literal.decode("utf-8", errors="replace")
        else:
            match = _LIST_LINE.match(item)
            if not match:
                continue
            name = _unquote(match.group("name"))
        attributes = tuple(match.group("attrs").decode("ascii", errors="replace").split())
        flags = {a.lower() for a in attributes}
        if "\\noselect" in flags or "\\nonexistent" in flags:
            continue
        folders.append(Folder(name=name, attributes=attributes))
    return folders


def default_folders(folders: Sequence[Folder]) -> list[str]:
    """INBOX, and the folder holding every message when the server has one.

    Gmail flags All Mail with the special-use attribute \\All (RFC 6154)
    under a name that depends on the account's language, so it is found by
    the flag and not by the name. All Mail holds the sent mail and archived
    replies an INBOX-only read would miss. INBOX stays in the list though
    All Mail contains it: re-reading a message costs one header line, and a
    message deduplicates by Message-ID on write.
    """
    chosen = ["INBOX"]
    for folder in folders:
        flags = {a.lower() for a in folder.attributes}
        if "\\all" in flags and folder.name not in chosen:
            chosen.append(folder.name)
    return chosen


def uid_set(uids: Sequence[int]) -> str:
    """UIDs as an IMAP sequence set, consecutive runs written as ranges."""
    ordered = sorted(set(uids))
    parts: list[str] = []
    start = prev = ordered[0]
    for uid in ordered[1:]:
        if uid == prev + 1:
            prev = uid
            continue
        parts.append(f"{start}:{prev}" if prev != start else str(start))
        start = prev = uid
    parts.append(f"{start}:{prev}" if prev != start else str(start))
    return ",".join(parts)


def _search_window() -> int:
    """UIDs one search covers, so its one-line answer always fits the line
    imaplib will read: a UID is at most 10 digits (32 bits, RFC 3501 2.3.1.1)
    and a space, and half the line is left for whatever else the server puts
    on it. Read when called, so it follows imaplib's own bound."""
    maxline: int = imaplib._MAXLINE  # type: ignore[attr-defined]  # not in the stubs
    return maxline // 2 // (len(str(2**32 - 1)) + 1)


def _fetched(data: Sequence[Any]) -> Iterator[tuple[bytes, bytes]]:
    """(response items, literal) for each FETCH response that carried a
    literal.

    imaplib splits a response at its literal: the text before it and the
    literal come as a pair, and the text after it (`)`, or ` UID 5)` from a
    server that sends UID last) as the next element. Both halves are kept,
    so UID and RFC822.SIZE are found wherever the server put them. A response
    without a literal (an unsolicited FLAGS update) is not what was asked for
    and is skipped."""
    items = list(data)
    for i, item in enumerate(items):
        if not (isinstance(item, tuple) and len(item) >= 2):
            continue
        tail = items[i + 1] if i + 1 < len(items) and isinstance(items[i + 1], bytes) else b""
        yield item[0] + b" " + tail, item[1]


def _message_id(header: bytes) -> str | None:
    """The Message-ID as the importer reads it (`core.mail.importer.rfc822`),
    so the two agree on the key; None for a header the parser cannot read,
    which then has its body fetched and keyed as the importer decides."""
    try:
        parsed = email.message_from_bytes(header, policy=policy.default)
        return clean_header(str(parsed.get("Message-ID", "") or ""))
    except Exception:
        logger.warning("imap: unreadable Message-ID header", exc_info=True)
        return None


class Session:
    """One logged-in connection. Every network failure inside it comes out
    as Unreachable, so a caller handles three kinds and never a socket
    error."""

    def __init__(self, conn: imaplib.IMAP4) -> None:
        self._conn = conn
        self._uidnext: int | None = None

    def _call(self, *args: Any, uid: bool = False) -> tuple[str, list[Any]]:
        try:
            if uid:
                typ, data = self._conn.uid(*args)
            else:
                command = getattr(self._conn, args[0])
                typ, data = command(*args[1:])
        except imaplib.IMAP4.abort as exc:
            raise Unreachable(_describe(exc)) from exc
        except imaplib.IMAP4.error as exc:
            # A BAD reply: the server would not take the command as sent.
            raise CommandRefused(_server_text(exc)) from exc
        except OSError as exc:
            raise Unreachable(_describe(exc)) from exc
        return typ, list(data or [])

    def folders(self) -> list[Folder]:
        typ, data = self._call("list", '""', "*")
        if typ != "OK":
            raise Unreachable(f"LIST failed: {data!r}")
        return parse_list(data)

    def examine(self, folder: str) -> int:
        """Open a folder read-only and return its UIDVALIDITY."""
        try:
            typ, data = self._call("select", _quote(folder), True)
        except CommandRefused as exc:
            raise FolderMissing(f"{folder}: {exc}") from exc
        if typ != "OK":
            raise FolderMissing(
                f"{folder}: {b' '.join(d for d in data if isinstance(d, bytes)).decode('utf-8', 'replace')}"
            )
        _, values = self._conn.response("UIDVALIDITY")
        if not values or values[0] is None:
            raise Unreachable(f"{folder}: the server sent no UIDVALIDITY")
        _, uidnext = self._conn.response("UIDNEXT")
        self._uidnext = int(uidnext[0]) if uidnext and uidnext[0] is not None else None
        return int(values[0])

    def uids(
        self,
        *,
        above: int | None = None,
        below: int | None = None,
        limit: int | None = None,
        newest: bool = False,
    ) -> list[int]:
        """The open folder's UIDs, ascending, within the bounds given: with a
        limit, only the `limit` lowest, or the highest when `newest`.

        A server answers a search on one line, and imaplib refuses a line
        longer than its _MAXLINE (1,000,000 bytes): one search over a folder
        of some 125k messages with 7-digit UIDs failed every cycle and
        showed the mailbox as unreachable. So the folder is searched in
        windows of UIDs that cannot fill a line, walking from the end the
        caller wants and stopping once `limit` are found, which also keeps
        a sweep from listing the whole folder every cycle."""
        low = 1 if above is None else above + 1
        high = self._highest_uid() if below is None else below - 1
        window = _search_window()
        found: list[int] = []
        if newest:
            top = high
            while top >= low and (limit is None or len(found) < limit):
                bottom = max(low, top - window + 1)
                found = self._search(bottom, top) + found
                top = bottom - 1
            return found if limit is None else found[-limit:]
        bottom = low
        while bottom <= high and (limit is None or len(found) < limit):
            top = min(high, bottom + window - 1)
            found += self._search(bottom, top)
            bottom = top + 1
        return found if limit is None else found[:limit]

    def _highest_uid(self) -> int:
        """The highest UID the open folder can hold now: one below the
        UIDNEXT the server sent when it was opened, which RFC 3501 6.3.1
        requires. A server that leaves it out is asked for its newest
        message's UID instead (`*` names it)."""
        if self._uidnext is not None:
            return self._uidnext - 1
        return max(self._search_set("*"), default=0)

    def _search(self, low: int, high: int) -> list[int]:
        """The UIDs from low to high inclusive, ascending."""
        return [uid for uid in self._search_set(f"{low}:{high}") if low <= uid <= high]

    def _search_set(self, uids: str) -> list[int]:
        typ, data = self._call("SEARCH", f"UID {uids}", uid=True)
        if typ != "OK":
            raise Unreachable(f"UID SEARCH failed: {data!r}")
        return sorted({int(n) for line in data if line for n in line.split()})

    def headers(self, uids: Sequence[int]) -> list[Header]:
        """The Message-ID and size of each message, without its body. A UID
        expunged since the search is simply absent."""
        found: list[Header] = []
        for start in range(0, len(uids), UIDS_PER_COMMAND):
            chunk = uids[start : start + UIDS_PER_COMMAND]
            for line, literal in self._fetch(
                chunk, "(UID RFC822.SIZE BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])"
            ):
                uid = _FETCH_UID.search(line)
                size = _FETCH_SIZE.search(line)
                if uid is None:
                    continue
                found.append(
                    Header(
                        uid=int(uid.group(1)),
                        message_id=_message_id(literal),
                        size=int(size.group(1)) if size else 0,
                    )
                )
        return found

    def bodies(self, headers: Sequence[Header]) -> Iterator[tuple[int, bytes]]:
        """Each message's full bytes, in batches of at most FETCH_BYTES."""
        batch: list[int] = []
        batch_bytes = 0
        for header in headers:
            if batch and (
                batch_bytes + header.size > FETCH_BYTES or len(batch) >= UIDS_PER_COMMAND
            ):
                yield from self._bodies(batch)
                batch, batch_bytes = [], 0
            batch.append(header.uid)
            batch_bytes += header.size
        if batch:
            yield from self._bodies(batch)

    def _bodies(self, uids: list[int]) -> Iterator[tuple[int, bytes]]:
        for line, literal in self._fetch(uids, "(UID BODY.PEEK[])"):
            uid = _FETCH_UID.search(line)
            if uid is not None:
                yield int(uid.group(1)), literal

    def _fetch(self, uids: Sequence[int], items: str) -> list[tuple[bytes, bytes]]:
        """The FETCH responses for these UIDs, without the ones the server
        will not read.

        A NO reply is about a message, not the connection: Gmail answers
        "Some messages could not be FETCHed (Failure)" for a damaged one.
        Taken as a dead connection, it held the folder's position below that
        message forever and kept every folder after it from syncing. So the
        set is halved until the messages that fail are alone; each is
        skipped and logged, and the next full sweep asks for it again."""
        typ, data = self._call("FETCH", uid_set(uids), items, uid=True)
        if typ == "OK":
            return list(_fetched(data))
        if typ != "NO":
            raise Unreachable(f"UID FETCH failed: {data!r}")
        # imaplib leaves a refused command's partial answer queued, and would
        # hand it to the next FETCH as though it were that command's.
        self._conn.untagged_responses.pop("FETCH", None)
        if len(uids) == 1:
            logger.warning("imap: the server would not FETCH uid %s: %r", uids[0], data)
            return []
        half = len(uids) // 2
        return self._fetch(uids[:half], items) + self._fetch(uids[half:], items)
