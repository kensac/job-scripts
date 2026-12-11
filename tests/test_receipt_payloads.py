from dataclasses import asdict, replace

import pytest

from api import db
from api.ai import batch_results
from core.batch.specs import BatchResult, BatchSpec
from core.payloads.objects import PayloadRef, PayloadStore, PayloadUnavailable
from tests.factories import f as f
from tests.payload_store_support import memory
from tests.payload_store_support import objects as objects


def receipt(f):
    task_id = f.make_task("extract_comp", {}, status="done")
    batch_results.snapshot_specs(task_id, [BatchSpec("answer", "rules", "page")])
    result = BatchResult(
        "answer",
        batch_id=f"batch-{task_id}",
        text='{"pay": 1}',
        usage={"input_tokens": 10, "output_tokens": 3},
        model="answer-model",
    )
    batch_results.checkpoint(task_id, [result], [])
    return task_id, result


def row(task_id):
    return db.query_one("SELECT * FROM batch_result_receipts WHERE task_id=%s", (task_id,))


def test_verified_object_round_trip_and_deterministic_identity(objects):
    value = [[0.125, -1.25], [0, 4]]
    ref = objects.put_verified(value)
    assert objects.get(ref) == value
    assert objects.put_verified(value) == ref
    assert len(memory(objects).stored) == 1
    assert ref.version == 2
    assert memory(objects).stored[ref.key] == b"[[0.125,-1.25],[0,4]]"
    assert ref.size == len(memory(objects).stored[ref.key])


def test_a_version_1_reference_is_refused(objects):
    ref = objects.put_verified([[0.5]])
    v1 = {**asdict(ref), "version": 1, "key": ref.key.replace("/v2/", "/v1/") + ".gz"}
    with pytest.raises(PayloadUnavailable):
        PayloadRef.parse(v1)


@pytest.mark.parametrize(
    "failure", ["missing", "corrupt", "wrong_digest", "wrong_size", "bad_version"]
)
def test_object_integrity_failures_are_explicit(objects, failure):
    ref = objects.put_verified([[0.5]])
    if failure == "missing":
        memory(objects).stored.clear()
    elif failure == "corrupt":
        memory(objects).stored[ref.key] = b"[[0.6]]"
    elif failure == "wrong_digest":
        ref = replace(ref, sha256="0" * 64)
    elif failure == "wrong_size":
        ref = replace(ref, size=ref.size + 1)
    else:
        ref = replace(ref, version=3)
    with pytest.raises(PayloadUnavailable):
        objects.get(ref)


def test_reference_parse_rejects_wrong_types():
    with pytest.raises(PayloadUnavailable):
        PayloadRef.parse({"bucket": "b", "key": "k", "sha256": "x", "size": True, "version": 1})


def test_store_rejects_empty_credentials_before_sdk_discovery(monkeypatch):
    monkeypatch.setenv("JOBTRACKER_S3_BUCKET", "payloads")
    for name in ("ACCESS_KEY_ID", "SECRET_ACCESS_KEY"):
        monkeypatch.setenv("JOBTRACKER_S3_" + name, "")
    with pytest.raises(PayloadUnavailable, match="configuration"):
        PayloadStore.from_env()


def test_receipt_holds_only_the_reference(f):
    task_id, result = receipt(f)
    stored = row(task_id)
    assert stored["response"] is None and stored["response_object"] is not None
    [resolved] = batch_results.resolve_responses([stored])
    assert resolved["response"]["text"] == result.text


def test_required_receipt_loading_raises_without_acknowledging(f, objects):
    task_id, result = receipt(f)
    assert batch_results.unconsumed(task_id)[0].text == result.text
    memory(objects).stored.clear()
    with pytest.raises(PayloadUnavailable):
        batch_results.unconsumed(task_id)
    assert row(task_id)["outcome"] is None
    assert row(task_id)["consumed_at"] is None


def test_a_response_with_fields_a_response_does_not_hold_is_refused(f):
    task_id, _ = receipt(f)
    stored = row(task_id)
    [resolved] = batch_results.resolve_responses([stored])
    with pytest.raises(PayloadUnavailable):
        batch_results.response_fields({**resolved["response"], "embedding_vectors_ref": {}})
    assert batch_results.response_fields(resolved["response"]) == resolved["response"]
