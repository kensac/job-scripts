from api.apply.fields import Field_
from api.apply.options import pick_option
from api.routers.apply_routes.suggestions import SuggestField


def test_large_school_dropdown_preserves_every_choice():
    # The reported university control contained 928 choices, not 200.
    options = [f"University {index}" for index in range(927)] + ["Purdue University"]
    payload = dict(key="school", label="School", kind="select", options=options)
    resolved = Field_(**payload)
    suggested = SuggestField(**payload)
    assert resolved.options == suggested.options == options
    assert pick_option("Purdue University", resolved.options) == "Purdue University"
