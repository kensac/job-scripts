"""The declarative base and the type map every table is built on.

Alone in its own module so a table module can import it without importing
the other table modules, and so `api.orm.tables` can import all of them in
turn to fill one metadata.
"""

from __future__ import annotations

import datetime

from sqlalchemy import (
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP
from sqlalchemy.orm import DeclarativeBase

_now = text("now()")


class Base(DeclarativeBase):
    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy's declarative API
        datetime.datetime: TIMESTAMP(timezone=True),
        list[str]: ARRAY(Text),
        dict: JSONB,
    }


def owned_by(owner: str, *, private: bool = False) -> dict[str, dict[str, object]]:
    """The table's owner, for the last item of its model's `__table_args__`.

    `owner` is the dotted name of the module, or of the package, that holds
    every write to the table: everyone else changes it by calling the owner
    (docs/agents/layers.md, "Every table has one owner"). A `private` table is
    read only through its owner too, so its defaults and its shape are
    spelled in one place. Kept in `Table.info`, which Alembic does not
    compare, so declaring or moving an owner needs no migration;
    tests/test_table_owners.py reads it.
    """
    info: dict[str, object] = {"owner": owner}
    if private:
        info["private"] = True
    return {"info": info}
