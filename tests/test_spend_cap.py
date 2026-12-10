"""The spend controls: at the decision, and at the spend.

Two clicks could take a task from $0.51 an hour to $30.80 with nothing to stop
it and nothing to notice. The task models page asks before the change, and the
weekly dollar cap refuses the spend.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from api import budget, db
from api.model_calls import Payer
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories import f as f

pytestmark = pytest.mark.usefixtures("openai_key")


def _put(client, headers, purpose, **body):
    return client.put(f"/v1/admin/task-models/{purpose}", headers=headers, json=body)


def _spend(usd: str, *, user_id=None, key_source: str = "server"):
    db.execute(
        "INSERT INTO model_calls (user_id, payer, key_source, batched, purpose, model, "
        "prompt_tokens, completion_tokens, total_tokens, cached_tokens, cost_usd) "
        "VALUES (%s, %s, %s, true, 'comp', 'gpt-5-nano', 1, 1, 2, 0, %s)",
        (user_id, "fleet" if user_id is None else "user", key_source, usd),
    )


class TestAcknowledgementAtTheDecision:
    def test_a_large_increase_is_refused_until_acknowledged(self, client, admin_headers):
        """A much more expensive model still requires explicit acknowledgement."""
        r = _put(client, admin_headers, "comp", model="gpt-5.6-sol")
        assert r.status_code == 400
        detail = r.json()["detail"]
        assert detail["code"] == "COST_ACKNOWLEDGEMENT_REQUIRED"
        assert float(detail["multiple"]) > 10
        assert detail["current_model"] == "gpt-6-luna"

    def test_the_refusal_says_what_the_numbers_are(self, client, admin_headers):
        """So the person is told before committing rather than discovering it
        when a sweep declines to run."""
        detail = _put(client, admin_headers, "comp", model="gpt-5.6-sol").json()["detail"]
        assert float(detail["new_cycle_cost_usd"]) > float(detail["current_cycle_cost_usd"])
        assert detail["threshold"] == 10

    def test_acknowledging_lets_it_through(self, client, admin_headers):
        """He owns the system and may overrule the control. What he may not do
        is spend 60x by accident."""
        r = _put(client, admin_headers, "comp", model="gpt-5.6-sol", acknowledge_cost=True)
        assert r.status_code == 200
        assert r.json()["resolved"]["model"] == "gpt-5.6-sol"

    def test_the_acknowledgement_is_recorded(self, client, admin_headers):
        _put(client, admin_headers, "comp", model="gpt-5.6-sol", acknowledge_cost=True)
        row = db.query_one(
            "SELECT acknowledged_cost FROM task_model_overrides ORDER BY id DESC LIMIT 1"
        )
        assert row is not None and row["acknowledged_cost"] is True

    def test_a_modest_upgrade_needs_no_acknowledgement(self, client, admin_headers):
        """nano to mini is 5x and is the step this codebase has already taken
        twice on measured evidence. A control that blocked it would be wrong."""
        r = _put(client, admin_headers, "comp", model="gpt-5-mini")
        assert r.status_code == 200

    def test_moving_to_a_cheaper_model_is_never_gated(self, client, admin_headers):
        _put(client, admin_headers, "comp", model="gpt-5.6-sol", acknowledge_cost=True)
        r = _put(client, admin_headers, "comp", model="gpt-5-nano")
        assert r.status_code == 200

    def test_clearing_is_never_gated(self, client, admin_headers):
        _put(client, admin_headers, "comp", model="gpt-5.6-sol", acknowledge_cost=True)
        assert _put(client, admin_headers, "comp", model=None).status_code == 200


class TestTheCapAtTheSpend:
    def test_spending_up_to_the_cap_is_allowed_and_past_it_refuses(self, set_config):
        set_config("weekly_spend_cap_usd", 3)
        _spend("2.99")
        budget.check_spend_cap()
        _spend("0.02")
        with pytest.raises(budget.SpendCapReached):
            budget.check_spend_cap()

    def test_the_refusal_names_the_numbers_and_the_way_out(self, set_config):
        set_config("weekly_spend_cap_usd", 1)
        _spend("1.50")
        with pytest.raises(budget.SpendCapReached) as exc:
            budget.check_spend_cap()
        assert "$1.50" in str(exc.value)
        assert "weekly_spend_cap_usd" in str(exc.value)

    def test_a_persons_work_on_the_shared_key_counts(self, set_config, f):
        """The instance pays for it, so the one cap holds it; a person's group
        budget is a separate, finer limit."""
        set_config("weekly_spend_cap_usd", 1)
        _spend("2", user_id=f.make_user(), key_source="owner")
        with pytest.raises(budget.SpendCapReached):
            budget.check_spend_cap()

    def test_a_persons_own_key_does_not_count(self, set_config, f):
        """Their bill, not the instance's: counting it would let one person's
        own spending stop everyone's work on the shared key."""
        set_config("weekly_spend_cap_usd", 1)
        _spend("9999", user_id=f.make_user(), key_source="byo")
        budget.check_spend_cap()

    def test_last_weeks_spend_does_not_count(self, set_config):
        set_config("weekly_spend_cap_usd", 1)
        db.execute(
            "INSERT INTO model_calls (created_at, payer, key_source, batched, purpose, model, "
            "prompt_tokens, completion_tokens, total_tokens, cached_tokens, cost_usd) "
            "VALUES (date_trunc('week', now(), 'UTC') - interval '1 hour', "
            "'fleet', 'server', true, 'comp', 'gpt-5-nano', 1, 1, 2, 0, 50)"
        )
        budget.check_spend_cap()

    def test_a_zero_cap_disables_the_check(self, set_config):
        """How a deliberate backfill runs without editing code."""
        set_config("weekly_spend_cap_usd", 0)
        _spend("9999")
        budget.check_spend_cap()

    def test_a_missing_row_caps_at_the_registered_twenty_dollars(self):
        """The seed never ran: the cap is the registered default, as before."""
        db.execute("DELETE FROM app_config WHERE key = 'weekly_spend_cap_usd'")
        assert budget.spend_cap_status()["cap_usd"] == Decimal(20)

    def test_a_hand_stored_fractional_cap_is_refused(self, set_config):
        """The old read cast the stored JSON with Decimal(str(...)), so a hand
        edit of 12.5 capped at $12.50. The cap is a whole number of dollars
        (a save refuses 12.5), and the typed read now refuses the row, so no
        new spend passes the check until the value is fixed."""
        set_config("weekly_spend_cap_usd", 12.5)
        with pytest.raises(ValueError):
            budget.check_spend_cap()


