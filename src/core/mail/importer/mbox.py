"""Read Gmail Takeout mbox archives."""

from __future__ import annotations

import email
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from email import policy
from pathlib import Path

from core.mail.importer.message import ImportedMessage
from core.mail.importer.rfc822 import from_message


@contextmanager
def _mbox_lines(path: Path | str) -> Iterator[Iterator[str]]:
    """Text lines from an mbox, or from the one inside a Takeout zip.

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
                yield (line.decode("utf-8", errors="replace") for line in raw)
        return
    with open(path, encoding="utf-8", errors="replace") as fh:
        yield fh


def read_mbox(path: Path | str, *, source: str = "takeout") -> Iterator[ImportedMessage]:
    """Stream an mbox without indexing it.

    Messages are separated by a line beginning "From " at column zero. That
    marker can also legitimately appear inside a body, which is why a real
    mbox escapes it as ">From " - so an unescaped one is a boundary.
    """
    with _mbox_lines(path) as fh:
        buf: list[str] = []
        seq = 0
        for line in fh:
            if line.startswith("From ") and buf:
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


def _parse_lines(lines: list[str], *, source: str, seq: int) -> ImportedMessage | None:
    try:
        msg = email.message_from_string("".join(lines), policy=policy.default)
    except Exception:
        # One unparsable message must not abort a 38,685-message import.
        return None
    return from_message(msg, source=source, fallback_id=f"{source}-seq-{seq}")
