from types import SimpleNamespace

import pytest

from api import db
from tasks.derivations import compensation as comp
from tests.factories import f as f


@pytest.mark.asyncio
async def test_paid_compensation_result_survives_demand_disappearing(f, monkeypatch):
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    user = f.make_user()
    job, url = f.make_ready_job()
    f.make_board_row(user, job)

    async def collect(task_id, shape, specs):
        assert [s.custom_id for s in specs] == [url]
        db.execute("DELETE FROM user_jobs WHERE user_id=%s AND job_id=%s", (user, job))
        results = [
            f.make_batch_result(task_id, s, text='{"has_comp": false}', model="test-model")
            for s in specs
        ]
        return results, SimpleNamespace()

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await comp.PAY.handle(f.make_task("extract_comp"), {})
    assert db.query_one("SELECT url FROM job_comp WHERE url = %s", (url,))


@pytest.mark.asyncio
async def test_comp_waits_for_current_filter_pass_or_personal_tracking(f, monkeypatch):
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    user = f.make_user()
    source = f.make_source()
    f.subscribe(user, source)
    enabled = f.make_filter(user)
    _, passed = f.make_ready_job(source=source)
    _, rejected = f.make_ready_job(source=source)
    tracked_id, tracked = f.make_ready_job(source=source)
    untouched_id, untouched = f.make_ready_job(source=source)
    _, unknown = f.make_ready_job(source=source)
    f.make_verdict(passed, "custom", prompt_hash=enabled["prompt_hash"])
    f.make_verdict(rejected, "custom", prompt_hash=enabled["prompt_hash"])
    f.make_verdict(rejected, "custom", "rejected", prompt_hash=enabled["prompt_hash"])
    f.make_board_row(user, tracked_id)
    f.make_board_row(user, untouched_id, status=None)
    asked = []

    async def collect(task_id, shape, specs):
        asked.extend(s.custom_id for s in specs)
        return [], SimpleNamespace()

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await comp.PAY.handle(f.make_task("extract_comp"), {})
    assert set(asked) == {passed, tracked}
    assert not set(asked) & {rejected, untouched, unknown}
    db.execute("UPDATE user_filters SET enabled=false WHERE id=%s", (enabled["id"],))
    asked.clear()
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(f.make_task("extract_comp"), {})
    assert asked == [tracked]


@pytest.mark.asyncio
async def test_comp_admits_a_published_managed_board_without_personal_subscription(f, monkeypatch):
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    source = f.make_source()
    job, url = f.make_ready_job(source=source)
    sponsor = f.make_user()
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
    await comp.PAY.handle(f.make_task("extract_comp"), {})
    assert asked == [url]
    db.execute("UPDATE managed_boards SET published=false WHERE id=%s", (board["id"],))
    asked.clear()
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(f.make_task("extract_comp"), {})
    assert asked == []


@pytest.mark.asyncio
async def test_comp_reads_the_board_of_a_person_without_a_filter(f, monkeypatch):
    """Their board is every subscribed posting inside their criteria; pay
    shows on it, so it is demand. A posting off the board is not."""
    db.execute("UPDATE app_config SET value='true' WHERE key='compensation_demand_gate_enabled'")
    user = f.make_user()
    db.execute("INSERT INTO user_settings (user_id, api_key_enc) VALUES (%s, %s)", (user, b"own"))
    source = f.make_source()
    f.subscribe(user, source)
    shown_id, shown = f.make_ready_job(source=source)
    f.make_ready_job(source=source)
    db.execute("INSERT INTO board_visible (user_id, job_id) VALUES (%s, %s)", (user, shown_id))
    asked = []

    async def collect(task_id, shape, specs):
        asked.extend(s.custom_id for s in specs)
        return [], SimpleNamespace()

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await comp.PAY.handle(f.make_task("extract_comp"), {})
    assert asked == [shown]

    # With a filter, the board is the filter's passes, read from the verdicts.
    f.make_filter(user)
    asked.clear()
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(f.make_task("extract_comp"), {})
    assert asked == []