class TestTheCapCountsWhatIsAboutToBeSpent:
    """Checked against history alone, one large batch crossed the ceiling in a
    single step and the refusal arrived on the next cycle, after the money was
    gone.
    """

    def test_a_submission_that_would_cross_the_cap_is_refused(self, set_config):
        set_config("weekly_spend_cap_usd", 10)
        with pytest.raises(budget.SpendCapReached, match="would add"):
            budget.check_spend_cap(Decimal("11"))

    def test_a_submission_that_fits_is_allowed(self, set_config):
        set_config("weekly_spend_cap_usd", 10)
        budget.check_spend_cap(Decimal("0.01"))

    def test_history_alone_still_refuses(self, set_config):
        set_config("weekly_spend_cap_usd", 1)
        _spend("2")
        with pytest.raises(budget.SpendCapReached):
            budget.check_spend_cap(Decimal("0.0001"))


class TestEveryPaidRequestMeetsTheCap:
    @pytest.mark.asyncio
    async def test_a_batch_on_any_payer_is_refused_before_it_is_sent(
        self, set_config, monkeypatch, f
    ):
        """Managed boards and a person's filter run go through
        submit_or_collect without a shape; they spend the instance's money
        too. After submission is too late: the provider bills the batch."""
        from core.batch import BatchSpec
        from tasks.runtime import batching

        set_config("weekly_spend_cap_usd", 1)
        _spend("1")
        monkeypatch.setattr(batching, "has_batch_work", lambda _task_id: False)
        monkeypatch.setattr(batching, "snapshot_specs", lambda _task_id, specs: specs)

        async def never(*_args, **_kwargs):
            raise AssertionError("submitted past the cap")

        monkeypatch.setattr("core.batch.submit_batches", never)
        task_id = db.query_one(
            "INSERT INTO tasks (kind, payload, status) VALUES ('run_filter_batch_chunk', "
            "'{}'::jsonb, 'running') RETURNING id"
        )["id"]
        with pytest.raises(budget.SpendCapReached):
            await batching.submit_or_collect(
                task_id,
                [BatchSpec("c-1", "instructions", "a posting")],
                "gpt-5-nano",
                "",
                100,
                lambda *_args: None,
                payer=Payer(user_id=f.make_user()),
            )

    def test_a_shapeless_submission_is_priced_on_its_prompts(self):
        """Its output limit is a reservation; pricing it would refuse a
        managed board run a hundred times dearer than it is."""
        from core.batch import BatchSpec
        from tasks.runtime.batching import _projected

        short = _projected([BatchSpec("a", "x" * 400, "")], "gpt-5-nano", None)
        long = _projected([BatchSpec("a", "x" * 4000, "")], "gpt-5-nano", None)
        assert 0 < short < long
        assert _projected([BatchSpec("a", "x" * 400, "")] * 3, "gpt-5-nano", None) == short * 3

    def test_a_filter_batch_is_priced_on_its_prompts_though_it_carries_a_shape(self):
        """A filter or managed-board batch carries a shape to choose its
        fallback; its output cap is still a reservation, not a price."""
        from core.batch import BatchSpec
        from core.fallback import MANAGED_BOARD_PURPOSE, custom_filter_shape
        from core.pricing import estimate_cost_usd
        from tasks.runtime.batching import _per_call, _projected

        specs = [BatchSpec("a", "x" * 400, "")] * 3
        for purpose in ("filter", MANAGED_BOARD_PURPOSE):
            shape = custom_filter_shape("gpt-5-nano", None, purpose)
            assert _projected(specs, "gpt-5-nano", shape) == _projected(specs, "gpt-5-nano", None)
            prompt_only = estimate_cost_usd("gpt-5-nano", shape.est_prompt_tokens, 0, batched=True)
            assert _per_call(shape, "gpt-5-nano") == prompt_only

    @pytest.mark.asyncio
    async def test_a_live_call_on_the_shared_key_is_refused(self, set_config):
        from api import ai, model_choice

        set_config("weekly_spend_cap_usd", 1)
        _spend("2")
        cfg = model_choice.AIConfig(
            provider="openai", model="gpt-5-nano", api_key="k", key_source="owner"
        )
        with pytest.raises(budget.SpendCapReached):
            await ai.parse(cfg, "instructions", "input", dict)

    def test_an_ai_route_answers_402_with_its_code(
        self, client, user_headers, set_config, monkeypatch
    ):
        from api import model_choice

        owner = model_choice.AIConfig("openai", "k", "owner", "gpt-5-nano")
        monkeypatch.setattr(budget, "resolve_ai_config", lambda *_args: owner)
        set_config("weekly_spend_cap_usd", 1)
        _spend("2")
        r = client.post(
            "/v1/ai/improve-prompt", headers=user_headers, json={"prompt": "remote jobs"}
        )
        assert r.status_code == 402
        assert r.json()["detail"]["code"] == "SPEND_CAP_REACHED"


