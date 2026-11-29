"""What a process reads from its environment: comma lists, parsed one way for
environment variables and provider fields alike, and the fleet name the
process records its work under.

It lives in core because core reads these too and cannot import api.
Query parameters have their own parser, `api.params.csv`.
"""

from __future__ import annotations

import os
import socket

# Stamped on every claimed task, verdict and page fetch so the admin UI can
# attribute work (and failures, such as one host's IP getting blocked) to a
# fleet host. Set it in compose; the container hostname fallback is a random
# hex id.
WORKER_NAME = os.environ.get("JOBTRACKER_WORKER_NAME") or socket.gethostname()


def env_list(name: str, default: str = "") -> list[str]:
    """`A, B,,C` is ["A", "B", "C"]. Unset uses `default`; set to empty is the
    empty list, so a variable can switch a default list off."""
    return comma_list(os.environ.get(name, default))


def comma_list(value: str) -> list[str]:
    """`A, B,,C` is ["A", "B", "C"]."""
    return [v.strip() for v in value.split(",") if v.strip()]
