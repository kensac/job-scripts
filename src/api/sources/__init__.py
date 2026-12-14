"""The source catalog: which boards the fleet pulls, how often, and for whom.

Every write to `sources`, `source_requests`, `source_groups`, `user_sources`,
`user_source_groups` and `managed_board_sources` is in this package; routes
and tasks call it.

- `catalog`: the sources themselves. Add, edit, remove and switch in bulk,
  with the checks every row passes, and ingest's switch-off of a board whose
  pulls keep failing.
- `cadence`: how often each source is pulled, computed from what its pulls
  see, and the interval and request estimate a pull stores.
- `pull_budget`: how many of the pulls due one scheduling cycle enqueues.
- `selection`: who reads which source. A person's picks and followed bundles,
  the bundles themselves, and the sources a managed board reads.
- `requests`: boards people ask the catalog to add, and the answers.
- `bulk_import` and `bulk_update`: many sources added or changed in one
  transaction, each row through catalog's single add or edit.

It sits with the platform services, because the queue, the scheduler and
host pacing read a source's cadence and estimate.
"""
