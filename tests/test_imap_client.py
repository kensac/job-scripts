"""The IMAP client: which hosts it will reach, how it refuses plaintext, and
how it reads what a server says.

The server tests run against Dovecot (tests/imap_support.py); the host and
STARTTLS refusals need no server, because the point of each is that nothing
is sent."""

from __future__ import annotations

import imaplib
import socket
import threading

import pytest

from api import ssrf
from api.mail import imap
from tests.imap_support import STARTTLS_PORT, message
from tests.imap_support import mailbox as mailbox

# --- which hosts -----------------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "10.1.2.3",
        "192.168.0.10",
        "169.254.169.254",
        "100.64.0.1",
        "localhost",
        "mail",
        "imap.example.com:993",
        "user@imap.example.com",
        "https://imap.example.com",
        "imap.example.com/x",
        "imap example.com",
        "imap.example.com.",
    ],
)
def test_a_host_that_is_not_a_public_mail_server_is_refused(host):
    assert imap.host_error(host) is not None
    with pytest.raises(imap.HostRefused):
        imap._resolve(host)


def test_a_public_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(
        ssrf.socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 0))],
    )
    with pytest.raises(imap.HostRefused):
        imap._resolve("imap.example.com")


def test_a_name_that_does_not_resolve_is_unreachable_not_refused(monkeypatch):
    def fail(*a, **k):
        raise socket.gaierror("Name or service not known")

    monkeypatch.setattr(ssrf.socket, "getaddrinfo", fail)
    with pytest.raises(imap.Unreachable) as caught:
        imap._resolve("imap.example.com")
    assert not isinstance(caught.value, imap.HostRefused)


def test_the_connection_goes_to_the_address_that_was_checked(monkeypatch):
    """The name is resolved once, checked, and the socket opened to that
    address: a second DNS answer pointing inside cannot be what is reached."""
    answers = iter(["93.184.216.34", "10.0.0.1"])
    monkeypatch.setattr(
        ssrf.socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers), 0))],
    )
    dialed: list[tuple[str, int]] = []

    def dial(address, timeout=None):
        dialed.append(address)
        raise ConnectionRefusedError("test")

    monkeypatch.setattr(imap.socket, "create_connection", dial)
    with pytest.raises(imap.Unreachable):
        imap._open(imap.Server("imap.example.com", 993, "tls"))
    assert dialed == [("93.184.216.34", 993)]


# --- never in plaintext ----------------------------------------------------


class _NoStartTls:
    """A server that greets without offering STARTTLS and records every line
    it is sent, so the test can say the password never left."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.received: list[bytes] = []
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        conn, _ = self.sock.accept()
        with conn:
            conn.sendall(b"* OK IMAP4rev1 ready\r\n")
            buffer = conn.makefile("rb")
            for line in buffer:
                self.received.append(line)
                tag = line.split(b" ", 1)[0]
                if b"CAPABILITY" in line.upper():
                    conn.sendall(b"* CAPABILITY IMAP4rev1 AUTH=PLAIN\r\n" + tag + b" OK done\r\n")
                elif b"LOGOUT" in line.upper():
                    conn.sendall(b"* BYE\r\n" + tag + b" OK bye\r\n")
                    return
                else:
                    conn.sendall(tag + b" OK\r\n")


def test_starttls_that_the_server_does_not_offer_is_refused_before_login(monkeypatch):
    server = _NoStartTls()
    monkeypatch.setattr(imap, "_resolve", lambda host: ["127.0.0.1"])
    starttls = imap.Server("imap.example.com", server.port, "starttls")
    with pytest.raises(imap.TlsUnavailable), imap.session(starttls, "me", "pw"):
        pass
    server.thread.join(timeout=5)
    assert not any(b"LOGIN" in line.upper() or b"pw" in line for line in server.received)


# --- reading what a server says ------------------------------------------


def test_list_responses_become_folders_with_their_flags():
    folders = imap.parse_list(
        [
            b'(\\HasNoChildren) "/" INBOX',
            b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"',
            b'(\\Noselect \\HasChildren) "/" "[Gmail]"',
            (b'(\\HasNoChildren) "/" {11}', b'Odd "quote"'),
            b'(\\HasNoChildren) "/" "back\\\\slash"',
        ]
    )
    assert [f.name for f in folders] == ["INBOX", "[Gmail]/All Mail", 'Odd "quote"', "back\\slash"]
    assert "\\All" in folders[1].attributes


def test_the_default_is_inbox_and_the_folder_holding_everything():
    """Found by the \\All flag, because Gmail names All Mail in the
    account's language."""
    folders = imap.parse_list(
        [
            b'(\\HasNoChildren) "/" INBOX',
            b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"',
            b'(\\HasNoChildren \\All) "/" "[Google Mail]/Alle Nachrichten"',
        ]
    )
    assert imap.default_folders(folders) == ["INBOX", "[Google Mail]/Alle Nachrichten"]
    assert imap.default_folders(folders[:2]) == ["INBOX"]


