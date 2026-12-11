"""An administrator opens any catalog posting's drawer, not another person's
private upload (api.board.visibility.ADMIN_CATALOG); everyone else is held to
their board (FAST)."""

from __future__ import annotations

from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.jobs import make_job, make_ready_job
from tests.factories.users import user_id_for_subject


def test_an_admin_opens_a_posting_that_is_on_no_board(client, admin_headers, user_headers):
    job_id, _ = make_ready_job(title="Backend Engineer")
    assert client.get(f"/v1/user/jobs/{job_id}/detail", headers=admin_headers).status_code == 200
    assert client.get(f"/v1/user/jobs/{job_id}/detail", headers=user_headers).status_code == 404


def test_an_admin_does_not_open_another_persons_private_upload(client, admin_headers, user_headers):
    url = "https://private.test/mine"
    job_id = make_job(url=url, source="upload", uploaded_by=user_id_for_subject("test-user"))
    assert client.get(f"/v1/user/jobs/{job_id}/detail", headers=admin_headers).status_code == 404
