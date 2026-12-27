import pytest

from api import db, model_choice
from api.ai import live_calls
from api.apply import writes as application_writes
from api.board import visibility
from core.batch import dispatch
from core.batch.specs import BatchSpec
from tasks import application, runtime
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_user, subscribe
from tests.resume_support import seed_text_resume


def _setup(*, cached=True):
    uid = make_user(groups=["jobtracker-admins"])
    source = make_source()
    subscribe(uid, source)
    jid, url = make_ready_job(source=source)
    visibility.recompute(uid)
    seed_text_resume(uid, "main", "Python engineer")
    if cached:
        db.execute(
            "INSERT INTO application_forms(url,questions) VALUES(%s,%s)",
            (url, db.jsonb([{"key": "why", "label": "Why this role?", "kind": "long"}])),
        )
    return uid, jid, url


@pytest.mark.asyncio
async def test_unsupported_shared_transport_is_refused_before_form_reads(monkeypatch):
    uid, _, _ = _setup(cached=False)
    task_id = make_task("application_sweep", {"user_id": uid}, status="running")
    cfg = model_choice.AIConfig("xai", "test", "owner", "grok-4.3")
    monkeypatch.setattr(application, "load_config", lambda uid: (None, cfg))
    read = []
    monkeypatch.setattr(application, "read_form", read.append)
    with pytest.raises(RuntimeError, match="BATCH_UNSUPPORTED"):
        await application.handle_application_sweep(task_id, {"user_id": uid})
    assert read == []
    assert db.query_one("SELECT count(*) AS n FROM application_answers")["n"] == 0


@pytest.mark.asyncio
async def test_scheduled_draft_gate_precedes_generation_reservation(monkeypatch):
    uid, jid, url = _setup()
    application_writes.ensure_answer_rows(uid, jid, [{"key": "why", "label": "Why?"}])
    task_id = make_task("application_sweep", {"user_id": uid}, status="running")
    cfg = model_choice.AIConfig("xai", "test", "owner", "grok-4.3")
    monkeypatch.setattr(application, "load_config", lambda uid: (None, cfg))
    rows = [
        {
            "job_id": jid,
            "url": url,
            "company": "Example",
            "title": "Role",
            "key": "why",
            "question": "Why?",
        }
    ]
    with pytest.raises(RuntimeError, match="BATCH_UNSUPPORTED"):
        await application.draft_rows(task_id, uid, rows, scheduled=True)
    assert db.query_one("SELECT draft_revision FROM application_answers")["draft_revision"] == 0
    assert (
        "draft_requests"
        not in db.query_one("SELECT payload FROM tasks WHERE id=%s", (task_id,))["payload"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "model"),
    # The second ran live on the interactive model: the shared key batched
    # only for a person whose interactive model was OpenAI's.
    [("openai", "interactive-only-model"), ("anthropic", "claude-haiku-5-5")],
)
async def test_application_shape_is_independent_of_interactive_model(monkeypatch, provider, model):
    uid, _, _ = _setup()
    task_id = make_task("application_sweep", {"user_id": uid}, status="running")
    cfg = model_choice.AIConfig(provider, "test", "owner", model)
    monkeypatch.setattr(application, "load_config", lambda uid: (None, cfg))
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    # The shape's writer is an Anthropic model.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    submitted = []

    async def submit(specs, model, effort, max_output, on_event=None):
        submitted.append(model)
        on_event("application-batch", "submitted", {"requests": len(specs)})
        return ["application-batch"]

    async def no_live(*args, **kwargs):
        raise AssertionError("shared-key drafts ran live")

    monkeypatch.setattr(dispatch, "submit_batches", submit)
    monkeypatch.setattr(live_calls, "parse", no_live)
    with pytest.raises(runtime.AwaitingBatch):
        await application.handle_application_sweep(task_id, {"user_id": uid})
    assert len(submitted) == 1 and submitted[0] != cfg.model
    assert db.query_one("SELECT model FROM ai_batches")["model"] == submitted[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("scheduled", [False, True])
async def test_personal_key_live_behavior_is_preserved(monkeypatch, scheduled):
    uid, jid, _ = _setup()
    kind = "application_sweep" if scheduled else "application_draft"
    payload = {"user_id": uid, "job_id": jid}
    task_id = make_task(kind, payload, status="running")
    cfg = model_choice.AIConfig("openai", "test", "byo", "gpt-5-mini")
    monkeypatch.setattr(application, "load_config", lambda uid: (None, cfg))

    async def parse(*args):
        return application.Draft(answer="Personal answer"), {
            "prompt_tokens": 10,
            "completion_tokens": 2,
            "total_tokens": 12,
        }

    async def no_batch(*args, **kwargs):
        raise AssertionError("personal credentials reached shared batch transport")

    monkeypatch.setattr(live_calls, "parse", parse)
    monkeypatch.setattr(application, "run_batched", no_batch)
    handler = (
        application.handle_application_sweep if scheduled else application.handle_application_draft
    )
    await handler(task_id, payload)
    assert db.query_one("SELECT draft FROM application_answers")["draft"] == "Personal answer"
    assert db.query_one("SELECT key_source,batched FROM model_calls") == {
        "key_source": "byo",
        "batched": False,
    }


@pytest.mark.asyncio
async def test_paid_application_batch_collects_before_current_configuration(monkeypatch):
    uid, jid, _url = _setup()
    application_writes.ensure_answer_rows(uid, jid, [{"key": "why", "label": "Why?"}])
    task_id = make_task("application_sweep", {"user_id": uid}, status="running")
    custom_id = f"{jid}|why"
    reserved = application_writes.reserve_task(task_id, uid, [{"job_id": jid, "key": "why"}])
    spec = BatchSpec(custom_id, "rules", "original", "Draft", {}, context=reserved[custom_id])
    make_batch_result(
        task_id,
        spec,
        text='{"answer":"Paid answer"}',
        usage={"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
        model="gpt-5-mini",
    )
    db.execute("DELETE FROM user_resumes WHERE user_id=%s", (uid,))

    def no_config(*args):
        raise AssertionError("paid collection reread changed configuration")

    monkeypatch.setattr(application, "load_config", no_config)
    await application.handle_application_sweep(task_id, {"user_id": uid})
    assert db.query_one("SELECT draft FROM application_answers")["draft"] == "Paid answer"
    assert db.query_one("SELECT key_source,batched FROM model_calls") == {
        "key_source": "owner",
        "batched": True,
    }


@pytest.mark.asyncio
async def test_shared_transport_is_rechecked_before_reserving_drafts(monkeypatch):
    uid, _, _ = _setup()
    task_id = make_task("application_sweep", {"user_id": uid}, status="running")
    configs = iter(
        [
            model_choice.AIConfig("openai", "test", "owner", "gpt-5-mini"),
            model_choice.AIConfig("xai", "test", "owner", "grok-4.3"),
        ]
    )
    monkeypatch.setattr(application, "load_config", lambda uid: (None, next(configs)))

    async def no_calls(*args, **kwargs):
        raise AssertionError("changed credentials reached provider")

    monkeypatch.setattr(application, "run_batched", no_calls)
    with pytest.raises(RuntimeError, match="BATCH_UNSUPPORTED"):
        await application.handle_application_sweep(task_id, {"user_id": uid})
    assert db.query_one("SELECT draft_revision FROM application_answers")["draft_revision"] == 0
    assert (
        "draft_requests"
        not in db.query_one("SELECT payload FROM tasks WHERE id=%s", (task_id,))["payload"]
    )
