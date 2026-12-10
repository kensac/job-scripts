"""The HTTP routes, a module per surface, all included by `api.app`.

A surface large enough to split is a package (`admin`, `mail`, `filtering`,
`source_management`, `apply_routes`, `users_routes`) assembled by the module
of the same subject beside it (`administration`, `correspondence`, `filters`,
`source_admin`, `apply`, `users`); its `__init__` holds only its docstring.
Routes authorize and shape a request; the rules they apply live in the
services under `api`.
"""
