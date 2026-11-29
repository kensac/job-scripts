"""An in-memory object store for tests of what is written to payload storage.

conftest already gives every test an empty in-memory bucket behind the real
configuration path. A test that inspects the objects, or makes the store fail,
imports the `objects` fixture from here to hold the store the code under test
uses.
"""

from __future__ import annotations

import io

import pytest

from core.payloads.objects import PayloadStore


class ObjectClient:
    """The two S3 calls the payload store makes, kept in a dict. Set fail_put
    or fail_get to simulate an outage, or after_put to act between an upload
    and what the caller does next."""

    def __init__(self):
        self.objects = {}
        self.fail_put = False
        self.fail_get = False
        self.after_put = lambda: None

    def put_object(self, *, Bucket, Key, Body, **kwargs):
        if self.fail_put:
            raise OSError("upload failed")
        self.objects[Bucket, Key] = Body
        self.after_put()

    def get_object(self, *, Bucket, Key):
        if self.fail_get:
            raise OSError("read failed")
        return {"Body": io.BytesIO(self.objects[Bucket, Key])}


@pytest.fixture
def objects(monkeypatch) -> PayloadStore:
    """The store every PayloadStore.from_env call returns during this test."""
    store = PayloadStore(ObjectClient(), "test-payloads")
    monkeypatch.setattr(PayloadStore, "from_env", lambda *a, **kw: store)
    return store
