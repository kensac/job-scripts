"""What a process reads from its environment: comma lists, parsed one way for
environment variables and provider fields alike, the fleet name the
process records its work under, and whether it may start a browser.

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

# Whether this process may start a browser: the page fetch's last tier
# (core.fetching.scrape) and the board resolver's render
# (core.fetching.boards.rendered). A headless Chrome takes hundreds of MB per
# page, which a small host does not have, so a host sets
# JOBTRACKER_BROWSER_FETCH=0 and its fetches stop at the cheaper tiers. It is
# this host's fact, like its task slots, and not an app_config row: the
# reason to turn it off is the machine's memory, which no fleet-wide switch
# knows. Workers report it (worker_status.browser) so the API can say
# whether any of them reads the pages only a browser can.
# Only an explicit 0 turns it off: unset or empty (the line uncommented from
# .env.example as it stands) keeps the default.
BROWSER_FETCH = os.environ.get("JOBTRACKER_BROWSER_FETCH", "").strip() != "0"


def env_list(name: str, default: str = "") -> list[str]:
    """`A, B,,C` is ["A", "B", "C"]. Unset uses `default`; set to empty is the
    empty list, so a variable can switch a default list off."""
    return comma_list(os.environ.get(name, default))


def comma_list(value: str) -> list[str]:
    """`A, B,,C` is ["A", "B", "C"]."""
    return [v.strip() for v in value.split(",") if v.strip()]
