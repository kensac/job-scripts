"""The For you page (api.routers.recommendations): a person's recent tech
postings in taste order, and the postings nearest to one."""

from __future__ import annotations

import pytest

from api import db, embedding_settings, for_you
from api.queue import enqueue
from api.worker_lifecycle import scheduling
from core import recommendations, tech_scope
from core.tech_scope import SOFTWARE_DATA_ML
from tasks.for_you import handle_rank_for_you
from tasks.taste import handle_train_taste
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.embedding_support import embeddings_on as embeddings_on
from tests.factories.jobs import make_job
from tests.factories.tasks import make_task
from tests.factories.verdicts import make_verdict

# Any width: a model's vectors are as wide as it makes them.
DIMS = 768


@pytest.fixture(autouse=True)
def _embedded(embeddings_on):
    """Every test here reads vectors of model `m`."""


@pytest.fixture
def scoped(client, admin_headers):
    """The admin's For you ranks the software, data and ML scope."""
    saved = client.put(
        "/v1/user/settings", json={"for_you_scope": SOFTWARE_DATA_ML}, headers=admin_headers
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["for_you_scope"] == SOFTWARE_DATA_ML


def _vector(weights: dict[int, float]) -> str:
    values = [0.0] * DIMS
    for axis, value in weights.items():
        values[axis] = value
    return "[" + ",".join(str(v) for v in values) + "]"


def _posting(
    name: str,
    weights: dict[int, float],
    *,
    in_scope: bool = True,
    title: str | None = None,
    company: str = "Acme",
) -> int:
    url = f"https://jobs.test/{name}"
    job_id = make_job(url=url, title=title or f"Software Engineer {name}", company=company)
    db.execute(
        "INSERT INTO posting_embeddings (url, embedding, model) VALUES (%s, %s::halfvec, 'm')",
        (url, _vector(weights)),
    )
    db.execute(
        "INSERT INTO posting_scopes (url, in_scope, decided_by) VALUES (%s, %s, 'title')",
        (url, in_scope),
    )
    return job_id


def _admin_id() -> int:
    row = db.query_one("SELECT id FROM users WHERE email = 'admin@example.com'")
    assert row is not None
    return row["id"]


def _taste(user_id: int, weights: dict[int, float]) -> int:
    row = db.query_one(
        "INSERT INTO ranking_models (kind, user_id, embedding_model, weights, intercept, "
        "examples, evaluation) VALUES ('taste', %s, 'm', %s::halfvec, 0, "
        """'{"applied": 3, "background": 10, "window_days": 30}', """
        """'{"held_out_roc_auc": 0.9, "held_out_in_top_share": 0.8, "top_share": 0.05}') """
        "RETURNING id",
        (user_id, _vector(weights)),
    )
    assert row is not None
    return row["id"]


def test_without_an_embedding_model_the_page_says_why_and_asks_for_nothing(
    client, admin_headers, scoped, set_config
):
    set_config("embedding_endpoint", {"url": "", "model": ""})
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["nodes"] == [] and body["training"] is False
    assert body["unavailable"] == embedding_settings.UNSET
    assert db.query_one("SELECT 1 FROM tasks WHERE kind = 'train_taste'") is None
    rebuild = client.post("/v1/user/recommendations/rebuild", headers=admin_headers)
    assert rebuild.status_code == 409 and rebuild.json()["detail"]["code"] == "EMBEDDINGS_OFF"


def test_with_a_model_no_worker_can_embed_with_the_page_says_why(
    client, admin_headers, scoped, set_config
):
    set_config("embedding_endpoint", {"url": "", "model": "m"})
    db.execute("UPDATE worker_status SET excluded_kinds = ARRAY['embed_postings']")
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["unavailable"] == embedding_settings.NO_WORKER
    db.execute(
        "UPDATE worker_status SET last_seen = now() - interval '1 hour', excluded_kinds = '{}'"
    )
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["unavailable"] == embedding_settings.NO_WORKER
    # A model with vectors stays readable while its workers are away.
    db.execute(
        "INSERT INTO embedding_models (model, dimensions, document_prefix) VALUES ('m', 2, '')"
    )
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["unavailable"] is None


def test_another_models_vectors_are_not_ranked_or_compared(client, admin_headers, scoped):
    admin = _admin_id()
    shown = _posting("shown", {0: 1.0})
    other = make_job(url="https://jobs.test/other", title="Software Engineer other")
    db.execute(
        "INSERT INTO posting_embeddings (url, embedding, model) VALUES (%s, '[1,0]', 'other')",
        ("https://jobs.test/other",),
    )
    db.execute(
        "INSERT INTO posting_scopes (url, in_scope, decided_by) "
        "VALUES ('https://jobs.test/other', TRUE, 'title')"
    )
    _taste(admin, {0: 1.0})
    _rank(admin)
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert [n["job_id"] for n in body["nodes"]] == [shown]
    missing = client.get(f"/v1/user/jobs/{other}/similar", headers=admin_headers)
    assert missing.status_code == 404


def test_only_admins_see_the_page(client, user_headers):
    assert client.get("/v1/user/recommendations", headers=user_headers).status_code == 403


def test_with_no_model_a_fit_is_asked_for(client, admin_headers, scoped):
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["nodes"] == [] and body["model"] is None and body["training"] is True
    assert db.query_one(
        "SELECT 1 FROM tasks WHERE kind = 'train_taste' AND payload->>'user_id' = %s",
        (str(_admin_id()),),
    )


def _rank(user_id: int, run_id: int = 1) -> None:
    for_you.compute(user_id, run_id, 30)


def test_a_model_without_a_ranking_asks_for_one(client, admin_headers, scoped):
    _posting("a", {0: 1.0})
    model = _taste(_admin_id(), {0: 1.0})
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["nodes"] == [] and body["training"] is True
    assert db.query_one(
        "SELECT 1 FROM tasks WHERE kind = 'rank_for_you' AND payload->>'model_id' = %s",
        (str(model),),
    )


def test_postings_come_in_taste_order_with_why(client, admin_headers, scoped):
    admin = _admin_id()
    platform = "Software Engineer, Platform"
    applied = _posting("applied", {0: 1.0}, title=platform)
    db.execute(
        "INSERT INTO applications (user_id, job_id, company_name, title) "
        "VALUES (%s, %s, 'Acme', 'Software Engineer')",
        (admin, applied),
    )
    best = _posting("best", {0: 0.9, 1: 0.1}, title=f"{platform} (Remote)")
    repost = _posting("repost", {0: 1.0}, title=platform)
    # Its text is as near as the repost's, but it is another of the
    # company's roles.
    sibling = _posting("sibling", {0: 0.95, 1: 0.05}, title="Security Engineer, Platform")
    middling = _posting("middling", {0: 0.5, 1: 0.5})
    worst = _posting("worst", {1: 1.0})
    _posting("out of scope", {0: 1.0}, in_scope=False)
    _taste(admin, {0: 1.0})
    _rank(admin)

    first = client.get("/v1/user/recommendations?first=3", headers=admin_headers).json()
    # The best posting is a copy of the repost ranked above it (near text, one
    # title once "Remote" is set aside), so it is folded into the repost's row.
    assert first["total_count"] == 4
    assert [n["job_id"] for n in first["nodes"]] == [repost, sibling, middling]
    repost_node, sibling_node = first["nodes"][:2]
    assert [c["job_id"] for c in repost_node["copies"]] == [best]
    assert repost_node["applied_copy"] is True
    assert repost_node["like"]["job_id"] == applied
    assert repost_node["match"] == 1.0
    assert repost_node["filter"] is None
    assert sibling_node["copies"] == []
    assert sibling_node["like"]["job_id"] == applied
    assert sibling_node["like"]["similarity"] >= recommendations.NEAR_COPY
    assert sibling_node["applied_copy"] is False
    assert first["page_info"]["has_next_page"] is True

    after = first["page_info"]["end_cursor"]
    rest = client.get(f"/v1/user/recommendations?after={after}", headers=admin_headers).json()
    assert [n["job_id"] for n in rest["nodes"]] == [worst]
    assert rest["page_info"]["has_next_page"] is False
    assert first["model"]["held_out_in_top_share"] == 0.8


def test_a_cursor_from_an_older_ranking_is_refused(client, admin_headers, scoped):
    admin = _admin_id()
    _posting("a", {0: 1.0})
    _posting("b", {1: 1.0})
    _taste(admin, {0: 1.0})
    _rank(admin, run_id=1)
    after = client.get("/v1/user/recommendations?first=1", headers=admin_headers).json()[
        "page_info"
    ]["end_cursor"]
    _rank(admin, run_id=2)
    response = client.get(f"/v1/user/recommendations?after={after}", headers=admin_headers)
    assert response.status_code == 400


def test_the_persons_filter_holds(client, admin_headers, scoped):
    admin = _admin_id()
    kept = _posting("kept", {0: 1.0})
    rejected = _posting("rejected", {0: 0.8, 1: 0.6})
    unchecked = _posting("unchecked", {1: 1.0})
    db.execute(
        "INSERT INTO user_filters (user_id, name, prompt, prompt_hash) "
        "VALUES (%s, 'pay', 'pay well', 'h1')",
        (admin,),
    )
    make_verdict("https://jobs.test/kept", "custom", "passed", prompt_hash="h1")
    make_verdict("https://jobs.test/rejected", "custom", "rejected", prompt_hash="h1")
    _taste(admin, {0: 1.0})
    _rank(admin)

    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert [(n["job_id"], n["filter"]) for n in body["nodes"]] == [
        (kept, "kept"),
        (unchecked, "unchecked"),
    ]
    assert rejected not in [n["job_id"] for n in body["nodes"]]
    only = client.get("/v1/user/recommendations?kept_only=true", headers=admin_headers).json()
    assert [n["job_id"] for n in only["nodes"]] == [kept]


def test_a_job_is_kept_when_the_filter_kept_a_copy_of_it(client, admin_headers, scoped):
    admin = _admin_id()
    unread = _posting("unread", {0: 1.0}, title="Data Engineer")
    read = _posting("read", {0: 0.9, 1: 0.1}, title="Data Engineer")
    db.execute(
        "INSERT INTO user_filters (user_id, name, prompt, prompt_hash) "
        "VALUES (%s, 'pay', 'pay well', 'h1')",
        (admin,),
    )
    make_verdict("https://jobs.test/read", "custom", "passed", prompt_hash="h1")
    _taste(admin, {0: 1.0})
    _rank(admin)

    only = client.get("/v1/user/recommendations?kept_only=true", headers=admin_headers).json()
    assert [(n["job_id"], n["filter"]) for n in only["nodes"]] == [(unread, "kept")]
    assert [c["job_id"] for c in only["nodes"][0]["copies"]] == [read]


def test_a_pool_that_emptied_replaces_the_ranking(client, admin_headers, scoped):
    admin = _admin_id()
    only = _posting("only", {0: 1.0})
    _taste(admin, {0: 1.0})
    _rank(admin, run_id=1)
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert [n["job_id"] for n in body["nodes"]] == [only]

    # The person's filter now rejects the one posting, and they have a newer model.
    db.execute(
        "INSERT INTO user_filters (user_id, name, prompt, prompt_hash) "
        "VALUES (%s, 'pay', 'pay well', 'h1')",
        (admin,),
    )
    make_verdict("https://jobs.test/only", "custom", "rejected", prompt_hash="h1")
    newer = _taste(admin, {0: 1.0})
    _rank(admin, run_id=2)

    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["nodes"] == [] and body["total_count"] == 0
    assert db.query_one(
        "SELECT run_id, model_id, postings FROM recommendation_runs WHERE user_id = %s", (admin,)
    ) == {"run_id": 2, "model_id": newer, "postings": 0}


def test_similar_postings_leave_out_the_fold(client, admin_headers, scoped):
    """Another row is another job however near its text, so it is listed;
    the posting's own fold is not."""
    admin = _admin_id()
    source = _posting("source", {0: 1.0, 1: 0.01}, title="Data Engineer")
    copy = _posting("copy", {0: 1.0}, title="Data Engineer")
    sibling = _posting("sibling", {0: 0.97, 1: 0.03}, title="Privacy Engineer")
    near = _posting("near", {0: 0.8, 1: 0.6})
    far = _posting("far", {1: 1.0})
    _taste(admin, {0: 1.0})
    _rank(admin)
    body = client.get(f"/v1/user/jobs/{copy}/similar", headers=admin_headers).json()
    assert [n["job_id"] for n in body["nodes"]] == [sibling, near, far]
    assert body["nodes"][0]["similarity"] >= recommendations.NEAR_COPY
    body = client.get(f"/v1/user/jobs/{source}/similar", headers=admin_headers).json()
    assert [n["job_id"] for n in body["nodes"]] == [sibling, near, far]


def test_similar_leaves_out_copies_of_a_posting_outside_the_ranking(client, admin_headers, scoped):
    """A posting the person applied to is not in their ranking, and its
    repost, which is, is no other job."""
    admin = _admin_id()
    applied = _posting("applied", {0: 1.0}, title="Data Engineer")
    db.execute(
        "INSERT INTO applications (user_id, job_id, company_name, title) "
        "VALUES (%s, %s, 'Acme', 'Data Engineer')",
        (admin, applied),
    )
    _posting("repost", {0: 1.0, 1: 0.01}, title="Data Engineer - Remote")
    sibling = _posting("sibling", {0: 0.97, 1: 0.03}, title="Privacy Engineer")
    _taste(admin, {0: 1.0})
    _rank(admin)
    body = client.get(f"/v1/user/jobs/{applied}/similar", headers=admin_headers).json()
    assert [n["job_id"] for n in body["nodes"]] == [sibling]


def test_applied_copy_reaches_past_a_nearer_sibling(client, admin_headers, scoped):
    """The nearest application is another role; a farther one is this job."""
    admin = _admin_id()
    for name, weights, title in (
        ("applied sibling", {0: 1.0}, "Security Engineer"),
        ("applied job", {0: 0.96, 1: 0.28}, "Data Engineer"),
    ):
        job = _posting(name, weights, title=title)
        db.execute(
            "INSERT INTO applications (user_id, job_id, company_name, title) "
            "VALUES (%s, %s, 'Acme', %s)",
            (admin, job, title),
        )
    repost = _posting("repost", {0: 0.99, 1: 0.1}, title="Data Engineer")
    _taste(admin, {0: 1.0})
    _rank(admin)
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    node = next(n for n in body["nodes"] if n["job_id"] == repost)
    assert node["like"]["title"] == "Security Engineer"
    assert node["applied_copy"] is True


def test_a_copy_of_a_folded_posting_joins_its_row():
    """h, i and j are one job; j is near i but not h, and i is folded into h."""
    import numpy as np

    vectors = np.array([[1.0, 0.0], [0.95, 0.31], [0.82, 0.57]], dtype=np.float32)
    one = recommendations.JobIdentity.of("Acme", "Data Engineer")
    assert for_you._fold(vectors, [one, one, one]) == [None, 0, 0]


def test_a_failed_fit_says_why(client, admin_headers, scoped):
    client.get("/v1/user/recommendations", headers=admin_headers)
    db.execute(
        "UPDATE tasks SET status = 'failed', error = 'ValueError: 0 applied' "
        "WHERE kind = 'train_taste'"
    )
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["training"] is False
    assert body["fit_failed"] == "ValueError: 0 applied"


def test_a_rebuild_fits_again_once_at_a_time(client, admin_headers, scoped):
    """After a failed fit the page can ask again rather than wait for
    tomorrow's schedule; a second ask while one is queued is refused."""
    client.get("/v1/user/recommendations", headers=admin_headers)
    db.execute("UPDATE tasks SET status = 'failed', error = 'boom' WHERE kind = 'train_taste'")

    asked = client.post("/v1/user/recommendations/rebuild", headers=admin_headers)
    assert asked.status_code == 200
    task_id = asked.json()["task_id"]
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["training"] is True and body["fit_failed"] is None

    again = client.post("/v1/user/recommendations/rebuild", headers=admin_headers)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "FIT_RUNNING"
    assert again.json()["detail"]["task_id"] == task_id

    db.execute("UPDATE tasks SET status = 'failed', error = 'still boom' WHERE id = %s", (task_id,))
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["training"] is False and body["fit_failed"] == "still boom"


def test_only_admins_rebuild(client, user_headers):
    assert client.post("/v1/user/recommendations/rebuild", headers=user_headers).status_code == 403


def test_with_no_scope_nothing_is_fitted_ranked_or_listed(client, admin_headers):
    """A person whose For you ranks nothing (no settings row, or a null scope)
    gets an empty page that says so, and nothing is asked for on their behalf."""
    _posting("a", {0: 1.0})
    body = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert body["scope"] is None and body["nodes"] == [] and body["training"] is False
    assert not db.query_one("SELECT 1 FROM tasks WHERE kind IN ('train_taste', 'rank_for_you')")
    refused = client.post("/v1/user/recommendations/rebuild", headers=admin_headers)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "FOR_YOU_OFF"


def test_turning_the_scope_off_stops_the_page_and_the_tasks(client, admin_headers, scoped):
    admin = _admin_id()
    job = _posting("a", {0: 1.0})
    _posting("b", {0: 0.9, 1: 0.1})
    _taste(admin, {0: 1.0})
    _rank(admin)
    assert client.get("/v1/user/recommendations", headers=admin_headers).json()["total_count"] == 2

    off = client.put("/v1/user/settings", json={"for_you_scope": None}, headers=admin_headers)
    assert off.status_code == 200 and off.json()["for_you_scope"] is None
    page = client.get("/v1/user/recommendations", headers=admin_headers).json()
    assert page["scope"] is None and page["nodes"] == [] and page["total_count"] == 0
    similar = client.get(f"/v1/user/jobs/{job}/similar", headers=admin_headers).json()
    assert similar["nodes"] == [] and similar["total_count"] == 0


@pytest.mark.asyncio
async def test_a_task_queued_before_the_scope_was_turned_off_does_nothing(
    client, admin_headers, scoped
):
    admin = _admin_id()
    off = client.put("/v1/user/settings", json={"for_you_scope": None}, headers=admin_headers)
    assert off.json()["for_you_scope"] is None
    _posting("a", {0: 1.0})
    model = _taste(admin, {0: 1.0})
    task = make_task("rank_for_you", status="running")
    await handle_rank_for_you(task, {"user_id": admin, "model_id": model})
    assert not db.query_one("SELECT 1 FROM recommendation_runs WHERE user_id = %s", (admin,))
    key = f"train-taste:{admin}:test"
    fit = enqueue("train_taste", {"user_id": admin, "cycle": "test"}, dedupe_key=key)
    assert fit is not None
    await handle_train_taste(fit, {"user_id": admin, "cycle": "test"})
    # Its key is released, so turning the scope back on can ask again.
    assert enqueue("train_taste", {"user_id": admin, "cycle": "test"}, dedupe_key=key)
    assert (
        db.query_one("SELECT count(*) AS n FROM ranking_models WHERE user_id = %s", (admin,))["n"]
        == 1
    )


def _scheduled_for_you_kinds() -> set[str]:
    scheduling._schedule_embeddings_and_ranking("cycle-1", "day-1", ai_on=False)
    return {
        r["kind"]
        for r in db.query(
            "SELECT kind FROM tasks WHERE kind IN "
            "('train_tech_scope', 'score_tech_scope', 'train_taste', 'rank_for_you')"
        )
    }


def test_the_scope_and_taste_are_kept_only_for_an_admin_who_ranks_one(
    client, admin_headers, user_headers
):
    # A person who is not an administrator cannot open For you, so a scope
    # they set, by a search preset or by hand, keeps nothing fitted.
    mine = client.put(
        "/v1/user/settings", json={"for_you_scope": SOFTWARE_DATA_ML}, headers=user_headers
    )
    assert mine.json()["for_you_scope"] == SOFTWARE_DATA_ML
    client.put("/v1/user/settings", json={"for_you_scope": None}, headers=admin_headers)
    assert _scheduled_for_you_kinds() == set()

    client.put("/v1/user/settings", json={"for_you_scope": SOFTWARE_DATA_ML}, headers=admin_headers)
    _taste(_admin_id(), {0: 1.0})
    assert _scheduled_for_you_kinds() == {
        "train_tech_scope",
        "score_tech_scope",
        "train_taste",
        "rank_for_you",
    }


def test_the_scope_is_stale_until_a_model_is_fitted_within_the_day():
    assert tech_scope.stale("m")
    db.execute(
        "INSERT INTO ranking_models (kind, embedding_model, weights, intercept, examples, "
        "evaluation, trained_at) VALUES (%s, 'm', %s::halfvec, 0, '{}', '{}', "
        "now() - interval '2 days')",
        (tech_scope.KIND, _vector({})),
    )
    assert tech_scope.stale("m")
    db.execute("UPDATE ranking_models SET trained_at = now() WHERE kind = %s", (tech_scope.KIND,))
    assert not tech_scope.stale("m")
