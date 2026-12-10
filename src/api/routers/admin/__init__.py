"""Everything an administrator can see and change, a module per subject.

No handler here calls a handler in another module, which is why the subjects
can sit apart at all. What they do share is in `shared`, the gate
`require_admin` among it. `api.routers.administration` assembles the router
the application includes from theirs.
"""
