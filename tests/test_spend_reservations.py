"""A submitted batch holds its projected spend until it is collected.

A provider bills a batch from acceptance, but its calls reached the ledger
only at collection, up to a day later. Every submission in between passed the
cap's pre-check against spend that left the running batches out, so one
cycle's submissions could together pass the weekly cap many times over.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from api import budget, db
from api.model_calls import Payer
from core.batch import BatchResult, BatchSpec
from core.batch.transport import emit_submitted
from tests.factories import f as f

pytestmark = pytest.mark.usefixtures("openai_key")

MODEL = "gpt-5-nano"


def _task(status: str = "running") -> int:
    return db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('run_filter_batch_chunk', "
        "'{}'::jsonb, %s) RETURNING id",
        (status,),
    )["id"]


def _accept(task_id: int, batch_id: str, specs: list[BatchSpec], payer: Payer = Payer()) -> None:
    """The provider accepts a batch: the submission event every vendor sends,
    through the hook submission wraps."""
    from tasks.runtime import batch_event_hook, batching

    hook = batching._reserving(batch_event_hook(task_id, "filter", MODEL, payer=payer), MODEL, None)
    emit_submitted(hook, batch_id, "validating", specs, 100)
    db.execute(
        "UPDATE tasks SET payload = jsonb_build_object('batch_ids', jsonb_build_array(%s::text)) "
        "WHERE id = %s",
        (batch_id, task_id),
    )


def _specs(n: int = 3) -> list[BatchSpec]:
    return [BatchSpec(f"c-{i}", "x" * 40_000, "a posting") for i in range(n)]


def _reserved() -> Decimal:
    return budget.spend_cap_status()["reserved_usd"]


class TestSubmissionsAreHeldToTheCapTogether:
    @pytest.mark.asyncio
    async def test_two_submissions_in_one_cycle_cannot_together_pass_the_cap(
        self, set_config, monkeypatch
    ):
        """Each fits on its own. Before reservations the second passed too,
        because the first had reached no ledger yet."""
        from tasks.runtime import AwaitingBatch, batch_event_hook, batching

        per_spec = batching._projected(_specs(1), MODEL, None)
        n = int(Decimal("0.6") / per_spec) + 1
        specs = _specs(n)
        assert Decimal("0.6") < batching._projected(specs, MODEL, None) < 1
        set_config("weekly_spend_cap_usd", 1)

        submitted: list[str] = []

        async def accept(specs, model, effort, max_output_tokens, on_event=None):
            batch_id = f"batch_{len(submitted)}"
            emit_submitted(on_event, batch_id, "validating", specs, max_output_tokens)
            submitted.append(batch_id)
            return [batch_id]

        monkeypatch.setattr("core.batch.submit_batches", accept)
        monkeypatch.setattr(batching, "snapshot_specs", lambda _task_id, specs: specs)
        monkeypatch.setattr(batching, "park_awaiting_batch", lambda *_args: True)

        async def submit(task_id: int) -> None:
            await batching.submit_or_collect(
                task_id,
                specs,
                MODEL,
                "",
                100,
                batch_event_hook(task_id, "filter", MODEL),
            )

        with pytest.raises(AwaitingBatch):
            await submit(_task())
        assert _reserved() > Decimal("0.6")
        with pytest.raises(budget.SpendCapReached, match="still running hold"):
            await submit(_task())
        assert submitted == ["batch_0"]

    def test_the_reservation_is_what_the_pre_check_projected(self):
        from tasks.runtime import batching

        specs = _specs()
        _accept(_task(), "batch_r", specs)
        row = db.query_one(
            "SELECT reserved_usd, reserved_tokens, reserved_until - submitted_at AS held "
            "FROM ai_batches WHERE provider_batch_id = 'batch_r'"
        )
        assert row["reserved_usd"] == pytest.approx(batching._projected(specs, MODEL, None))
        assert row["reserved_tokens"] == 3 * (40_000 + len("a posting")) // 4
        assert row["held"].total_seconds() == 25 * 3600

    def test_the_status_shows_reserved_apart_from_spent(self, set_config):
        set_config("weekly_spend_cap_usd", 20)
        _accept(_task(), "batch_s", _specs())
        status = budget.spend_cap_status()
        assert status["spent_usd"] == 0
        assert status["reserved_usd"] > 0
        assert status["headroom_usd"] == 20 - status["reserved_usd"]


class TestCollectionSettles:
    def test_settling_replaces_the_reservation_with_the_ledger(self):
        from api.ai import batch_results

        task_id = _task()
        _accept(task_id, "batch_c", _specs())
        assert _reserved() > 0
        usage = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}
        batch_results.checkpoint(
            task_id, [BatchResult("c-0", text="{}", usage=usage, batch_id="batch_c")], []
        )
        status = budget.spend_cap_status()
        assert status["reserved_usd"] == 0
        assert status["spent_usd"] > 0

    def test_a_batch_still_running_keeps_its_reservation(self):
        from api.ai import batch_results

        task_id = _task()
        _accept(task_id, "batch_u", _specs())
        batch_results.checkpoint(task_id, [], ["batch_u"])
        assert _reserved() > 0

    def test_a_batch_that_ended_with_nothing_to_collect_is_released(self):
        """A provider that fails a whole batch returns no results; its
        collection still ends the reservation."""
        from api.ai import batch_results

        task_id = _task()
        _accept(task_id, "batch_f", _specs())
        batch_results.checkpoint(task_id, [], [])
        assert _reserved() == 0


class TestReservationsNothingWillSettle:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", ["failed", "cancelled"])
    async def test_a_task_that_will_not_collect_releases_its_reservation(self, status):
        from tasks.batches import handle_poll_batches

        task_id = _task()
        _accept(task_id, "batch_x", _specs())
        db.execute("UPDATE tasks SET status = %s WHERE id = %s", (status, task_id))
        await handle_poll_batches(_task(), {})
        assert _reserved() == 0
        assert db.query_one(
            "SELECT settled_at IS NOT NULL AS settled FROM ai_batches "
            "WHERE provider_batch_id = 'batch_x'"
        )["settled"]

    @pytest.mark.asyncio
    async def test_a_parked_task_keeps_its_reservation(self, monkeypatch):
        from tasks.batches import handle_poll_batches

        task_id = _task()
        _accept(task_id, "batch_p", _specs())
        db.execute("UPDATE tasks SET status = 'awaiting_batch' WHERE id = %s", (task_id,))

        async def running(_ids):
            return {}

        monkeypatch.setattr("core.batch.batch_progress", running)
        await handle_poll_batches(_task(), {})
        assert _reserved() > 0

    def test_a_reservation_past_its_window_stops_counting(self):
        """A batch the provider lost holds spending off for its window and the
        collection grace, not forever."""
        from api.budget import reservations

        task_id = _task("awaiting_batch")
        _accept(task_id, "batch_old", _specs())
        db.execute(
            "UPDATE ai_batches SET submitted_at = now() - interval '26 hours', "
            "reserved_until = now() - interval '1 hour' WHERE provider_batch_id = 'batch_old'"
        )
        assert _reserved() == 0
        assert reservations.release_unsettleable() == 1


class TestThePersonsBudgetCountsReservations:
    def test_a_running_batch_counts_toward_the_weekly_token_budget(self, f):
        user = f.make_user()
        _accept(_task(), "batch_user", _specs(), payer=Payer(user_id=user))
        held = 3 * (40_000 + len("a posting")) // 4
        assert budget.spent_this_week(user) == held

    def test_another_persons_or_the_fleets_batch_does_not(self, f):
        user = f.make_user()
        _accept(_task(), "batch_other", _specs(), payer=Payer(user_id=f.make_user()))
        _accept(_task(), "batch_fleet", _specs())
        assert budget.spent_this_week(user) == 0

    def test_a_reservation_can_exhaust_the_budget(self, f, monkeypatch):
        from api.identity import AuthedUser

        user = f.make_user()
        monkeypatch.setattr(budget, "owner_budget", lambda _groups: (True, 1000))
        _accept(_task(), "batch_big", _specs(), payer=Payer(user_id=user))
        ent = budget.get_entitlement(AuthedUser(id=user, sub="s", email="", name="", groups=[]))
        assert ent.budget_exhausted
