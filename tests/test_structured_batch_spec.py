from pydantic import BaseModel

from core.batch.specs import structured_response_spec


class ExampleAnswer(BaseModel):
    accepted: bool


def test_structured_response_spec_derives_its_schema_and_name_together():
    spec = structured_response_spec(
        "request-1",
        "judge this",
        "the input",
        ExampleAnswer,
        context={"subject": 42},
    )

    assert spec.schema_name == "ExampleAnswer"
    assert spec.schema == {
        "type": "object",
        "properties": {"accepted": {"type": "boolean", "title": "Accepted"}},
        "required": ["accepted"],
        "title": "ExampleAnswer",
        "additionalProperties": False,
    }
    assert (spec.custom_id, spec.instructions, spec.input, spec.context) == (
        "request-1",
        "judge this",
        "the input",
        {"subject": 42},
    )
