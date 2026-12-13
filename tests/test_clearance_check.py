"""The clearance check is an instance setting (api.clearance_check).

Off, a stored clearance verdict is absent to every reader: it narrows no
person's board, and no page reports it, whatever the person chose.
"""

from __future__ import annotations

from api import db
from api.posting_path.catalog import _verification_steps
from api.posting_path.gates import _structural_step
from api.posting_path.verdict_provenance import _LATEST
from core.verdicts.ledger import add_ai_result
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.users import subscribe, user_id_for_subject
from tests.job_board_support import board_job_ids, insert_job

_URL = "https://x.test/restricted"


def _restricted_posting() -> int:
    job_id = insert_job("src-cc", _URL)
    add_ai_result(_URL, "passed", check_type="closed")
    add_ai_result(_URL, "rejected", check_type="clearance")
    return job_id


def test_a_person_who_filters_restrictions_sees_them_only_where_the_check_is_off(
    client, user_headers, set_config
):
    uid = user_id_for_subject("test-user")
    job_id = _restricted_posting()
    subscribe(uid, "src-cc")
    saved = client.put(
        "/v1/user/settings", json={"bypass_sponsorship_filter": False}, headers=user_headers
    )
    assert saved.status_code == 200

    def board() -> set[int]:
        return board_job_ids(
            client.get("/v1/user/jobs", params={"source": "src-cc"}, headers=user_headers).json()
        )

    set_config("clearance_check_enabled", True)
    assert board() == set()
    settings = client.get("/v1/user/settings", headers=user_headers).json()
    assert settings["clearance_check_enabled"] is True
    assert settings["bypass_sponsorship_filter"] is False

    set_config("clearance_check_enabled", False)
    assert board() == {job_id}
    assert (
        client.get("/v1/user/settings", headers=user_headers).json()["clearance_check_enabled"]
        is False
    )


def test_job_detail_reports_the_clearance_verdict_only_where_the_check_applies(
    client, user_headers, set_config
):
    uid = user_id_for_subject("test-user")
    job_id = _restricted_posting()
    subscribe(uid, "src-cc")

    def checks() -> list[str]:
        response = client.get(f"/v1/user/jobs/{job_id}/detail", headers=user_headers)
        assert response.status_code == 200, response.text
        return sorted(c["check_type"] for c in response.json()["checks"])

    set_config("clearance_check_enabled", True)
    assert checks() == ["clearance", "closed"]
    set_config("clearance_check_enabled", False)
    assert checks() == ["closed"]


def test_the_posting_path_says_the_instance_does_not_check(set_config):
    job_id = _restricted_posting()
    job = db.query_one("SELECT id, url FROM jobs WHERE id = %s", (job_id,))
    assert job is not None

    # A path reads each verdict once, through a per-path cache.
    _LATEST.set({})
    set_config("clearance_check_enabled", True)
    gated = _structural_step(job, bypass=False)
    assert gated.outcome == "failed"
    assert [s.check for s in _verification_steps(job)] == ["closed", "clearance"]

    set_config("clearance_check_enabled", False)
    unchecked = _structural_step(job, bypass=False)
    assert unchecked.outcome == "passed"
    assert unchecked.label == "Open; this instance does not check clearance or sponsorship"
    assert [s.check for s in _verification_steps(job)] == ["closed"]


def test_a_person_cannot_ask_for_a_check_the_instance_does_not_apply(client, user_headers):
    uid = user_id_for_subject("test-user")
    job_id = _restricted_posting()
    subscribe(uid, "src-cc")
    asked = client.post(
        f"/v1/user/jobs/{job_id}/explain", json={"check": "clearance"}, headers=user_headers
    )
    assert asked.status_code == 400
    assert asked.json()["detail"]["code"] == "INVALID_CHECK"