def test_uid_sets_write_runs_as_ranges():
    assert imap.uid_set([7, 1, 2, 3, 9, 10, 3]) == "1:3,7,9:10"
    assert imap.uid_set([5]) == "5"


# --- against a real server -------------------------------------------------


@pytest.mark.parametrize("security", ["tls", "starttls"])
def test_both_tls_modes_log_in_and_read(mailbox, security):
    mailbox.deliver("INBOX", message(1), message(2))
    with imap.session(mailbox.server(security), mailbox.username, mailbox.password) as session:
        assert "INBOX" in [f.name for f in session.folders()]
        session.examine("INBOX")
        uids = session.uids()
        assert len(uids) == 2
        headers = session.headers(uids)
        assert sorted(h.message_id for h in headers) == [
            "<imap-test-1@example.test>",
            "<imap-test-2@example.test>",
        ]
        bodies = dict(session.bodies(headers))
        assert b"Your application 1" in bodies[uids[0]]


def test_new_mail_above_the_newest_uid_is_none_not_the_newest_message(mailbox):
    """`UID n:*` matches the highest UID even below n, so a folder with no
    new mail would otherwise hand back its newest message every cycle."""
    mailbox.deliver("INBOX", message(1), message(2))
    with imap.session(mailbox.server(), mailbox.username, mailbox.password) as session:
        session.examine("INBOX")
        newest = session.uids()[-1]
        assert session.uids(above=newest) == []
        assert session.uids(below=newest) == [newest - 1]
        assert session.uids(below=1) == []


def test_a_folder_too_large_to_list_on_one_line_is_searched_in_windows(mailbox, monkeypatch):
    """A server answers a search on one line and imaplib refuses a line over
    its _MAXLINE; a large folder searched whole failed every cycle. The
    bound is shrunk here so 80 messages exceed it."""
    mailbox.deliver("INBOX", *(message(n) for n in range(1, 81)))
    with imap.session(mailbox.server(), mailbox.username, mailbox.password) as session:
        session.examine("INBOX")
        monkeypatch.setattr(imaplib, "_MAXLINE", 200)
        everything = session.uids()
        assert len(everything) == 80
        assert session.uids(limit=5, newest=True) == everything[-5:]
        assert session.uids(limit=5) == everything[:5]
        assert session.uids(above=everything[10], limit=3) == everything[11:14]
        assert session.uids(below=everything[10], limit=3, newest=True) == everything[7:10]


def test_a_refused_password_is_an_auth_failure(mailbox):
    with pytest.raises(imap.AuthFailed), imap.session(mailbox.server(), mailbox.username, "wrong"):
        pass


def test_a_closed_port_is_unreachable(mailbox):
    closed = imap.Server("localhost", 1, "tls")
    with pytest.raises(imap.Unreachable), imap.session(closed, mailbox.username, "x"):
        pass


def test_a_certificate_for_another_name_is_unreachable(mailbox):
    """The image's certificate names localhost; a server reached under any
    other name must fail verification, not be trusted."""
    with (
        pytest.raises(imap.Unreachable),
        imap.session(
            imap.Server("imap.example.com", STARTTLS_PORT, "starttls"),
            mailbox.username,
            mailbox.password,
        ),
    ):
        pass


