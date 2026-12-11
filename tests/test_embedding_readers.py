"""What reads posting embeddings when, and what is scheduled around them:
the similar-postings panel (GET /jobs/{id}/similar), the refusal of a table
nobody re-stamps, and the schedule, which leaves out every kind that needs
embeddings while postings cannot be embedded, and every kind no live worker
claims (api.embedding_settings)."""

from __future__ import annotations

import pytest

from api import db, embedding_settings, identity, user_settings, worker
from core.tech_scope import SOFTWARE_DATA_ML
from tasks import rescrape
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.embedding_support import embeddings_on as embeddings_on
from tests.factories.jobs import make_ready_job
from tests.factories.sources import make_source
from tests.factories.users import make_user, subscribe, user_id_for_subject

CONTENT = "a long job description " * 20
DIMS = 16
RANKING_KINDS = ("train_tech_scope", "score_tech_scope", "train_taste", "rank_for_you")


def _vector(seed: float) -> str:
    values = [1.0, seed] + [0.0] * (DIMS - 2)
    return "[" + ",".join(str(v) for v in values) + "]"


def _embed(url: str, seed: float, model: str = "m") -> None:
    db.execute(
        "INSERT INTO posting_embeddings (url, embedding, model) VALUES (%s, %s::halfvec, %s)",
        (url, _vector(seed), model),
    )


def _board(headers, n: int = 3) -> list[tuple[int, str]]:
    source = make_source()
    subscribe(user_id_for_subject(headers["X-User-Sub"]), source)
    jobs = []
    for i in range(n):
        job_id, url = make_ready_job(source=source, content=CONTENT)
        _embed(url, i * 0.5)
        jobs.append((job_id, url))
    return jobs


class TestSimilarPostings:
    def test_nearest_first_without_the_anchor(self, client, user_headers, embeddings_on):
        jobs = _board(user_headers)
        body = client.get(f"/v1/jobs/{jobs[0][0]}/similar", headers=user_headers).json()
        assert [n["url"] for n in body["neighbours"]] == [jobs[1][1], jobs[2][1]]
        assert body["neighbours"][0]["similarity"] > body["neighbours"][1]["similarity"]

    def test_neighbours_are_confined_to_the_users_visible_slice(
        self, client, user_headers, other_user_headers, embeddings_on
    ):
        """Otherwise the route becomes a way to read a posting the user could
        not otherwise see."""
        mine = _board(user_headers, n=2)
        theirs = _board(other_user_headers, n=2)
        body = client.get(f"/v1/jobs/{mine[0][0]}/similar", headers=user_headers).json()
        assert {n["url"] for n in body["neighbours"]} == {mine[1][1]}
        r = client.get(f"/v1/jobs/{theirs[0][0]}/similar", headers=user_headers)
        assert r.status_code == 404

    def test_only_the_configured_models_vectors_are_compared(
        self, client, user_headers, embeddings_on
    ):
        jobs = _board(user_headers, n=2)
        source = make_source()
        subscribe(user_id_for_subject(user_headers["X-User-Sub"]), source)
        other_id, other_url = make_ready_job(source=source, content=CONTENT)
        _embed(other_url, 0.0, model="other")
        body = client.get(f"/v1/jobs/{jobs[0][0]}/similar", headers=user_headers).json()
        assert [n["url"] for n in body["neighbours"]] == [jobs[1][1]]
        r = client.get(f"/v1/jobs/{other_id}/similar", headers=user_headers)
        assert r.status_code == 404 and r.json()["detail"]["code"] == "NOT_EMBEDDED"

    def test_without_an_embedding_model_it_says_why(
        self, client, user_headers, set_config, embeddings_on
    ):
        jobs = _board(user_headers, n=2)
        set_config("embedding_endpoint", {"url": "", "model": ""})
        r = client.get(f"/v1/jobs/{jobs[0][0]}/similar", headers=user_headers)
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "EMBEDDINGS_OFF"
        assert r.json()["detail"]["message"] == embedding_settings.UNSET


def test_a_table_rescrape_does_not_know_is_refused_rather_than_formatted_into_sql():
    assert {"job_comp", "job_requirements"} == rescrape.STAMPABLE
    with pytest.raises(ValueError, match="not a re-stampable table"):
        rescrape.drop_unchanged([], table="job_embeddings", limit=10)


def _scheduled() -> set[str]:
    worker.schedule_ingest_cycle()
    return {r["kind"] for r in db.query("SELECT DISTINCT kind FROM tasks")}


def _ranks_for_you(user_id: int) -> None:
    """An administrator whose For you ranks the scope, which is what keeps the
    scope and taste work scheduled (user_settings.for_you_user_ids)."""
    db.execute(
        "UPDATE users SET groups = %s WHERE id = %s", (sorted(identity.ADMIN_GROUPS), user_id)
    )
    user_settings.save(
        user_id, user_settings.Update(for_you_scope=SOFTWARE_DATA_ML, for_you_scope_set=True)
    )


class TestSchedule:
    @pytest.fixture(autouse=True)
    def _someone_ranks_for_you(self):
        _ranks_for_you(make_user())

    def test_nothing_that_needs_embeddings_is_scheduled_without_a_model(self):
        user = make_user()
        _ranks_for_you(user)
        db.execute(
            "INSERT INTO worker_status (name, last_seen) VALUES ('w', now())",
        )
        db.execute(
            "INSERT INTO ranking_models (kind, user_id, embedding_model, weights, intercept, "
            "examples, evaluation) VALUES ('taste', %s, 'm', '[1,0]', 0, '{}', '{}')",
            (user,),
        )
        kinds = _scheduled()
        assert not kinds & {"embed_postings", *RANKING_KINDS}
        assert "fetch_missing_content" in kinds, "the rest of the schedule keeps running"

    def test_with_a_model_and_a_worker_that_embeds_everything_is_scheduled(self, embeddings_on):
        user = make_user()
        _ranks_for_you(user)
        db.execute(
            "INSERT INTO ranking_models (kind, user_id, embedding_model, weights, intercept, "
            "examples, evaluation) VALUES ('taste', %s, 'm', '[1,0]', 0, '{}', '{}')",
            (user,),
        )
        assert {"embed_postings", *RANKING_KINDS} <= _scheduled()

    def test_a_model_no_worker_can_embed_with_schedules_nothing(self, set_config, embeddings_on):
        set_config("embedding_endpoint", {"url": "", "model": "m"})
        # The one live worker names no llama-servers, so it reports the kind
        # excluded (api.worker_lifecycle.claims.excluded_kinds).
        db.execute("UPDATE worker_status SET excluded_kinds = ARRAY['embed_postings']")
        assert not _scheduled() & {"embed_postings", *RANKING_KINDS}

    def test_a_kind_no_live_worker_claims_is_left_unscheduled(self, embeddings_on):
        db.execute("UPDATE worker_status SET excluded_kinds = ARRAY['train_tech_scope']")
        kinds = _scheduled()
        assert "train_tech_scope" not in kinds
        assert {"embed_postings", "score_tech_scope"} <= kinds

    def test_a_pause_stops_embedding_through_an_endpoint_and_not_the_ranking(
        self, set_config, embeddings_on
    ):
        set_config("ai_paused", True)
        kinds = _scheduled()
        assert "embed_postings" not in kinds
        assert {"train_tech_scope", "score_tech_scope"} <= kinds

    def test_a_pause_leaves_the_fleets_own_servers_embedding(self, set_config, embeddings_on):
        set_config("ai_paused", True)
        set_config("embedding_endpoint", {"url": "", "model": "m"})
        assert "embed_postings" in _scheduled()
