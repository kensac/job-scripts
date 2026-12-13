from decimal import Decimal
from types import SimpleNamespace

import pytest

from api import db
from api.ai.verdicts import Verdict, record_ai_verdict
from core.batch.specs import BatchSpec
from tasks.verification import new_postings, reverification
from tests.factories.batches import make_batch_result
from tests.factories.tasks import make_task


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["verify_new", "reverify_chunk"])
async def test_joint_verification_allocates_cost_once_and_survives_replay(monkeypatch, kind):
    task = make_task(kind, {"batch_ids": ["joint-cost"]})
    url = "https://example.test/joint-cost"
    result = make_batch_result(
        task,
        BatchSpec(
            url,
            "verify",
            "posting",
            "VerifyVerdict",
            {},
            context={
                "company": "Company",
                "title": "Engineer",
                "needs_closed": True,
                "needs_clearance": True,
            },
        ),
        text='{"is_closed": false, "closed_reason": "open", '
        '"requires_clearance_or_restrictions": false, "clearance_reason": "none"}',
        model="gpt-5-nano",
        usage={"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500},
        batch_id="joint-cost",
    )

    async def collect(*args):
        return [result], SimpleNamespace(model="gpt-5-nano")

    monkeypatch.setattr(new_postings, "run_batched", collect)
    for _ in range(2):
        if kind == "verify_new":
            await new_postings.handle_verify_new(task, {})
        else:
            reverification._record_reverify_results(task, [result])
    rows = db.query(
        "SELECT check_type, cost_usd, total_tokens FROM ledger_rows WHERE url=%s ORDER BY id",
        (url,),
    )
    assert rows == [
        {"check_type": "closed", "cost_usd": Decimal("0.000125"), "total_tokens": 1500},
        {"check_type": "clearance", "cost_usd": Decimal("0"), "total_tokens": 0},
    ]


def test_missing_usage_is_not_a_shared_call():
    query = record_ai_verdict(
        Verdict(
            url="https://example.test/no-receipt",
            check_type="closed",
            rejected=False,
            reason="open",
            parsed_json="{}",
            usage={},
            model="gpt-5-nano",
        )
    )
    assert (
        db.query_one("SELECT cost_usd FROM ledger_rows WHERE id=%s", (query,))["cost_usd"] is None
    )