class TestFilterWorkIsBookedOnce:
    """A user's filter run was booked twice: once against them by the sweep's
    own loop, once against the fleet by the batch hook. Measured on prod over
    seven days: 9,986,361 fleet tokens against 10,009,493 user tokens for the
    same work, reporting $1.6134 of filter spend where $0.5813 was real.
    """

    def _fire(self, purpose, batch_id="b-usage", tokens=1000, **kw):
        """A batch submitted and collected: its one item reaches the ledger."""
        from api.ai import batch_results
        from core.batch import BatchResult
        from tasks.runtime import batch_event_hook

        task_id = db.query_one(
            "INSERT INTO tasks (kind, payload, status) VALUES ('run_filter_batch_chunk', "
            "'{}'::jsonb, 'running') RETURNING id"
        )["id"]
        hook = batch_event_hook(task_id, purpose, "gpt-5-nano", **kw)
        hook(batch_id, "submitted", {"requests": 1, "completed": 0, "failed": 0})
        usage = {"input_tokens": tokens, "output_tokens": 100, "total_tokens": tokens + 100}
        batch_results.checkpoint(
            task_id, [BatchResult("item", text="{}", usage=usage, batch_id=batch_id)], []
        )

    def _fleet_rows(self, purpose):
        return db.query(
            "SELECT * FROM model_calls WHERE user_id IS NULL AND purpose = %s", (purpose,)
        )

    def test_work_charged_to_a_user_is_not_charged_to_the_fleet_as_well(self, f):
        self._fire("filter", payer=Payer(user_id=f.make_user()))
        assert self._fleet_rows("filter") == []

    def test_fleet_work_still_books_against_the_fleet(self):
        """The default must stay fleet, or #212's whole point - a new AI caller
        appearing in analytics with no wiring - is undone."""
        self._fire("comp")
        assert len(self._fleet_rows("comp")) == 1

    def test_the_batch_row_records_who_pays(self, f):
        user = f.make_user()
        self._fire("filter", payer=Payer(user_id=user))
        row = db.query_one(
            "SELECT payer, payer_id FROM ai_batches WHERE provider_batch_id = 'b-usage'"
        )
        assert row == {"payer": "user", "payer_id": user}


