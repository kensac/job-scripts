"""A person's filters: the one owner of `user_filters` and `filter_presets`.

`saved` writes a person's filter rows under one set of rules. `presets` edits
the shared preset library and starts a filter from a preset or a search
preset, through `saved`. `runs` decides whether a filter run may start and
starts it, for a person by hand, on a save, and for the ingest sweep.

`runs` is the public module; the routes under `api.routers.filtering` and
`api.routers.admin.filters` are the package's interfaces.
"""
