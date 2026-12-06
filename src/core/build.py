"""Which build of Job Scripts this process is: its release and its commit.

Read from the environment the image sets (deploy/Dockerfile). Kept apart
from api.versioning, which imports the web framework, so a worker can know
its own release without loading it.
"""

from __future__ import annotations

import os


# The release this image was built as: `1.4.0` for an image built from the
# tag v1.4.0, unset for a build from main or a local run, which have no
# release and are named by their commit (`JOBTRACKER_REVISION`) instead. The
# image build passes the tag (deploy/Dockerfile).
def release_of(tag: str) -> str | None:
    """`1.4.0` for the tag v1.4.0, None for no tag."""
    return tag.strip().removeprefix("v") or None


RELEASE = release_of(os.environ.get("JOBTRACKER_RELEASE", ""))
# deploy/Dockerfile writes "unknown" for a build given no commit; that is
# no revision, and a client should not read it as one.
_revision = os.environ.get("JOBTRACKER_REVISION", "")
REVISION = _revision if _revision not in ("", "unknown") else None
