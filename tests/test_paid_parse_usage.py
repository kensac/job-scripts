import pytest

from api import db
from api.budget import booking
from api.model_calls import PaidParseError
from tests.deepseek_support import FakeCompletions, parse_json_object
from tests.factories.users import make_user


@pytest.mark.asyncio
@pytest.mark.parametrize("finish,content", [("length", '{"ok": tr'), ("stop", '{"wrong":1}')])
async def test_paid_parse_failure_preserves_usage(finish, content):
    uid = make_user()
    with pytest.raises(PaidParseError) as error:
        await parse_json_object(FakeCompletions(content, finish_reason=finish))
    assert error.value.usage["total_tokens"] == 10
    with (
        pytest.raises(ValueError),
        booking.record_parse_failures(uid, "owner", "filter", "deepseek-v4-flash"),
    ):
        raise error.value
    assert db.query_one("SELECT total_tokens FROM model_calls")["total_tokens"] == 10
