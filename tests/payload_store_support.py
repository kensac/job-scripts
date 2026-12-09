"""An in-memory payload store for tests of what is written to payload storage.

conftest already gives every test an empty directory store behind the real
configuration path. A test that inspects the objects, or makes the store fail,
imports the `objects` fixture from here to hold the store the code under test
uses.
"""

from __future__ import annotations

import datetime
from collections.abc import Iterator

import pytest

from core.payloads.backends import Kind, Listed
from core.payloads.objects import PayloadStore


class MemoryObjects:
    """The calls a payload store makes, kept in a dict keyed by object key.
    Set fail_put or fail_get to simulate an outage, or after_put to act
    between an upload and what the caller does next. `gets` lists every key
    read, in order. `written` holds when each key was last put, which a test
    may move back to age an object."""

    kind: Kind = "s3"

    def __init__(self, bucket: str = "test-payloads"):
        self.bucket = bucket
        self.stored: dict[str, bytes] = {}
        self.written: dict[str, datetime.datetime] = {}
        self.deleted: list[str] = []
        self.fail_delete = False
        self.gets: list[str] = []
        self.fail_put = False
        self.fail_get = False
        self.after_put = lambda: None

    def put(self, key: str, raw: bytes, content_type: str) -> None:
        if self.fail_put:
            raise OSError("upload failed")
        self.stored[key] = raw
        self.written[key] = datetime.datetime.now(datetime.UTC)
        self.after_put()

    def read(self, key: str, limit: int) -> bytes:
        self.gets.append(key)
        if self.fail_get:
            raise OSError("read failed")
        return self.stored[key][:limit]

    def delete(self, key: str) -> None:
        if self.fail_delete:
            raise OSError("delete failed")
        self.deleted.append(key)
        self.stored.pop(key, None)
        self.written.pop(key, None)

    def inventory(self) -> list[tuple[str, int]]:
        return [(key, len(raw)) for key, raw in self.stored.items()]

    def listing(self) -> Iterator[list[Listed]]:
        # Pages of two, so a test walks more than one.
        listed = [(key, len(raw), self.written[key]) for key, raw in sorted(self.stored.items())]
        for start in range(0, len(listed), 2):
            yield listed[start : start + 2]

    def describe(self) -> str:
        return f"memory {self.bucket}"


@pytest.fixture
def objects(monkeypatch) -> PayloadStore:
    """The store every PayloadStore.from_env call returns during this test."""
    store = PayloadStore(MemoryObjects())
    monkeypatch.setattr(PayloadStore, "from_env", lambda *a, **kw: store)
    return store


def memory(store: PayloadStore) -> MemoryObjects:
    """The fake behind a store this module built."""
    assert isinstance(store.objects, MemoryObjects)
    return store.objects
