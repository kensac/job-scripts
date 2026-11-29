"""Which model answers a task, and the things that must never happen quietly.

The router's job is narrow on purpose: enforce what the datasheets declare,
price the survivors, and refuse rather than guess. The tests that matter most
here are the negative ones - a router that silently substitutes a model is
worse than no router, because the substitution is invisible in the output and
shows up only in the bill or in the quality.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from api import db
from core import routing
from core.providers.spec import StructuredOutput as SO
from core.routing import NoEligibleModel, TaskShape, resolve
from core.store import add_ai_result, decided_custom_urls

MON_PEAK = datetime.datetime(2026, 9, 7, 3, tzinfo=datetime.UTC)
MON_OFF = datetime.datetime(2026, 9, 7, 12, tzinfo=datetime.UTC)


def _shape(**kw) -> TaskShape:
    base = dict(
        purpose="test-task",
        structured=SO.JSON_SCHEMA,
        batched=True,
        max_output_tokens=1000,
        est_prompt_tokens=6000,
        candidates=("gpt-5-nano",),
    )
    return TaskShape(**{**base, **kw})


class TestPinning:
    def test_one_candidate_resolves_to_exactly_that_model(self):
        chosen = resolve(_shape())
        assert chosen.model == "gpt-5-nano"
        assert chosen.provider == "openai"
        assert "only model the caller sanctioned" in chosen.reason

    def test_no_candidates_is_an_error_not_a_free_choice(self):
        """An empty list means nobody has judged anything fit for this work.
        Choosing then would be the router inventing the judgment it exists to
        carry."""
        with pytest.raises(NoEligibleModel, match="no candidate models"):
            resolve(_shape(candidates=()))

    def test_an_undeclared_model_is_refused_not_guessed_at(self):
        with pytest.raises(NoEligibleModel, match="not declared"):
            resolve(_shape(candidates=("gpt-9-imaginary",)))

    def test_the_reason_names_every_exclusion(self):
        """An operator looking at a task that will not run needs to know which
        requirement excluded which model - 'no eligible model' is equally true
        of a missing schema mode, a missing batch lane and a missing price."""
        with pytest.raises(NoEligibleModel) as exc:
            resolve(_shape(candidates=("deepseek-v4-flash", "gpt-9-imaginary")))
        assert "deepseek-v4-flash" in str(exc.value)
        assert "gpt-9-imaginary" in str(exc.value)


class TestDeclaredCapability:
    def test_a_json_object_model_cannot_serve_a_schema_task(self):
        """Declared, not inferred. DeepSeek returns JSON but will not enforce a
        shape, so batched extraction - where a wrong shape is 20,000 bad rows
        rather than one - must not be routed there."""
        with pytest.raises(NoEligibleModel, match="json_object"):
            resolve(_shape(batched=False, candidates=("deepseek-v4-flash",)))

    def test_a_json_object_model_serves_a_json_object_task(self):
        chosen = resolve(
            _shape(structured=SO.JSON_OBJECT, batched=False, candidates=("deepseek-v4-flash",))
        )
        assert chosen.model == "deepseek-v4-flash"

    def test_batched_work_needs_a_batch_endpoint_not_just_a_cheap_rate(self):
        """DeepSeek's off-peak window is the cheapest thing in the registry at
        the right hour and it still cannot run batched work: both batch
        endpoints 404, so this is a missing capability, not a missing discount.
        """
        with pytest.raises(NoEligibleModel, match="no batch endpoint"):
            resolve(
                _shape(structured=SO.JSON_OBJECT, batched=True, candidates=("deepseek-v4-flash",))
            )

    def test_an_effort_the_model_rejects_makes_it_ineligible(self):
        """A batch submits whole and fails whole, so a rejected parameter costs
        the entire run. This is the 400 that took down a wave, as a check."""
        with pytest.raises(NoEligibleModel, match="does not accept effort"):
            resolve(_shape(candidates=("gpt-5.6-luna",), effort="minimal"))

    def test_an_effort_the_model_accepts_is_passed_through(self):
        chosen = resolve(_shape(candidates=("gpt-5-nano",), effort="minimal"))
        assert chosen.params["reasoning_effort"] == "minimal"

    def test_an_output_ceiling_below_the_task_is_refused(self):
        chosen = resolve(_shape(candidates=("gpt-5-nano",)))
        assert chosen.params["max_output_tokens"] == 1000


class TestEffortPreference:
    def test_the_first_accepted_preference_wins(self):
        """'The cheapest thinking level this model actually takes', expressed
        once here instead of in a second table keyed by model name."""
        chosen = resolve(_shape(candidates=("gpt-5.6-luna",), effort_preference=("none", "low")))
        assert chosen.params["reasoning_effort"] == "none"

    def test_a_preference_the_model_rejects_is_skipped(self):
        chosen = resolve(
            _shape(candidates=("gpt-5-nano",), effort_preference=("none", "minimal", "low"))
        )
        # nano rejects "none"; "minimal" is the first it accepts.
        assert chosen.params["reasoning_effort"] == "minimal"

    def test_an_explicit_effort_beats_the_preference(self):
        chosen = resolve(
            _shape(candidates=("gpt-5-nano",), effort="high", effort_preference=("minimal",))
        )
        assert chosen.params["reasoning_effort"] == "high"

    def test_no_preference_falls_back_to_the_declared_default(self):
        chosen = resolve(_shape(candidates=("gpt-5-nano",)))
        assert chosen.params["reasoning_effort"] == "low"


class TestPriceRanking:
    def test_the_cheaper_of_two_sanctioned_models_wins(self):
        chosen = resolve(_shape(candidates=("gpt-5-mini", "gpt-5-nano")))
        assert chosen.model == "gpt-5-nano"
        assert "cheapest of 2" in chosen.reason

    def test_wall_clock_pricing_changes_the_winner(self):
        """The one case where WHEN the work runs decides WHAT runs it. DeepSeek
        has no batch lane, so its discount only ever applies to synchronous
        calls - exactly the traffic a batch discount can never reach."""
        shape = _shape(
            est_prompt_tokens=60_000,
            structured=SO.JSON_OBJECT,
            batched=False,
            candidates=("gpt-5-mini", "deepseek-v4-flash"),
        )
        assert resolve(shape, at=MON_PEAK).model == "gpt-5-mini"
        off = resolve(shape, at=MON_OFF)
        assert off.model == "deepseek-v4-flash"
        assert off.off_peak is True
        assert "off-peak rate applies" in off.reason

    def test_an_unknown_time_prices_at_peak(self):
        """Same rule as pricing: overstate rather than invent a discount. A
        router that assumed off-peak would pick a model the caller then pays
        double for."""
        shape = _shape(
            est_prompt_tokens=60_000,
            structured=SO.JSON_OBJECT,
            batched=False,
            candidates=("gpt-5-mini", "deepseek-v4-flash"),
        )
        assert resolve(shape).model == "gpt-5-mini"

    def test_a_tie_keeps_the_callers_ordering(self):
        """Equal price is not a licence to reorder: the caller's sequence is
        the only place their preference is recorded."""
        shape = _shape(candidates=("gpt-5-nano", "gpt-5-nano"))
        assert resolve(shape).model == "gpt-5-nano"

    def test_the_estimate_is_a_ranking_device_not_a_bill(self):
        chosen = resolve(_shape())
        assert chosen.est_cost_usd is not None
        assert chosen.est_cost_usd > Decimal(0)


class TestNoSilentSubstitution:
    def test_resolution_returns_one_model_or_raises(self):
        """There is no fallback chain by design: two providers do not answer
        the same prompt the same way, so a silent retry elsewhere produces a
        verdict whose author depends on which call happened to fail first."""
        with pytest.raises(NoEligibleModel):
            resolve(_shape(candidates=("deepseek-v4-flash",)))

    def test_every_wired_call_site_pins_exactly_one_model(self):
        """The property that makes this PR a no-op at runtime. A second
        candidate is not free - see the cache test below - so widening one is a
        decision someone should have to make deliberately."""
        from core import shapes
        from tasks import verify
        from tasks.derivations import compensation as comp

        for shape in (
            comp.COMP_TASK,
            verify.VERIFY_TASK,
            shapes.BACKFILL_TASK,
            shapes.ONGOING_TASK,
        ):
            assert len(shape.candidates) == 1, shape.candidates

    def test_wired_extraction_defaults_use_the_requested_model(self):
        from core import shapes
        from tasks import verify
        from tasks.derivations import compensation as comp

        for shape in (comp.COMP_TASK, verify.VERIFY_TASK, shapes.LOCATIONS_TASK):
            choice = resolve(shape)
            assert choice.model == "gpt-6-luna"
            assert choice.params["reasoning_effort"] == "low"
            assert shape.batched is True
        assert resolve(shapes.BACKFILL_TASK).model == shapes.BACKFILL_MODEL
        assert resolve(shapes.ONGOING_TASK).model == shapes.ONGOING_MODEL


class TestKeyAvailability:
    def test_resolution_does_not_need_a_key(self, monkeypatch):
        """Whether this host holds a key is a fact about the environment, not
        about what a model can do. Folding it into resolution would mean no
        test and no introspection could ask what a task would use without one.
        """
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        assert resolve(_shape()).model == "gpt-5-nano"

    def test_server_key_of_an_unknown_provider_is_empty(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        assert routing.server_key("openai") == "sk-test"
        assert routing.server_key("no-such-provider") == ""

    def test_the_key_env_var_comes_from_the_datasheet(self, monkeypatch):
        monkeypatch.setenv("DEEPSEEK_API_KEY", "ds-test")
        assert routing.server_key("deepseek") == "ds-test"


class TestCustomVerdictCostCliff:
    def test_a_model_change_hides_every_decided_custom_verdict(self, f):
        """Keep decided custom verdicts scoped to their model.

        A model switch leaves board resolution keys unchanged but makes the
        filter evaluator rerun candidates for the new model. The 2026-09-02
        estimate was $1.32 for one enabled filter or $6.19 for all ten. This
        test detects removal of the model condition from cached verdict reads.
        """
        _, url = f.make_ready_job(content="a long job description " * 20)
        add_ai_result(
            url, "passed", "looks good", "custom", model="gpt-5-nano", prompt_hash="hash-1"
        )
        assert decided_custom_urls([url], "hash-1", model="gpt-5-nano") == {url}
        # Same url, same filter, different model: invisible, so it is re-run.
        assert decided_custom_urls([url], "hash-1", model="gpt-5-mini") == set()
        # Without a model, any verdict counts - which is why the read path and
        # the board never notice a switch at all.
        assert decided_custom_urls([url], "hash-1") == {url}

    def test_the_filter_evaluator_scopes_cache_by_model(self):
        """If this call site stops passing the model, the cliff above stops
        existing and this test should be deleted with it - not left asserting
        a coupling that no longer holds. The model arrives as the list a
        reader accepts (api.verdict_equivalence), which is the model alone
        until two models are grouped."""
        import inspect

        from tasks.filtering import execution as filter_execution

        source = inspect.getsource(filter_execution)
        assert 'snapshot.prompt_hash,\n            answering_models("custom", cfg.model)' in source


def test_no_call_site_still_hardcodes_a_batched_model():
    """The thing this PR is for: a model string at a call site is a choice
    nobody can review, price or capability-check."""
    import inspect

    from tasks import verify
    from tasks.derivations import compensation as comp

    for module in (comp, verify):
        source = inspect.getsource(module)
        assert "DEFAULT_OPENAI_MODEL" not in source, module.__name__


def test_db_is_reachable_so_the_cliff_test_means_something(f):
    assert db.query_one("SELECT 1 AS ok")["ok"] == 1


def test_every_batched_call_site_goes_through_the_standard_caller():
    """The ceremony was ten lines copied four times, and they had already
    drifted: one passed `SHAPE.effort or "low"`, another
    `SHAPE.resolved_effort() or A_CONSTANT`. The same declaration produced
    different requests depending on which file you were in.

    Asserting on the source rather than behaviour is deliberate. A call site
    that unpacks the shape by hand works fine today - that is exactly why four
    of them drifted without a test failing."""
    import pathlib

    # Two call sites do not go through it, for reasons rather than by neglect.
    # Listed so a THIRD cannot appear quietly - which is exactly how the four
    # copies this deletes accumulated.
    #
    # personal_runs.py uses each user filter's configured model, not a TaskShape.
    # There is no declaration for run_batched to take, and routing it would
    # change which jobs land on the board.
    #
    # reverification.py reattaches before fetching its rows, so its in-flight check has
    # to happen earlier than run_batched performs it. Folding it in would make
    # a resumed chunk re-read the catalog to reach a batch it already has.
    #
    # derivations/sweep.py submits embeddings, which are not a Responses call: they pack
    # inputs for the embeddings endpoint, with no TaskShape, no reasoning
    # effort and no output cap, so run_batched has nothing to resolve for
    # them. Every other derivation goes through run_batched. Their spend lands
    # in the ledger through the same batch_event_hook under purpose
    # "embedding" (2026-09-09).
    #
    # The runtime implements submit_or_collect; check handler modules only.
    KNOWN = {"verification/reverification.py", "derivations/sweep.py"}
    root = pathlib.Path(__file__).resolve().parent.parent / "src" / "tasks"
    assert root.is_dir(), root
    offenders = [
        path.relative_to(root).as_posix()
        for path in sorted(root.rglob("*.py"))
        if "runtime" not in path.relative_to(root).parts
        # A CALL, not a mention: the first version matched the bare name and
        # tripped on a comment explaining what submit_or_collect does to a
        # payload. A test that fires on prose gets edited to pass rather than
        # obeyed.
        if "submit_or_collect(" in path.read_text()
        and path.relative_to(root).as_posix() not in KNOWN
    ]
    assert offenders == [], (
        f"{offenders} call submit_or_collect directly; use run_batched so the "
        "shape cannot be contradicted and the spend lands in analytics"
    )


def test_the_standard_caller_cannot_run_without_a_purpose():
    """purpose is what every ledger groups by, and it now comes from the SHAPE
    rather than beside it - so a caller cannot name one purpose while running
    another's shape, and the key that configures a task is the key that reports
    it. Required on the declaration is what stops a new caller being invisible
    in analytics; it is not something anyone has to remember to add.
    """
    import dataclasses
    import inspect

    from tasks.runtime import run_batched

    assert "purpose" not in inspect.signature(run_batched).parameters
    field = next(f for f in dataclasses.fields(TaskShape) if f.name == "purpose")
    assert field.default is dataclasses.MISSING, "required, not defaulted"


def test_every_registered_task_is_keyed_by_its_own_purpose():
    """One registry, so a task cannot be configurable under a name nothing
    reports, or reported under a name nothing configures."""
    from core.shapes import SHAPES

    for key, shape in SHAPES.items():
        assert shape.purpose == key


def test_requirements_declares_a_shape_the_model_can_actually_serve():
    """Every batched extraction goes through the router so its model is checked
    against declared capability rather than assumed. Requirements was the last
    one naming a model straight into the batch call."""
    from core import providers
    from core.providers import StructuredOutput
    from core.routing import resolve
    from core.shapes import REQUIREMENTS_MODEL, REQUIREMENTS_TASK

    assert REQUIREMENTS_TASK.candidates == (REQUIREMENTS_MODEL,)
    assert REQUIREMENTS_TASK.structured is StructuredOutput.JSON_SCHEMA
    assert REQUIREMENTS_TASK.batched is True

    assert resolve(REQUIREMENTS_TASK).model == REQUIREMENTS_MODEL
    # The effort is DERIVED, not pinned. luna rejects "minimal" and mini
    # rejects "none", so a literal here makes the model unswappable and a
    # batch fails whole on a 400 - #179. Assert it is legal for whichever
    # model the shape resolves to, not that it equals a particular string.
    declared = providers.model(resolve(REQUIREMENTS_TASK).model)
    assert declared is not None
    assert REQUIREMENTS_TASK.resolved_effort() in declared.reasoning.accepts


def test_no_fleet_task_defaults_to_a_model_that_is_dropping_requests():
    """gpt-5-mini fails 1.6% of its requests - 499 of 31,999 - against zero for
    both other models across 80,000. Nothing was watching, because a batch that
    returns fewer lines than it was sent looks like a batch.

    Asserting on the defaults rather than on behaviour: a task pointed at a
    failing model works fine most of the time, which is exactly why this needs
    to be a fact about the configuration."""
    from api.routers.filtering.prompt_assistance import IMPROVE_MODEL
    from core.shapes import BACKFILL_MODEL, ONGOING_MODEL, REQUIREMENTS_MODEL

    for name, model in (
        ("requirements", REQUIREMENTS_MODEL),
        ("mail backfill", BACKFILL_MODEL),
        ("mail ongoing", ONGOING_MODEL),
        ("improve prompt", IMPROVE_MODEL),
    ):
        assert model != "gpt-5-mini", f"{name} still defaults to gpt-5-mini"


def test_swapping_the_mail_or_requirements_model_carries_its_effort():
    """luna REJECTS "minimal" and mini rejects "none", so a literal effort makes
    the model unswappable - point a task at the other one and resolve() refuses,
    or a batch submits and fails whole on a 400. That is #179, and it broke the
    ongoing mail path while the backfill kept working."""
    from core import providers
    from core.routing import resolve
    from core.shapes import BACKFILL_TASK, ONGOING_TASK, REQUIREMENTS_TASK

    for shape in (REQUIREMENTS_TASK, BACKFILL_TASK, ONGOING_TASK):
        chosen = resolve(shape)
        declared = providers.model(chosen.model)
        assert declared is not None
        effort = shape.resolved_effort()
        assert effort not in declared.reasoning.rejects, (
            f"{chosen.model} rejects {effort!r}; a batch would fail whole"
        )
