from types import SimpleNamespace

import pytest

from api import db
from tasks.derivations import compensation as comp
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_board_row, make_filter, make_user, subscribe
from tests.factories.verdicts import make_verdict


@pytest.mark.asyncio
async def test_paid_compensation_result_survives_demand_disappearing(monkeypatch):
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    user = make_user()
    job, url = make_ready_job()
    make_board_row(user, job)

    async def collect(task_id, shape, specs):
        assert [s.custom_id for s in specs] == [url]
        db.execute("DELETE FROM user_jobs WHERE user_id=%s AND job_id=%s", (user, job))
        results = [
            make_batch_result(task_id, s, text='{"has_comp": false}', model="test-model")
            for s in specs
        ]
        return results, SimpleNamespace()

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await comp.PAY.handle(make_task("extract_comp"), {})
    assert db.query_one("SELECT url FROM job_comp WHERE url = %s", (url,))


@pytest.mark.asyncio
async def test_comp_waits_for_current_filter_pass_or_personal_tracking(monkeypatch):
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    user = make_user()
    source = make_source()
    subscribe(user, source)
    enabled = make_filter(user)
    _, passed = make_ready_job(source=source)
    _, rejected = make_ready_job(source=source)
    tracked_id, tracked = make_ready_job(source=source)
    untouched_id, untouched = make_ready_job(source=source)
    _, unknown = make_ready_job(source=source)
    make_verdict(passed, "custom", prompt_hash=enabled["prompt_hash"])
    make_verdict(rejected, "custom", prompt_hash=enabled["prompt_hash"])
    make_verdict(rejected, "custom", "rejected", prompt_hash=enabled["prompt_hash"])
    make_board_row(user, tracked_id)
    make_board_row(user, untouched_id, status=None)
    asked = []

    async def collect(task_id, shape, specs):
        asked.extend(s.custom_id for s in specs)
        return [], SimpleNamespace()

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await comp.PAY.handle(make_task("extract_comp"), {})
    assert set(asked) == {passed, tracked}
    assert not set(asked) & {rejected, untouched, unknown}
    db.execute("UPDATE user_filters SET enabled=false WHERE id=%s", (enabled["id"],))
    asked.clear()
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp"), {})
    assert asked == [tracked]


@pytest.mark.asyncio
async def test_comp_admits_a_published_managed_board_without_personal_subscription(monkeypatch):
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    source = make_source()
    job, url = make_ready_job(source=source)
    sponsor = make_user()
    board = db.query_one(
        "INSERT INTO managed_boards (slug,name,sponsor_user_id,prompt,prompt_hash,"
        "requested_model,published,public_revision,published_at) "
        "VALUES ('comp-test','Comp',%s,'test','hash','test',true,1,now()) RETURNING id",
        (sponsor,),
    )
    db.execute(
        "INSERT INTO managed_board_jobs (managed_board_id,job_id,sort_at) VALUES (%s,%s,now())",
        (board["id"], job),
    )
    asked = []

    async def collect(task_id, shape, specs):
        asked.extend(s.custom_id for s in specs)
        return [], SimpleNamespace()

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await comp.PAY.handle(make_task("extract_comp"), {})
    assert asked == [url]
    db.execute("UPDATE managed_boards SET published=false WHERE id=%s", (board["id"],))
    asked.clear()
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp"), {})
    assert asked == []


@pytest.mark.asyncio
async def test_comp_reads_the_board_of_a_person_without_a_filter(monkeypatch):
    """Their board is every subscribed posting inside their criteria; pay
    shows on it, so it is demand. A posting off the board is not."""
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    user = make_user()
    db.execute("INSERT INTO user_settings (user_id, api_key_enc) VALUES (%s, %s)", (user, b"own"))
    source = make_source()
    subscribe(user, source)
    shown_id, shown = make_ready_job(source=source)
    make_ready_job(source=source)
    db.execute("INSERT INTO board_visible (user_id, job_id) VALUES (%s, %s)", (user, shown_id))
    asked = []

    async def collect(task_id, shape, specs):
        asked.extend(s.custom_id for s in specs)
        return [], SimpleNamespace()

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await comp.PAY.handle(make_task("extract_comp"), {})
    assert asked == [shown]

    # With a filter, the board is the filter's passes, read from the verdicts.
    make_filter(user)
    asked.clear()
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp"), {})
    assert asked == []
