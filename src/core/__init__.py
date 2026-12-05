"""The bottom layer, shared by the API and the task handlers.

Fetching boards and posting pages (`fetching`), the catalog writers
(`catalog`), provider datasheets (`providers`), pricing, model routing, task
shapes (`shapes`), the provider batch transport (`batch`) and the derived-fact
vocabularies (`derivations`). Nothing here imports `api` or `tasks`.
"""

from core import secret_env

# Before any module reads a secret (core.secret_env says why here).
secret_env.load_files()
