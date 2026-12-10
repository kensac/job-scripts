"""The detector registry runs the same sections, under the same names, in the
same order, as when it lived in the package initializer (api.health). A
section's name is stored: it is the subject of its `detector_failed` alert and
the owner `alerts.record` checks before resolving an alert, so renaming one
strands every alert it owns."""

from __future__ import annotations

import pytest

from api.health import detectors

# Each section's name and the detector it runs, in run order.
SECTIONS = (
    ("_detect_sources", "_detect_sources"),
    ("_detect_boards", "_detect_boards"),
    ("_detect_queue", "_detect_queue"),
    ("_detect_fleet", "_detect_fleet"),
    ("_detect_silent", "_detect_silent"),
    ("_detect_mail", "_detect_mail"),
    ("_detect_task_models", "_detect_task_models"),
    ("_detect_openai_money", "detect_provider_money('openai')"),
    ("_detect_anthropic_money", "detect_provider_money('anthropic')"),
    ("_detect_release", "_detect_release"),
)


@pytest.fixture
def tagged(monkeypatch):
    """Every detector replaced by one that reports which it is."""
    for _, ran in SECTIONS:
        if ran.startswith("_detect_"):
            monkeypatch.setattr(detectors, ran, lambda ran=ran: [{"ran": ran}])
    monkeypatch.setattr(
        detectors,
        "detect_provider_money",
        lambda provider: [{"ran": f"detect_provider_money({provider!r})"}],
    )


def test_every_detector_runs_once_in_order_under_its_name(tagged):
    run = detectors.detect()
    assert [(o.name, [f["ran"] for f in o.findings]) for o in run.outcomes] == [
        (name, [ran]) for name, ran in SECTIONS
    ]
    assert not run.failed_detectors


def test_every_section_owns_an_alert_kind_and_every_owner_is_a_section():
    assert set(detectors.OWNERS.values()) == {name for name, _ in SECTIONS}
