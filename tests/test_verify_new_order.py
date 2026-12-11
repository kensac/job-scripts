"""The order the new-posting sweep takes its candidates in.

The sweep is capped, which makes its ORDER BY the whole policy: whatever the
cap cuts off waits a cycle, and with a backlog, many cycles. It used to select
in ingest order, so on 2026-09-15 a posting that arrived that morning sat
behind 214,306 older ones and the managed boards, which require this verdict
before a posting is even a candidate, showed nothing new for days.

Seeding a real backlog past the cap is not worth the seconds; the order the
sweep hands its candidates over in is the same decision, observed cheaply.
"""

from __future__ import annotations

import pytest

from api import db
from tasks import verify as tasks_verify
from tasks.verification import new_postings
from tests.config_support import write_config
from tests.factories.jobs import make_job, make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_filter, make_user, subscribe

pytestmark = pytest.mark.usefixtures("openai_key")


@pytest.fixture(autouse=True)
def _every_posting_is_read():
    """The order and the in-flight rule, not who reads: with the reachability
    gate off every subscribed posting is a candidate."""
    write_config("verification_reachability_gate_enabled", False)


@pytest.fixture
def submitted(monkeypatch):
    """The candidates the sweep asks a provider about, in the order it asks."""
    seen: list[str] = []

    async def fake_run_batched(task_id, task, specs):
        seen.extend(spec.custom_id for spec in specs)
        return [], None

    monkeypatch.setattr(new_postings, "run_batched", fake_run_batched)
    return seen


def _post(url: str, days_ago: int | None) -> None:
    db.execute(
        "UPDATE jobs SET date_posted = CASE WHEN %s::int IS NULL THEN NULL "
        "ELSE now() - make_interval(days => %s::int) END WHERE url = %s",
        (days_ago, days_ago, url),
    )


@pytest.mark.asyncio
async def test_the_sweep_takes_the_freshest_postings_first(submitted):
    # Identical postings are twins (core.near_copy); this is about a different rule.
    write_config("verify_near_copy_reuse", False)
    source = make_source("verify-order-src")
    uid = make_user()
    subscribe(uid, source)
    make_filter(uid)

    _, old = make_ready_job(source=source, closed="", clearance="")
    _, new = make_ready_job(source=source, closed="", clearance="")
    _, undated = make_ready_job(source=source, closed="", clearance="")
    _post(old, 200)
    _post(new, 1)
    _post(undated, None)

    task_id = make_task("verify_new", {}, status="running")
    await tasks_verify.handle_verify_new(task_id, {})

    assert submitted.index(new) < submitted.index(old), (
        "yesterday's posting must not wait behind a backlog months old"
    )
    assert submitted.index(old) < submitted.index(undated), (
        "a posting with no date carries no claim to be fresh"
    )


@pytest.mark.asyncio
async def test_a_new_sweep_skips_what_a_parked_sweep_already_submitted(submitted):
    source = make_source("verify-inflight-src")
    uid = make_user()
    subscribe(uid, source)
    make_filter(uid)
    _, parked_url = make_ready_job(source=source, closed="", clearance="")
    _, fresh_url = make_ready_job(source=source, closed="", clearance="")
    parked = make_task("verify_new", {}, status="awaiting_batch")
    db.execute(
        "INSERT INTO batch_requests (task_id, custom_id, snapshot_ref) VALUES (%s, %s, '{}'::jsonb)",
        (parked, parked_url),
    )

    task_id = make_task("verify_new", {}, status="running")
    await tasks_verify.handle_verify_new(task_id, {})

    assert fresh_url in submitted and parked_url not in submitted


@pytest.mark.asyncio
async def test_a_listed_backfill_verifies_the_named_postings_past_the_gate(submitted):
    """A posting the gate holds back never gets a verdict, so its path records
    nothing. Named in the payload, it is verified; one already verified, one
    with no page text and one not named are not."""
    write_config("verify_near_copy_reuse", False)
    # Nobody subscribes to this source, so the sweep's gate admits nothing in it.
    source = make_source("verify-listed-src")
    _, gated = make_ready_job(source=source, closed="", clearance="")
    _, verified = make_ready_job(source=source)
    _, unnamed = make_ready_job(source=source, closed="", clearance="")
    row = db.query_one("SELECT url FROM jobs WHERE id = %s", (make_job(source=source),))
    assert row is not None
    no_text = row["url"]

    swept = make_task("verify_new", {}, status="running")
    await tasks_verify.handle_verify_new(swept, {})
    assert gated not in submitted, "the gate holds an unsubscribed source back"

    payload = {"urls": [gated, verified, no_text]}
    listed = make_task("verify_new", payload, status="running")
    await tasks_verify.handle_verify_new(listed, payload)

    assert gated in submitted
    assert verified not in submitted and no_text not in submitted
    assert unnamed not in submitted
