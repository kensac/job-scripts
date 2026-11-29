"""A fake IMAP server on a local port, for the verification-mail reader.

Speaks just enough IMAP4rev1 over plain TCP for imaplib: CAPABILITY, LOGIN,
SELECT/EXAMINE, UID SEARCH with SINCE and TO, UID FETCH of BODY.PEEK[], and
LOGOUT. Records each command so a test can see what the reader asked, for
example that it never stored a flag.
"""

from __future__ import annotations

import re
import socketserver
import threading
from dataclasses import dataclass, field


@dataclass
class Mailbox:
    user: str
    password: str
    # (uid, To header, raw RFC 822 bytes)
    messages: list[tuple[int, str, bytes]] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)


# An IMAP string argument: quoted, with backslash escapes, or a bare atom.
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')


def _strings(args: str) -> list[str]:
    return [atom or re.sub(r"\\(.)", r"\1", quoted) for quoted, atom in _STRING.findall(args)]


def _handler(box: Mailbox) -> type[socketserver.StreamRequestHandler]:
    class Handler(socketserver.StreamRequestHandler):
        def send(self, line: str | bytes) -> None:
            self.wfile.write(line if isinstance(line, bytes) else line.encode() + b"\r\n")

        def handle(self) -> None:
            self.send("* OK fake IMAP ready")
            while raw := self.rfile.readline():
                line = raw.decode().rstrip("\r\n")
                tag, _, rest = line.partition(" ")
                verb, _, args = rest.partition(" ")
                box.commands.append(rest)
                verb = verb.upper()
                if verb == "CAPABILITY":
                    self.send("* CAPABILITY IMAP4rev1 AUTH=PLAIN")
                    self.send(f"{tag} OK done")
                elif verb == "LOGIN":
                    user, password = _strings(args)
                    ok = user == box.user and password == box.password
                    self.send(f"{tag} {'OK logged in' if ok else 'NO [AUTHENTICATIONFAILED] bad'}")
                elif verb in ("SELECT", "EXAMINE"):
                    self.send(f"* {len(box.messages)} EXISTS")
                    self.send(f"{tag} OK [READ-ONLY] done")
                elif verb == "UID" and args.upper().startswith("SEARCH"):
                    wanted = re.search(r'TO "([^"]+)"', args, re.IGNORECASE)
                    uids = [
                        str(u)
                        for u, to, _ in box.messages
                        if wanted and wanted.group(1).lower() in to.lower()
                    ]
                    self.send("* SEARCH" + "".join(f" {u}" for u in uids))
                    self.send(f"{tag} OK done")
                elif verb == "UID" and args.upper().startswith("FETCH"):
                    uid = int(args.split()[1])
                    for index, (u, _, body) in enumerate(box.messages, start=1):
                        if u == uid:
                            self.send(
                                f"* {index} FETCH (UID {u} BODY[] {{{len(body)}}}".encode()
                                + b"\r\n"
                                + body
                                + b")\r\n"
                            )
                    self.send(f"{tag} OK done")
                elif verb == "LOGOUT":
                    self.send("* BYE")
                    self.send(f"{tag} OK done")
                    return
                else:
                    self.send(f"{tag} BAD unknown")

    return Handler


class FakeImap:
    def __init__(self, box: Mailbox) -> None:
        self.box = box
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _handler(box))
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def message(to: str, subject: str, body: str, date: str) -> bytes:
    return (
        f"From: Acme Careers <no-reply@acme.example>\r\nTo: {to}\r\nSubject: {subject}\r\n"
        f"Date: {date}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}\r\n"
    ).encode()
