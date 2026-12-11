"""conftest guards the product modules a test loads without importing them
itself (tests.module_guards). These tests load each guarded module at the
top, as any test reaching one does, and check the guard reached it."""

from __future__ import annotations

import os

import pytest

from api.worker_lifecycle import capabilities
from core import needs
from core.fetching import scrape
from core.payloads import objects
from core.payloads.backends import FilesystemObjects
from tests import module_guards


def test_a_loaded_browser_fetch_refuses_to_launch():
    with pytest.raises(RuntimeError, match="tests do not launch a browser"):
        scrape.extract_url_content_ex("https://example.com/jobs/1")


def test_a_loaded_worker_holds_every_secret_and_declares_what_it_reads():
    assert capabilities.held() == frozenset(needs.Need)
    assert needs.strict is True


def test_a_loaded_payload_store_is_this_tests_directory(tmp_path):
    # Every test reads its own: a store an earlier test left cached would
    # name that test's directory.
    assert not any(name.startswith("JOBTRACKER_S3_") for name in os.environ)
    store = objects.shared_store().objects
    assert isinstance(store, FilesystemObjects)
    assert store.root == tmp_path / "payloads"


def test_a_guarded_module_first_imported_during_a_test_is_refused(monkeypatch):
    # A name nothing has loaded stands in for a guarded module reached by a
    # function-local import: without the refusal the import would proceed
    # (here, fail as missing) and the test would run unguarded.
    probe = "tests.never_loaded_guard_probe"
    monkeypatch.setattr(module_guards, "GUARDED", module_guards.GUARDED | {probe})
    with pytest.raises(module_guards.ImportedTooLate, match=probe):
        __import__(probe)
