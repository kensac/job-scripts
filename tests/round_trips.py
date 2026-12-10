"""Counting the round trips code makes to the database.

A test that times code over a slowed link measures the runner as well as
the code: a 4-vCPU CI runner running Postgres beside the suite sometimes
spent as long on CPU as on the round trips it was meant to count. This
counts them instead.

Each round trip is a request the client then waits on: a Sync (the end of
an extended-protocol request) or a simple Query, each answered by one
ReadyForQuery. The count is read off the client's side of the wire protocol,
so it depends on what the code asks and on nothing that times it.
"""

from __future__ import annotations

import contextlib
import os
import socket
import struct
import threading
from collections.abc import Iterator

from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

import core.pool

# The untyped requests a client may send before its startup message, which
# the server answers without starting a session (protocol 3, "Message
# Formats"). Every other untyped message is the startup message itself.
_BEFORE_STARTUP = {80877102, 80877103, 80877104}  # cancel, SSL, GSS encryption
# The typed messages the server answers with ReadyForQuery.
_WAITED_ON = {ord("S"), ord("Q")}


class RoundTripCounter:
    """A TCP hop to the test database that counts the requests sent through
    it that the client waits on (`round_trips`)."""

    def __init__(self) -> None:
        target = conninfo_to_dict(os.environ["DATABASE_URL"])
        self.upstream = (str(target.get("host") or "127.0.0.1"), int(target.get("port") or 5432))
        self._lock = threading.Lock()
        self._round_trips = 0
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    @property
    def round_trips(self) -> int:
        with self._lock:
            return self._round_trips

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            upstream = socket.create_connection(self.upstream)
            threading.Thread(target=self._requests, args=(client, upstream), daemon=True).start()
            threading.Thread(target=self._replies, args=(upstream, client), daemon=True).start()

    def _requests(self, client: socket.socket, upstream: socket.socket) -> None:
        """Forward the client's bytes, counting the waited-on messages."""
        pending = b""
        started = False
        while True:
            try:
                data = client.recv(65536)
            except OSError:
                data = b""
            if not data:
                upstream.close()
                return
            try:
                upstream.sendall(data)
            except OSError:
                return
            pending += data
            while True:
                if not started:
                    if len(pending) < 8:
                        break
                    length, code = struct.unpack("!ii", pending[:8])
                    if len(pending) < length:
                        break
                    started = code not in _BEFORE_STARTUP
                    pending = pending[length:]
                    continue
                if len(pending) < 5:
                    break
                kind = pending[0]
                (length,) = struct.unpack("!i", pending[1:5])
                if len(pending) < 1 + length:
                    break
                if kind in _WAITED_ON:
                    with self._lock:
                        self._round_trips += 1
                pending = pending[1 + length :]

    @staticmethod
    def _replies(upstream: socket.socket, client: socket.socket) -> None:
        while True:
            try:
                data = upstream.recv(65536)
            except OSError:
                data = b""
            if not data:
                client.close()
                return
            try:
                client.sendall(data)
            except OSError:
                return

    def close(self) -> None:
        self.server.close()


@contextlib.contextmanager
def counting(monkeypatch) -> Iterator[RoundTripCounter]:
    """Route the application's pool through a RoundTripCounter while the
    block runs. Plain TCP, so the counter reads the protocol in the clear."""
    counter = RoundTripCounter()
    dsn = make_conninfo(
        os.environ["DATABASE_URL"],
        host="127.0.0.1",
        port=counter.port,
        sslmode="disable",
        gssencmode="disable",
    )
    counted = ConnectionPool(dsn, min_size=1, max_size=2, kwargs={"row_factory": dict_row})
    counted.wait()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(core.pool, "pool", counted)
            yield counter
    finally:
        counted.close()
        counter.close()
