"""The one counter behind every generated name and url in the session.

Every builder draws from it, so two builders never hand out the same name.
A value derived from a generated url depends on which tests ran before, so a
test that depends on one names its own urls (docs/agents/testing.md).
"""

from __future__ import annotations

import itertools

_serial = itertools.count(1)


def unique(prefix: str) -> str:
    """`prefix` followed by the next number in the session."""
    return f"{prefix}{next(_serial)}"