def test_a_folder_the_server_does_not_have_is_missing(mailbox):
    with imap.session(mailbox.server(), mailbox.username, mailbox.password) as session:
        with pytest.raises(imap.FolderMissing):
            session.examine("No Such Folder")
        session.examine("INBOX")


# --- what a server may do that Dovecot does not ----------------------------


class _Replies:
    """A connection whose replies are given, for the response shapes RFC
    3501 allows and Dovecot does not send. The shapes are imaplib's own:
    a FETCH response with a literal is split into a (text, literal) pair and
    the text after the literal."""

    def __init__(self, **replies) -> None:
        self.replies = replies

    def uid(self, command, *args):
        reply = self.replies[command.lower()]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def select(self, *args):
        reply = self.replies["select"]
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_uid_and_size_are_read_wherever_the_server_puts_them():
    session = imap.Session(
        _Replies(
            fetch=(
                "OK",
                [
                    (b"1 (BODY[HEADER.FIELDS (MESSAGE-ID)] {24}", b"Message-ID: <a@b.test>\r\n"),
                    b" UID 5 RFC822.SIZE 900)",
                    (b"2 (UID 6 RFC822.SIZE 10 BODY[HEADER.FIELDS (MESSAGE-ID)] {2}", b"\r\n"),
                    b")",
                    b"3 (FLAGS (\\Seen))",
                ],
            )
        )
    )  # type: ignore[arg-type]
    assert session.headers([5, 6]) == [
        imap.Header(uid=5, message_id="<a@b.test>", size=900),
        imap.Header(uid=6, message_id=None, size=10),
    ]


def test_a_bad_reply_is_a_typed_failure_not_a_crash():
    session = imap.Session(_Replies(search=imaplib.IMAP4.error("SEARCH command error: BAD")))  # type: ignore[arg-type]
    with pytest.raises(imap.Unreachable):
        session.uids()
    session = imap.Session(_Replies(select=imaplib.IMAP4.error("SELECT command error: BAD")))  # type: ignore[arg-type]
    with pytest.raises(imap.FolderMissing):
        session.examine("Odd")


@pytest.mark.parametrize(
    ("reply", "credentials"),
    [
        ("[AUTHENTICATIONFAILED] Invalid credentials (Failure)", True),
        ("[AUTHORIZATIONFAILED] Not allowed", True),
        ("Login failed.", True),
        ("[ALERT] Too many simultaneous connections. (Failure)", False),
        ("[UNAVAILABLE] Try again later", False),
        ("LOGIN command error: BAD [b'Error in IMAP command']", False),
    ],
)
def test_only_a_refusal_about_the_credentials_stops_syncing(reply, credentials):
    assert imap._refused_credentials(reply) is credentials


def test_attributes_are_matched_without_regard_to_case():
    folders = imap.parse_list(
        [
            b'(\\HasNoChildren) "/" INBOX',
            b'(\\NoSelect) "/" "[Gmail]"',
            b'(\\all) "/" "[Gmail]/All Mail"',
        ]
    )
    assert imap.default_folders(folders) == ["INBOX", "[Gmail]/All Mail"]


def test_addresses_are_tried_ipv4_first_until_one_answers(monkeypatch):
    monkeypatch.setattr(
        ssrf.socket,
        "getaddrinfo",
        lambda *a, **k: [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2603:1036::1", 0, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("52.96.0.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("40.99.0.1", 0)),
        ],
    )
    addresses = imap._resolve("outlook.example.com")
    assert addresses == ["40.99.0.1", "52.96.0.1", "2603:1036::1"]
    dialed: list[str] = []

    def dial(address, timeout=None):
        dialed.append(address[0])
        if address[0] != "2603:1036::1":
            raise OSError("Network is unreachable")
        return "socket"

    monkeypatch.setattr(imap.socket, "create_connection", dial)
    assert imap._dial(addresses, 993, 1.0) == "socket"
    assert dialed == addresses


def test_a_password_outside_ascii_reaches_the_server(mailbox):
    """LOGIN cannot carry it; AUTHENTICATE PLAIN sends UTF-8. The server
    refuses this one, which proves it was sent."""
    with (
        pytest.raises(imap.AuthFailed),
        imap.session(mailbox.server(), mailbox.username, "pässwort"),
    ):
        pass
