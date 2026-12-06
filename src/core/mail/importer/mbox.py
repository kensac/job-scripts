"""Read Gmail Takeout mbox archives."""

from __future__ import annotations

import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from core.mail.importer.message import ImportedMessage
from core.mail.importer.rfc822 import read_rfc822


@contextmanager
def _mbox_lines(path: Path | str) -> Iterator[Iterator[bytes]]:
    """Lines of an mbox as bytes, or of the one inside a Takeout zip.

    Bytes, not text: each message declares its own charset, and only the
    parser reading that declaration can decode it. Decoding the file as UTF-8
    first turned an ISO-8859-1 "caf\xe9" into "caf\ufffd" for good, and the
    import's upsert then wrote that over the body IMAP or Gmail had stored.

    Reading the zip member directly rather than extracting it first: the mbox
    is 4.24GB and the machine holding these archives was at 98% disk, so a
    temporary copy is a real risk for no benefit. Both paths stream, so neither
    holds the mailbox in memory.
    """
    if str(path).lower().endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            members = [n for n in archive.namelist() if n.lower().endswith(".mbox")]
            if not members:
                raise ValueError(f"no .mbox inside {path}")
            if len(members) > 1:
                # Refused rather than guessed. Picking one silently is how a
                # partial archive gets imported as though it were the whole
                # mailbox.
                raise ValueError(f"{len(members)} .mbox files inside {path}: {sorted(members)}")
            with archive.open(members[0]) as raw:
                yield iter(raw)
        return
    with open(path, "rb") as fh:
        yield iter(fh)


def read_mbox(path: Path | str, *, source: str = "takeout") -> Iterator[ImportedMessage]:
    """Stream an mbox without indexing it.

    Messages are separated by a line beginning "From " at column zero. That
    marker can also legitimately appear inside a body, which is why a real
    mbox escapes it as ">From " - so an unescaped one is a boundary.
    """
    with _mbox_lines(path) as fh:
        buf: list[bytes] = []
        seq = 0
        for line in fh:
            if line.startswith(b"From ") and buf:
                seq += 1
                parsed = _parse_lines(buf, source=source, seq=seq)
                if parsed is not None:
                    yield parsed
                buf = []
            buf.append(line)
        if buf:
            seq += 1
            parsed = _parse_lines(buf, source=source, seq=seq)
            if parsed is not None:
                yield parsed


def _parse_lines(lines: list[bytes], *, source: str, seq: int) -> ImportedMessage | None:
    # read_rfc822 is the parser IMAP reads with, so an archive and a live
    # mailbox keep the same message the same way. One unparsable message
    # comes back as None rather than aborting a 38,685-message import.
    return read_rfc822(b"".join(lines), source=source, fallback_id=f"{source}-seq-{seq}")
