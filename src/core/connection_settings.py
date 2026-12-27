"""Settings every database connection this application opens carries."""

from __future__ import annotations

import os
from typing import Any

# How the server notices a client that went away without closing its
# connection, and the client a server that did. Without these the server
# relies on the kernel's keepalive, 7,200 s idle plus nine 75 s probes on the
# database host, so a worker that vanished mid-transaction held its row
# locks for over two hours: an orphaned listings upsert from a remote worker
# sat in ClientRead for more than 19 minutes on 2026-12-09, blocking pulls
# and every migration that needed a lock on listings, and the longest
# listings insert in pg_stat_statements had run 7,181 s, which is that
# kernel timeout. These detect a dead peer in 60 s idle plus six 10 s
# probes, about two minutes; a live peer's kernel answers the probes, so
# nothing that is merely slow is cut off.
KEEPALIVE_SECONDS = 60
_PROBE_SECONDS = 10
_PROBES = 6
_SERVER_KEEPALIVE = (
    f"-c tcp_keepalives_idle={KEEPALIVE_SECONDS} -c tcp_keepalives_interval={_PROBE_SECONDS} "
    f"-c tcp_keepalives_count={_PROBES}"
)


def connect_kwargs() -> dict[str, Any]:
    """The libpq settings every connection of this process carries: client
    keepalives, and the server's own keepalives as startup options, after
    any PGOPTIONS a command set for itself (libpq would otherwise drop it,
    since an `options` parameter replaces the environment's)."""
    options = " ".join(filter(None, (os.environ.get("PGOPTIONS", "").strip(), _SERVER_KEEPALIVE)))
    return {
        "keepalives": 1,
        "keepalives_idle": KEEPALIVE_SECONDS,
        "keepalives_interval": _PROBE_SECONDS,
        "keepalives_count": _PROBES,
        "options": options,
    }
