"""The FastAPI application, its services, and the worker process.

`app` builds the HTTP application from the routers in `routers`; `worker` is
the background process that claims tasks from the Postgres queue (`queue`,
`worker_lifecycle`) and runs the handlers in the sibling `tasks` package. The
services between them each own one subject: `board` (who sees which posting),
`mail` (the mail pipeline), `budget` and `spend` (who may pay for model calls
and what was paid), `ai` (making a model call and recording its verdict),
`health` (data-health alerts), `orm` (the schema's models). `api` never
imports `tasks`, except where the worker loads its handlers.
"""

# core reads secrets given as files into the environment on import, and every
# api module may read one at import (core.secret_env).
import core  # noqa: F401
