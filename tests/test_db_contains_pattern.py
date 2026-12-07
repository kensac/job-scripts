"""db.contains_pattern is the one way a search's text becomes a LIKE pattern:
the public lists, the board, the column filters, mail, the admin catalog,
posting inspection and the model-call ledger all bind it."""

from __future__ import annotations

import pytest

from api import db
from tests.job_board_support import LIKE_LITERALS


@pytest.mark.parametrize("search,literal,decoy", LIKE_LITERALS)
def test_a_contains_pattern_matches_like_wildcards_literally(search, literal, decoy):
    row = db.query_one(
        "SELECT %(literal)s ILIKE %(p)s AS literal, %(decoy)s ILIKE %(p)s AS decoy, "
        "%(literal)s LIKE %(p)s AS cased",
        {"literal": literal, "decoy": decoy, "p": db.contains_pattern(search)},
    )
    assert row == {"literal": True, "decoy": False, "cased": True}
