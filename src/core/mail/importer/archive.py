"""Pick a mail archive's reader by its file extension."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from core.mail.importer.mbox import read_mbox
from core.mail.importer.message import ImportedMessage
from core.mail.importer.olm import read_olm


def read_archive(path: Path | str) -> Iterator[ImportedMessage]:
    """Dispatch on extension so callers never branch on format themselves."""
    name = str(path).lower()
    if name.endswith(".olm"):
        return read_olm(path)
    if name.endswith((".mbox", ".mbx", ".zip")):
        return read_mbox(path)
    raise ValueError(f"unsupported archive: {path}")
