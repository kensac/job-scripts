"""The removal check oasdiff does not make (tools/api_compat.py)."""

from __future__ import annotations

from tools.api_compat import removed_deprecated


def _schema(**operations: dict) -> dict:
    paths: dict[str, dict] = {}
    for key, operation in operations.items():
        method, path = key.split("_", 1)
        paths.setdefault("/v1/" + path, {})[method] = operation
    return {"paths": paths}


def test_a_removed_deprecated_operation_is_reported_whatever_its_sunset():
    """oasdiff sanctions removing a deprecated operation after its sunset or
    without one, so this is the only check that sees those."""
    base = _schema(
        get_past={"deprecated": True, "x-sunset": "2020-01-01"},
        get_none={"deprecated": True},
        get_datetime={"deprecated": True, "x-sunset": "2020-01-01T00:00:00Z"},
        post_kept={"summary": "kept"},
    )
    head = _schema(post_kept={"summary": "kept"})

    assert removed_deprecated(base, head) == ["GET /v1/past", "GET /v1/none", "GET /v1/datetime"]


def test_a_removed_operation_never_deprecated_is_left_to_oasdiff():
    base = _schema(get_plain={"summary": "never deprecated"})

    assert removed_deprecated(base, {"paths": {}}) == []


def test_a_kept_operation_is_not_a_removal():
    base = _schema(get_old={"deprecated": True, "x-sunset": "2020-01-01"})

    assert removed_deprecated(base, base) == []


def test_another_method_on_the_same_path_is_not_a_removal():
    base = _schema(get_old={"deprecated": True}, post_old={"summary": "kept"})
    head = _schema(get_old={"deprecated": True})

    assert removed_deprecated(base, head) == []
