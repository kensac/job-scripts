"""GET /admin/data-flow: each posting counted at the first gate it stops at."""

from __future__ import annotations

import pytest

from api import db
from api.routers.admin import data_flow
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.jobs import make_job
from tests.factories.sources import make_source
from tests.factories.users import make_user
from tests.factories.verdicts import make_verdict


@pytest.mark.parametrize("clearance_applied", [True, False])
def test_a_board_counts_each_posting_at_the_first_gate_it_stops_at(set_config, clearance_applied):
    """Off, the clearance verdict is absent: the restricted posting goes on
    to wait for the board's question instead of stopping."""
    set_config("clearance_check_enabled", clearance_applied)
    uid = make_user()
    source = make_source()
    board = db.query_one(
        "INSERT INTO managed_boards (slug, name, sponsor_user_id, prompt, prompt_hash, "
        "requested_model, title_gate) VALUES ('flow', 'Flow', %s, 'interns', 'flow-hash', "
        "'claude-haiku-5-5', %s) RETURNING id",
        (uid, db.jsonb({"mode": "enforce", "recipe": "internship_v1"})),
    )["id"]
    db.execute(
        "INSERT INTO managed_board_sources (managed_board_id, source) VALUES (%s, %s)",
        (board, source),
    )

    def job(title: str, *, active: bool = True, **verdicts: str) -> int:
        job_id = make_job(source=source, title=title, active=active)
        url = db.query_one("SELECT url FROM jobs WHERE id = %s", (job_id,))["url"]
        for check, status in verdicts.items():
            make_verdict(
                url,
                check,
                status,
                prompt_hash="flow-hash" if check == "custom" else None,
                reason=f"{check} said {status}",
            )
        return job_id

    job("Software Engineering Intern", active=False)
    job("Senior Staff Engineer", closed="passed", clearance="passed", custom="passed")
    job("Data Intern")
    job("Hardware Intern", closed="passed", clearance="rejected")
    job("Quant Intern", closed="passed", clearance="passed", custom="rejected")
    listed = job("Design Intern", closed="passed", clearance="passed", custom="passed")
    job("Ops Intern", closed="passed", clearance="passed", custom="passed")
    db.execute(
        "INSERT INTO managed_board_jobs (managed_board_id, job_id, sort_at) VALUES (%s, %s, now())",
        (board, listed),
    )

    flow = data_flow._flow(24, board, None).board
    assert flow is not None
    counts = {s.stage: s.count for s in flow.stages}
    assert counts == {
        "retired": 1,
        # Kept by the model, but the title gate comes first: a gated posting
        # is never verified or judged for the board.
        "title_gate": 1,
        "awaiting_open_check": 1,
        **({"restricted": 1} if clearance_applied else {"not_judged": 1}),
        "rejected": 1,
        "kept_not_listed": 1,
        "listed": 1,
    }
    assert [s.stage for s in flow.stages] == [
        stage for stage in data_flow.STAGES if stage in counts
    ]
    why = {s.stage: s.samples[0].why for s in flow.stages}
    assert why["title_gate"] == "no_internship_title_signal"
    if clearance_applied:
        assert why["restricted"] == "clearance said rejected"
    assert why["rejected"] == "custom said rejected"
    assert flow.entered == 7


def test_a_person_counts_each_posting_at_the_first_gate_it_stops_at():
    uid = make_user()
    source = make_source()
    db.execute("INSERT INTO user_sources (user_id, source) VALUES (%s, %s)", (uid, source))
    make_job(source=make_source(), title="Not followed")
    db.execute(
        "INSERT INTO user_filters (user_id, name, prompt, prompt_hash, enabled) "
        "VALUES (%s, 'mine', 'p', 'hash-a', TRUE)",
        (uid,),
    )

    def job(title: str, **verdicts: str) -> int:
        job_id = make_job(source=source, title=title)
        url = db.query_one("SELECT url FROM jobs WHERE id = %s", (job_id,))["url"]
        for key, status in verdicts.items():
            check, _, prompt_hash = key.partition("_")
            make_verdict(
                url,
                check,
                status,
                prompt_hash=f"hash-{prompt_hash}" if prompt_hash else None,
                reason=f"{check} said {status}",
            )
        return job_id

    structural = {"closed": "passed", "clearance": "passed"}
    job("Waiting")
    job("Not judged", **structural)
    job("Said no", **structural, custom_a="rejected")
    job("Kept", **structural, custom_a="passed")
    listed = job("On the board", **structural, custom_a="passed")
    db.execute("INSERT INTO board_visible (user_id, job_id) VALUES (%s, %s)", (uid, listed))

    flow = data_flow._flow(24, None, uid).board
    assert flow is not None and flow.filters == 1 and flow.sources == 1
    assert {s.stage: s.count for s in flow.stages} == {
        "awaiting_open_check": 1,
        "not_judged": 1,
        "rejected": 1,
        "kept_not_listed": 1,
        "listed": 1,
    }
    rejected = next(s for s in flow.stages if s.stage == "rejected")
    assert rejected.samples[0].why == "custom said rejected"


def test_the_window_arrives_as_a_query_string(client, admin_headers):
    # A Literal[24, 168, 720] parameter refused "168" from the query string,
    # so the page could never load.
    ok = client.get("/v1/admin/data-flow?hours=168", headers=admin_headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["hours"] == 168
    assert client.get("/v1/admin/data-flow?hours=5", headers=admin_headers).status_code == 422