class TestTheCapIsVisibleBeforeItFires:
    """The ceiling existed only inside the check that enforced it, so the first
    time anyone saw it was when scheduled work stopped.
    """

    def test_the_status_is_a_position_not_a_total(self, set_config):
        set_config("weekly_spend_cap_usd", 20)
        _spend("5")
        st = budget.spend_cap_status()
        assert st["cap_usd"] == 20
        assert st["headroom_usd"] == 15
        assert st["used_fraction"] == Decimal("0.25")

    def test_it_says_what_it_cannot_see(self):
        st = budget.spend_cap_status()
        assert "this application" in st["scope"]
        assert "own key" in st["excludes"]
        assert "did not make" in st["excludes"]
        assert st["shared_key_possible"] is True
        assert "cannot confirm" in st["shared_key_note"]

    def test_the_money_fields_serialise_as_numbers_not_strings(self):
        """The admin page does arithmetic on these, and a string arriving
        where a number is expected renders as NaN rather than failing."""
        from fastapi.encoders import jsonable_encoder

        encoded = jsonable_encoder(budget.spend_cap_status(Decimal("1.5")))
        for field in ("spent_usd", "cap_usd", "headroom_usd", "used_fraction", "projected_usd"):
            assert isinstance(encoded[field], (int, float)), field
            assert not isinstance(encoded[field], bool), field

    def test_a_disabled_cap_says_so_rather_than_reporting_zero(self, set_config):
        set_config("weekly_spend_cap_usd", 0)
        st = budget.spend_cap_status()
        assert st["enabled"] is False
        assert st["headroom_usd"] is None
        assert st["used_fraction"] is None


@pytest.mark.asyncio
async def test_a_refused_live_check_records_no_verdict(set_config):
    """Nothing was asked, so a failed verdict per posting would only be noise
    standing in for the run being stopped."""
    from pydantic import BaseModel

    from api import model_choice
    from api.ai import verdicts

    class Answer(BaseModel):
        keep: bool

    set_config("weekly_spend_cap_usd", 1)
    _spend("2")
    cfg = model_choice.AIConfig("openai", "k", "owner", "gpt-5-nano")
    with pytest.raises(budget.SpendCapReached):
        await verdicts.run_check(
            cfg,
            url="https://example.com/job",
            check_type="filter",
            instructions="i",
            input_text="t",
            response_model=Answer,
            verdict_of=lambda answer: (not answer.keep, None),
            booking=budget.Booking(Payer(), "owner", "filter"),
            page_fetch_id=None,
        )
    assert db.query("SELECT 1 FROM ai_queries") == []
