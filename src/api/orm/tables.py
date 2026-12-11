"""Every table, registered on one metadata.

Alembic imports `Base` here to compare all models with migrations: importing
each table module registers its tables before that comparison. A caller that
needs one table imports it from the module that defines it.
"""

# Importing a table module registers its tables on Base.metadata; nothing
# else here reads them.
from api.orm import (  # noqa: F401
    ai,
    apply,
    board,
    catalog_derivations,
    catalog_postings,
    catalog_sources,
    mail,
    managed_boards,
    platform,
)
from api.orm.base import Base

__all__ = ["Base"]
