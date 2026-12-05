"""The derived-fact registry: every derivation is one entry the worker both
schedules and dispatches, switched-off ones included."""

import pytest

from api import db
from tasks import DERIVATIONS, HANDLERS
from tasks.derivations import sweep as derive
from tasks.derivations.requirements import REQUIREMENTS


def _kinds() -> list[str]:
    return sorted(r["kind"] for r in db.query("SELECT kind FROM tasks"))


def test_every_derivation_is_dispatched_to_the_shared_sweep():
    kinds = [d.kind for d in DERIVATIONS]
    assert len(set(kinds)) == len(kinds)
    for d in DERIVATIONS:
        assert HANDLERS[d.kind] == d.handle
        assert not d.skip_unchanged or d.reads_page, d.kind


def test_a_switched_off_derivation_is_registered_but_never_scheduled(set_config):
    # Stated rather than left to the seeded default: the feature is off.
    set_config("requirements_extraction_enabled", False)
    assert "extract_requirements" in {d.kind for d in DERIVATIONS}

    for d in DERIVATIONS:
        derive.schedule(d, "c1")
    assert _kinds() == ["classify_locations", "embed_postings_batch", "extract_comp"]

    # A pass still in flight blocks the next cycle's.
    for d in DERIVATIONS:
        derive.schedule(d, "c2")
    assert len(_kinds()) == 3

    set_config("requirements_extraction_enabled", True)
    derive.schedule(REQUIREMENTS, "c3")
    assert "extract_requirements" in _kinds()


def test_a_derivation_routes_by_a_shape_or_a_model_not_both():
    """A shape is resolved and may take an override or a fallback, so a model
    pinned beside it would be silently ignored."""
    from dataclasses import replace

    from core.shapes import COMP_TASK

    with pytest.raises(ValueError, match="exactly one"):
        replace(REQUIREMENTS, model="gpt-6-luna")
    with pytest.raises(ValueError, match="exactly one"):
        replace(REQUIREMENTS, shape=None, model=None)
    assert replace(REQUIREMENTS, shape=COMP_TASK).shape is COMP_TASK
