"""The bottom layer, shared by the API and the task handlers.

Fetching boards and posting pages (`fetching`), the catalog writers
(`catalog`), provider datasheets (`providers`), pricing, model routing, task
shapes (`shapes`), the provider batch transport (`batch`) and the derived-fact
vocabularies (`derivations`). Nothing here imports `api` or `tasks`.
"""

from core import environment, secret_env

# Before any module reads a variable (core.secret_env says why here). A
# renamed variable reaches its new name first, so a secret renamed with its
# _FILE form is then read from that file under the new name.
environment.carry_renames()
secret_env.load_files()
