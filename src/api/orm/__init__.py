"""The schema's tables as SQLAlchemy models.

`base` is the declarative base and type map, one module per domain defines
its tables (`platform`, `catalog_postings`, `catalog_sources`,
`catalog_derivations`, `board`, `mail`, `apply`, `managed_boards`, `ai`), and
`tables` imports all of them so one metadata holds every table.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
