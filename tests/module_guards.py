"""Guard product modules that only some tests load, without importing them.

Every test depends on what conftest imports (docs/agents/testing.md), so
conftest must not import the browser fetch, payload storage or the worker's
capabilities only to stub them: a test that never reaches them would depend
on them all the same. Yet a test that does reach one must never meet the
real thing: a browser, a configured bucket, or the secrets of the machine
running the suite. So conftest's guards name their module by string and
apply only to a module this process has loaded (`loaded`).

That is sound because a module is loaded only when a test's own imports
reach it, and then that test depends on the module anyway: a change to it
reruns exactly the tests its guard applies to.

The gap is a module first imported while a test runs, after its guard was
applied or skipped: a function-local import, say. `guard_late_imports`
closes it. While a test runs, importing a guarded module for the first time
raises `ImportedTooLate` instead of leaving that test unguarded. Measured
2026-12-11: every test module that can reach a guarded module loads it at
import, so no test meets this today, and one that would fails at once rather
than reach the real thing.

This module imports nothing from the product, and must not.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from importlib.machinery import ModuleSpec
from types import ModuleType

GUARDED = frozenset(
    {
        "core.fetching.scrape",
        "core.needs",
        "core.payloads.objects",
        "core.payloads.stores",
        "api.worker_lifecycle.capabilities",
        "api.worker",
    }
)


class ImportedTooLate(RuntimeError):
    """A guarded module was first imported while a test ran.

    A RuntimeError rather than an ImportError, so that no `except
    ImportError` on the way up can mistake it for a missing optional
    dependency and carry on without the module."""


def loaded(name: str) -> ModuleType | None:
    """The guarded module `name` if this process has loaded it, else None."""
    if name not in GUARDED:
        raise ValueError(f"{name} is not in tests.module_guards.GUARDED")
    return sys.modules.get(name)


class _LateImportRefusal:
    """A meta path finder that refuses a guarded module while a test runs.

    It sees only imports of modules not loaded yet, and while no test runs
    (collection, session fixtures) it declines every name, so the import
    proceeds as if it were not there."""

    test: str | None = None

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None,
        target: ModuleType | None = None,
    ) -> ModuleSpec | None:
        if self.test is None or fullname not in GUARDED:
            return None
        raise ImportedTooLate(
            f"{fullname} was first imported while {self.test} ran, after conftest "
            "applied its guards, so the test would meet the real module unguarded. "
            "Import it, or whatever reaches it, at the top of the test module."
        )


_refusal = _LateImportRefusal()
sys.meta_path.insert(0, _refusal)


@contextmanager
def guard_late_imports(test: str) -> Iterator[None]:
    """Refuse a first import of a guarded module while `test` runs."""
    _refusal.test = test
    try:
        yield
    finally:
        _refusal.test = None
